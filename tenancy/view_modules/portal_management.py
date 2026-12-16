"""Halaman tenant: kelola pelanggan Portal Pelanggan.

Tenant memeriksa permintaan akses pelanggan, menyetujui atau menolak, serta
mencabut akses yang sudah aktif. Semua query dibatasi tenant secara eksplisit.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from ..domain.portal.accounts import (
    approve_portal_access,
    portal_accesses_for_tenant,
    reject_portal_access,
    restore_portal_access,
    revoke_portal_access,
)
from ..domain.portal.payments import (
    payment_proofs_for_tenant,
    pending_proof_count,
    record_portal_payment,
    review_payment_proof,
)
from ..domain.sales.mushroom_sales import invoice_balance
from ..forms.portal import PortalProofReviewForm
from ..forms.sales.mushroom import MushroomPaymentForm
from ..models import Membership, MushroomInvoice, MushroomPaymentProof, PortalTenantAccess
from ..services import feature_enabled
from .access import tenant_required
from .portal_files import payment_proof_file_response

MANAGER_ROLES = (Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)


def _can_manage(request, tenant):
    if request.user.is_superuser:
        return True
    return Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True, role__in=MANAGER_ROLES,
    ).exists()


@login_required
@tenant_required
def portal_payment_proof_file(request, proof_id):
    """Unduh bukti transfer milik tenant aktif saja.

    Staf tenant lain tidak boleh membaca berkas ini.
    """
    tenant = request.tenant
    if not feature_enabled(tenant, "portal-customer"):
        return HttpResponseForbidden(
            "Modul Portal Pelanggan belum termasuk dalam paket tenant."
        )
    proof = MushroomPaymentProof.objects.filter(pk=proof_id, tenant=tenant).first()
    if proof is None:
        raise Http404("Bukti transfer tidak ditemukan.")
    return payment_proof_file_response(proof)


@login_required
@tenant_required
def portal_management(request):
    """Kelola permintaan akses, pelanggan portal, tagihan, dan bukti transfer."""
    tenant = request.tenant
    if not feature_enabled(tenant, "portal-customer"):
        return HttpResponseForbidden(
            "Modul Portal Pelanggan belum termasuk dalam paket tenant."
        )
    can_manage = _can_manage(request, tenant)
    payment_form = MushroomPaymentForm(initial={"payment_date": timezone.localdate()})
    payment_invoice_id = ""
    modal_open = ""

    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden(
                "Peran Anda tidak dapat mengelola akses Portal Pelanggan."
            )
        action = request.POST.get("action", "")
        access_id = request.POST.get("access_id", "")
        note = request.POST.get("note", "")
        try:
            if action in {"verify_proof", "reject_proof"}:
                proof_id = request.POST.get("proof_id", "")
                if not proof_id.isdecimal():
                    raise ValueError("Bukti transfer tidak valid.")
                review_form = PortalProofReviewForm(request.POST)
                if not review_form.is_valid():
                    raise ValueError("Catatan pemeriksaan tidak valid.")
                review_payment_proof(
                    tenant=tenant,
                    proof_id=int(proof_id),
                    user=request.user,
                    action="verify" if action == "verify_proof" else "reject",
                    note=review_form.cleaned_data["note"],
                )
                if action == "verify_proof":
                    messages.success(request, "Bukti transfer diverifikasi dan pembayaran dicatat.")
                else:
                    messages.success(request, "Bukti transfer ditolak.")
            elif action == "record_portal_payment":
                invoice_id = request.POST.get("invoice_id", "")
                if not invoice_id.isdecimal():
                    raise ValueError("Tagihan portal tidak valid.")
                payment_form = MushroomPaymentForm(request.POST)
                payment_invoice_id = invoice_id
                invoice = (
                    MushroomInvoice.objects.filter(
                        pk=int(invoice_id), tenant=tenant,
                        source=MushroomInvoice.Source.PORTAL,
                    )
                    .select_related("customer__customer")
                    .first()
                )
                if invoice is None:
                    raise ValueError("Tagihan portal tidak ditemukan.")
                if not payment_form.is_valid():
                    modal_open = "payment"
                else:
                    data = payment_form.cleaned_data
                    record_portal_payment(
                        tenant=tenant,
                        invoice=invoice,
                        user=request.user,
                        payment_date=data["payment_date"],
                        amount=data["amount"],
                        reference=data["reference"],
                        note=data["note"],
                    )
                    messages.success(request, "Pembayaran portal berhasil dicatat.")
            else:
                if not access_id.isdecimal():
                    raise ValueError("Permintaan akses tidak valid.")
                access_pk = int(access_id)
                if action == "approve":
                    approve_portal_access(
                        tenant=tenant, access_id=access_pk, user=request.user, note=note,
                    )
                    messages.success(request, "Akses portal pelanggan disetujui.")
                elif action == "reject":
                    reject_portal_access(
                        tenant=tenant, access_id=access_pk, user=request.user, note=note,
                    )
                    messages.success(request, "Permintaan akses portal pelanggan ditolak.")
                elif action == "revoke":
                    revoke_portal_access(
                        tenant=tenant, access_id=access_pk, user=request.user, note=note,
                    )
                    messages.success(request, "Akses portal pelanggan dicabut.")
                elif action == "restore":
                    restore_portal_access(
                        tenant=tenant, access_id=access_pk, user=request.user, note=note,
                    )
                    messages.success(request, "Akses portal pelanggan diaktifkan kembali.")
                else:
                    raise ValueError("Aksi Portal Pelanggan tidak dikenal.")
        except ValueError as error:
            messages.error(request, str(error))
        if not modal_open:
            return redirect("portal-management")

    accesses = list(portal_accesses_for_tenant(tenant))
    pending = [
        row for row in accesses if row.status == PortalTenantAccess.Status.PENDING
    ]
    approved = [
        row for row in accesses if row.status == PortalTenantAccess.Status.APPROVED
    ]
    inactive = [
        row for row in accesses
        if row.status in {PortalTenantAccess.Status.REJECTED, PortalTenantAccess.Status.REVOKED}
    ]
    portal_invoices = [
        {"invoice": invoice, "balance": invoice_balance(invoice)}
        for invoice in MushroomInvoice.objects.filter(
            tenant=tenant, source=MushroomInvoice.Source.PORTAL,
        ).select_related("customer__customer").order_by("-invoice_date", "-id")
    ]
    payment_proofs = list(payment_proofs_for_tenant(tenant))
    return render(request, "tenancy/portal/management.html", {
        "page_title": "Portal Pelanggan",
        "breadcrumbs": ["Portal Pelanggan"],
        "pending_accesses": pending,
        "approved_accesses": approved,
        "inactive_accesses": inactive,
        "portal_invoices": portal_invoices,
        "payment_proofs": payment_proofs,
        "pending_proof_count": pending_proof_count(tenant),
        "payment_form": payment_form,
        "payment_invoice_id": payment_invoice_id,
        "modal_open": modal_open,
        "can_manage": can_manage,
    })
