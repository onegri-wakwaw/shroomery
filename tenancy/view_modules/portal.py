"""Halaman Portal Pelanggan: daftar akun, masuk, pilih tenant, dan beranda.

Pelanggan memakai satu akun global. Setiap tenant yang ingin ia pakai harus
menyetujui akses lebih dulu; semua data portal dibatasi tenant **dan**
pelanggan.
"""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from ..domain.portal.accounts import (
    portal_accesses_for_customer,
    portal_account_for_user,
    register_portal_account,
    request_tenant_access,
)
from ..forms.portal import (
    PortalAccessRequestForm,
    PortalLoginForm,
    PortalRegistrationForm,
)
from ..models import PortalTenantAccess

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


@login_required
def portal_tenant_picker(request):
    """Daftar akses tenant dan permintaan akses baru."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response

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
    return render(request, "portal/tenants.html", {
        "form": form,
        "accesses": accesses,
        "customer": account.customer,
        "page_title": "Tenant",
        "modal_open": request.method == "POST" and bool(form.errors),
    })


@login_required
def portal_home(request):
    """Beranda portal: ringkasan akses pelanggan."""
    account, redirect_response = _require_portal_account(request)
    if redirect_response is not None:
        return redirect_response

    accesses = list(portal_accesses_for_customer(account.customer))
    approved = [row for row in accesses if row.status == PortalTenantAccess.Status.APPROVED]
    pending = [row for row in accesses if row.status == PortalTenantAccess.Status.PENDING]
    return render(request, "portal/home.html", {
        "customer": account.customer,
        "accesses": accesses,
        "approved_count": len(approved),
        "pending_count": len(pending),
        "page_title": "Beranda",
    })
