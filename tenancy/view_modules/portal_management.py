"""Halaman tenant: kelola pelanggan Portal Pelanggan.

Tenant memeriksa permintaan akses pelanggan, menyetujui atau menolak, serta
mencabut akses yang sudah aktif. Semua query dibatasi tenant secara eksplisit.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from ..domain.portal.accounts import (
    approve_portal_access,
    portal_accesses_for_tenant,
    reject_portal_access,
    restore_portal_access,
    revoke_portal_access,
)
from ..domain.sales.mushroom_sales import invoice_balance
from ..models import Membership, MushroomInvoice, PortalTenantAccess
from ..services import feature_enabled
from .access import tenant_required

MANAGER_ROLES = (Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)


def _can_manage(request, tenant):
    if request.user.is_superuser:
        return True
    return Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True, role__in=MANAGER_ROLES,
    ).exists()


@login_required
@tenant_required
def portal_management(request):
    """Kelola permintaan akses dan pelanggan portal pada tenant ini."""
    tenant = request.tenant
    if not feature_enabled(tenant, "portal-customer"):
        return HttpResponseForbidden(
            "Modul Portal Pelanggan belum termasuk dalam paket tenant."
        )
    can_manage = _can_manage(request, tenant)

    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden(
                "Peran Anda tidak dapat mengelola akses Portal Pelanggan."
            )
        action = request.POST.get("action", "")
        access_id = request.POST.get("access_id", "")
        note = request.POST.get("note", "")
        try:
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
    return render(request, "tenancy/portal/management.html", {
        "page_title": "Portal Pelanggan",
        "breadcrumbs": ["Portal Pelanggan"],
        "pending_accesses": pending,
        "approved_accesses": approved,
        "inactive_accesses": inactive,
        "portal_invoices": portal_invoices,
        "can_manage": can_manage,
    })
