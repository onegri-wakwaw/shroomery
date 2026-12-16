"""Halaman Portal Pelanggan: akun, tenant, stok, pembelian, dan tagihan.

Pelanggan memakai satu akun global. Setiap tenant yang ingin ia pakai harus
menyetujui akses lebih dulu; semua data portal dibatasi tenant **dan**
pelanggan.
"""

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from core.angka import format_angka

from ..domain.portal.accounts import (
    approved_tenant_accesses,
    portal_access_for_customer,
    portal_accesses_for_customer,
    portal_account_for_user,
    register_portal_account,
    request_tenant_access,
    resolve_portal_tenant,
)
from ..domain.portal.catalog import portal_stock_rows
from ..domain.portal.notifications import (
    mark_notifications_read,
    portal_notifications as portal_notification_rows,
    unread_notification_count,
)
from ..domain.portal.payments import (
    payment_summary,
    portal_transaction_rows,
    upload_payment_proof,
)
from ..domain.portal.purchases import purchase_portal_mushroom
from ..domain.sales.mushroom_sales import invoice_balance
from ..forms.portal import (
    PortalAccessRequestForm,
    PortalLoginForm,
    PortalPaymentProofForm,
    PortalPurchaseForm,
    PortalRegistrationForm,
    kg_field_name,
)
from ..models import MushroomInvoice, MushroomPaymentProof, PortalTenantAccess, TenantCustomer
from ..services import feature_enabled
from .portal_files import payment_proof_file_response

# Alamat tenant dicocokkan lewat slug atau nama persis.
BACKEND = "django.contrib.auth.backends.ModelBackend"


def _safe_next(request):
    """Ambil tujuan setelah masuk bila aman (tanpa open redirect)."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if target and url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure(),
    ):
        return target
    return ""


def portal_landing(request):
    """Landing portal: tamu melihat pintu masuk, pelanggan langsung ke beranda."""
    account = portal_account_for_user(request.user)
    if account is not None:
        return redirect("portal-home")
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "portal/landing.html", {"page_title": "Portal Pelanggan"})


def portal_register(request):
    """Pendaftaran akun pelanggan portal (publik)."""
    account = portal_account_for_user(request.user)
    if account is not None:
        return redirect("portal-home")
    if request.user.is_authenticated:
        return redirect("dashboard")

    form = PortalRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            account = register_portal_account(
                name=form.cleaned_data["name"],
                email=form.cleaned_data["email"],
                phone=form.cleaned_data.get("phone", ""),
                password=form.cleaned_data["password1"],
            )
        except ValueError as error:
            form.add_error(None, str(error))
        else:
            login(request, account.user, backend=BACKEND)
            messages.success(
                request,
                "Akun Portal Pelanggan berhasil dibuat. Pilih tenant yang ingin Anda pakai.",
            )
            return redirect("portal-tenant-picker")
    return render(request, "portal/register.html", {"form": form, "page_title": "Daftar akun"})


def portal_login(request):
    """Masuk ke portal pelanggan; akun staf tenant ditolak."""
    account = portal_account_for_user(request.user)
    if account is not None:
        return redirect("portal-home")
    if request.user.is_authenticated:
        return redirect("dashboard")

    form = PortalLoginForm(request=request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        login(request, form.get_user(), backend=BACKEND)
        messages.success(request, "Selamat datang kembali di Portal Pelanggan.")
        return redirect(_safe_next(request) or "portal-home")
    return render(request, "portal/login.html", {
        "form": form, "page_title": "Masuk", "next": _safe_next(request),
    })


def portal_logout(request):
    """Keluar dari portal pelanggan."""
    if request.method != "POST":
        return redirect("portal-landing")
    logout(request)
    messages.success(request, "Anda telah keluar dari Portal Pelanggan.")
    return redirect("portal-landing")


def _require_portal_account(request):
    """Akun portal, atau pengalihan ke halaman masuk yang tepat."""
    account = portal_account_for_user(request.user)
    if account is not None:
        return account, None
    if request.user.is_authenticated:
        return None, redirect("dashboard")
    return None, redirect("portal-login")


def _portal_tenant(request, account):
    """Tenant yang sedang dipakai di portal beserta aksesnya.

    Mengembalikan ``(tenant, access)``; ``(None, None)`` bila pelanggan belum
    punya akses yang disetujui atau fitur portal tidak aktif pada tenant itu.
    """
    tenant = resolve_portal_tenant(
        account.customer, request.session.get("portal_tenant_id"),
    )
    if tenant is None:
        return None, None
    if not feature_enabled(tenant, "portal-customer"):
        return None, None
    request.session["portal_tenant_id"] = tenant.pk
    access = next(
        (
            row for row in portal_accesses_for_customer(account.customer)
            if row.tenant_id == tenant.pk
            and row.status == PortalTenantAccess.Status.APPROVED
        ),
        None,
    )
    return tenant, access


def _customer_link(tenant, customer):
    """Tautan TenantCustomer pelanggan yang aktif pada tenant ini."""
    return (
        TenantCustomer.objects.filter(
            tenant=tenant, customer=customer, is_active=True, is_buyer=True,
        )
        .first()
    )


def _portal_context(account, tenant, accesses=None, **extra):
    """Konteks bersama halaman portal: tenant aktif dan notifikasi belum dibaca."""
    context = {
        "customer": account.customer,
        "tenant": tenant,
        "accesses": list(
            accesses
            if accesses is not None
            else portal_accesses_for_customer(account.customer)
        ),
        "unread_count": (
            unread_notification_count(tenant, account.customer) if tenant else 0
        ),
    }
    context.update(extra)
    return context


@login_required
def portal_tenant_picker(request):
    """Daftar akses tenant, permintaan akses baru, dan pilihan tenant aktif."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response

    if request.method == "POST" and request.POST.get("action") == "select_tenant":
        # Permintaan eksplisit: tenant yang dipilih harus benar-benar sudah
        # disetujui. Jangan jatuh ke tenant approved lain (resolve_portal_tenant
        # memang begitu, karena dipakai untuktenant aktif saat membuka halaman).
        tenant = None
        wanted = request.POST.get("tenant_id", "")
        if wanted.isdecimal():
            tenant = next(
                (
                    access.tenant for access in approved_tenant_accesses(account.customer)
                    if access.tenant_id == int(wanted)
                ),
                None,
            )
        if tenant is None:
            messages.error(request, "Tenant tersebut belum menyetujui akses Anda.")
        else:
            request.session["portal_tenant_id"] = tenant.pk
            messages.success(request, f"Portal {tenant.name} sekarang dipakai.")
        return redirect("portal-home")

    form = PortalAccessRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            access = request_tenant_access(
                customer=account.customer,
                tenant_slug=form.cleaned_data["tenant"],
                note=form.cleaned_data.get("note", ""),
            )
        except ValueError as error:
            form.add_error("tenant", str(error))
        else:
            if access.status == PortalTenantAccess.Status.PENDING:
                messages.success(
                    request,
                    f"Permintaan akses untuk {access.tenant.name} terkirim. "
                    "Tunggu persetujuan tenant.",
                )
            else:
                messages.info(
                    request,
                    f"Akses {access.tenant.name} sudah {access.get_status_display().lower()}.",
                )
            return redirect("portal-tenant-picker")

    accesses = portal_accesses_for_customer(account.customer)
    tenant, _access = _portal_tenant(request, account)
    return render(request, "portal/tenants.html", _portal_context(
        account, tenant,
        form=form,
        accesses=accesses,
        page_title="Tenant",
        modal_open=request.method == "POST" and bool(form.errors),
    ))


@login_required
def portal_home(request):
    """Beranda portal: ringkasan akses pelanggan."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response

    accesses = list(portal_accesses_for_customer(account.customer))
    approved = [row for row in accesses if row.status == PortalTenantAccess.Status.APPROVED]
    pending = [row for row in accesses if row.status == PortalTenantAccess.Status.PENDING]
    tenant, _access = _portal_tenant(request, account)
    recent_notifications = (
        list(portal_notification_rows(tenant, account.customer)[:5])
        if tenant is not None else []
    )
    return render(request, "portal/home.html", _portal_context(
        account, tenant,
        accesses=accesses,
        approved_count=len(approved),
        pending_count=len(pending),
        recent_notifications=recent_notifications,
        page_title="Beranda",
    ))


@login_required
def portal_stock(request):
    """Stok jamur per jenis dan pembelian langsung (modal 900 px)."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response
    tenant, _access = _portal_tenant(request, account)
    if tenant is None:
        messages.info(request, "Belum ada tenant yang menyetujui akses Anda.")
        return redirect("portal-tenant-picker")

    customer_link = _customer_link(tenant, account.customer)
    if customer_link is None:
        messages.error(request, "Relasi pelanggan pada tenant ini sudah tidak aktif.")
        return redirect("portal-tenant-picker")

    stock_rows = [
        {**row, "field_key": kg_field_name(row["variety"])}
        for row in portal_stock_rows(tenant=tenant, customer_link=customer_link)
    ]
    total_kg = sum((row["available_kg"] for row in stock_rows), Decimal("0"))
    form = PortalPurchaseForm(request.POST or None, stock_rows=stock_rows)
    if request.method == "POST" and form.is_valid():
        try:
            invoice = purchase_portal_mushroom(
                tenant=tenant,
                customer_link=customer_link,
                user=request.user,
                lines=[
                    {"variety_id": variety_id, "quantity_kg": quantity}
                    for variety_id, quantity in form.cleaned_data["quantities"].items()
                ],
                payment_method=form.cleaned_data["payment_method"],
                note=form.cleaned_data.get("note", ""),
            )
        except ValueError as error:
            form.add_error(None, str(error))
        else:
            messages.success(
                request,
                f"Tagihan {invoice.invoice_number} terbit. "
                f"Total Rp {format_angka(invoice.total)}.",
            )
            return redirect("portal-invoice-detail", invoice_id=invoice.pk)

    return render(request, "portal/stock.html", _portal_context(
        account, tenant,
        form=form,
        stock_rows=stock_rows,
        total_kg=total_kg,
        page_title="Stok jamur",
        modal_open=request.method == "POST" and bool(form.errors),
    ))


@login_required
def portal_invoices(request):
    """Daftar tagihan yang terbit dari portal pada tenant aktif."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response
    tenant, _access = _portal_tenant(request, account)
    if tenant is None:
        messages.info(request, "Belum ada tenant yang menyetujui akses Anda.")
        return redirect("portal-tenant-picker")

    invoices = list(
        MushroomInvoice.objects.filter(
            tenant=tenant,
            customer__customer=account.customer,
            source=MushroomInvoice.Source.PORTAL,
        )
        .select_related("customer")
        .prefetch_related("payments")
        .order_by("-invoice_date", "-id")
    )
    invoice_rows = [
        {"invoice": invoice, "balance": invoice_balance(invoice)}
        for invoice in invoices
    ]
    return render(request, "portal/invoices.html", _portal_context(
        account, tenant,
        invoice_rows=invoice_rows,
        page_title="Tagihan",
    ))


@login_required
def portal_invoice_detail(request, invoice_id):
    """Detail satu tagihan portal; hanya pemilik tagihan yang boleh membuka."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response
    tenant, _access = _portal_tenant(request, account)
    if tenant is None:
        messages.info(request, "Belum ada tenant yang menyetujui akses Anda.")
        return redirect("portal-tenant-picker")

    invoice = (
        MushroomInvoice.objects.filter(
            pk=invoice_id,
            tenant=tenant,
            customer__customer=account.customer,
            source=MushroomInvoice.Source.PORTAL,
        )
        .select_related("customer")
        .prefetch_related("lines__variety", "payments", "payment_proofs")
        .first()
    )
    if invoice is None:
        messages.error(request, "Tagihan tidak ditemukan.")
        return redirect("portal-invoices")

    summary = payment_summary(invoice)
    balance = summary["balance"]
    can_upload_proof = (
        invoice.payment_method == MushroomInvoice.PaymentMethod.TRANSFER
        and balance > 0
        and not invoice.payment_proofs.filter(
            status=MushroomPaymentProof.Status.PENDING,
        ).exists()
    )
    proof_form = PortalPaymentProofForm(
        request.POST or None, request.FILES or None,
        initial={"amount": balance},
    )
    if request.method == "POST":
        customer_link = _customer_link(tenant, account.customer)
        if customer_link is None:
            messages.error(request, "Relasi pelanggan pada tenant ini sudah tidak aktif.")
            return redirect("portal-tenant-picker")
        if proof_form.is_valid():
            try:
                upload_payment_proof(
                    tenant=tenant,
                    customer_link=customer_link,
                    invoice=invoice,
                    user=request.user,
                    file=proof_form.cleaned_data["file"],
                    amount=proof_form.cleaned_data["amount"],
                    note=proof_form.cleaned_data.get("note", ""),
                )
            except ValueError as error:
                proof_form.add_error(None, str(error))
            else:
                messages.success(
                    request,
                    "Bukti transfer terkirim. Tenant akan memverifikasi bukti Anda.",
                )
                return redirect("portal-invoice-detail", invoice_id=invoice.pk)

    # Dihitung setelah penanganan POST supaya galat dari domain (mis. sudah
    # ada bukti yang menunggu) tetap membuka kembali modal.
    modal_open = "proof" if request.method == "POST" and proof_form.errors else ""
    show_proof_modal = can_upload_proof or modal_open == "proof"

    return render(request, "portal/invoice_detail.html", _portal_context(
        account, tenant,
        invoice=invoice,
        lines=list(invoice.lines.all()),
        balance=balance,
        summary=summary,
        proofs=list(invoice.payment_proofs.all()),
        proof_form=proof_form,
        can_upload_proof=can_upload_proof,
        show_proof_modal=show_proof_modal,
        modal_open=modal_open,
        page_title=f"Tagihan {invoice.invoice_number}",
    ))


@login_required
def portal_payment_proof_file(request, proof_id):
    """Unduh bukti transfer milik pelanggan sendiri.

    Pelanggan lain, pelanggan tanpa akses yang disetujui, dan staf tenant
    lain tidak boleh membaca berkas ini.
    """
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response
    proof = (
        MushroomPaymentProof.objects.filter(
            pk=proof_id,
            invoice__customer__customer=account.customer,
            invoice__source=MushroomInvoice.Source.PORTAL,
        )
        .select_related("invoice__customer__customer", "tenant")
        .first()
    )
    access = (
        portal_access_for_customer(proof.tenant, account.customer) if proof else None
    )
    if (
        proof is None
        or access is None
        or access.status != PortalTenantAccess.Status.APPROVED
        or not feature_enabled(proof.tenant, "portal-customer")
    ):
        raise Http404("Bukti transfer tidak ditemukan.")
    return payment_proof_file_response(proof)


@login_required
def portal_history(request):
    """Histori transaksi portal: tagihan, pembayaran, dan bukti transfer."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response
    tenant, _access = _portal_tenant(request, account)
    if tenant is None:
        messages.info(request, "Belum ada tenant yang menyetujui akses Anda.")
        return redirect("portal-tenant-picker")

    rows = portal_transaction_rows(tenant, account.customer)
    return render(request, "portal/history.html", _portal_context(
        account, tenant,
        rows=rows,
        page_title="Riwayat transaksi",
    ))


@login_required
def portal_notifications(request):
    """Daftar notifikasi portal untuk tenant aktif."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response
    tenant, _access = _portal_tenant(request, account)
    if tenant is None:
        messages.info(request, "Belum ada tenant yang menyetujui akses Anda.")
        return redirect("portal-tenant-picker")

    if request.method == "POST":
        mark_notifications_read(tenant, account.customer)
        messages.success(request, "Notifikasi ditandai sudah dibaca.")
        return redirect("portal-notifications")

    notifications = list(
        portal_notification_rows(tenant, account.customer)[:50],
    )
    return render(request, "portal/notifications.html", _portal_context(
        account, tenant,
        notifications=notifications,
        page_title="Notifikasi",
    ))
