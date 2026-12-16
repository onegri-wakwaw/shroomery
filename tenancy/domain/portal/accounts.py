"""Akun Portal Pelanggan dan persetujuan akses per tenant.

Keputusan owner 2026-12-16:

- satu akun global per pelanggan (Django ``User`` + profil ``Customer``);
- pelanggan sendiri memilih tenant, tetapi akses **wajib disetujui tenant**;
- akun portal terpisah dari akun staf tenant (tidak memakai ``Membership``).

Semua query dibatasi tenant secara eksplisit dan memakai ``select_for_update``
saat status akses berubah.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from ...models import (
    Customer,
    Membership,
    PortalAccount,
    PortalTenantAccess,
    Tenant,
    TenantCustomer,
)
from .notifications import notify_access_decided

# Status yang boleh dilawan pelanggan saat meminta akses ulang.
_REQUESTABLE_STATUSES = {
    PortalTenantAccess.Status.REJECTED,
    PortalTenantAccess.Status.REVOKED,
}


def portal_account_for_user(user):
    """Ambil akun portal milik pengguna; ``None`` bila bukan pelanggan portal."""
    if not user or not user.is_authenticated:
        return None
    return (
        PortalAccount.objects.filter(user=user)
        .select_related("customer")
        .first()
    )


def register_portal_account(*, name, email, phone="", password):
    """Daftarkan akun portal pelanggan (User + Customer + PortalAccount).

    Email menjadi identitas masuk dan harus unik. Profil ``Customer`` hanya
    dipakai ulang bila **namanya sama**; bila nama berbeda, profil baru dibuat
    supaya orang lain tidak mengambil alih profil pelanggan yang sudah ada
    (email pelanggan belum diverifikasi pada v1).
    """
    name = (name or "").strip()
    email = (email or "").strip().lower()
    phone = (phone or "").strip()
    if not name:
        raise ValueError("Nama pelanggan wajib diisi.")
    if not email:
        raise ValueError("Email pelanggan wajib diisi.")
    if not password:
        raise ValueError("Kata sandi wajib diisi.")

    user_model = get_user_model()
    if user_model.objects.filter(username__iexact=email).exists():
        raise ValueError("Email ini sudah terdaftar. Silakan masuk atau gunakan email lain.")

    user = user_model(username=email, email=email, first_name=name)
    try:
        validate_password(password, user)
    except ValidationError as error:
        raise ValueError("; ".join(error.messages)) from error
    user.set_password(password)

    with transaction.atomic():
        customer = (
            Customer.objects.filter(email__iexact=email)
            .filter(name__iexact=name)
            .order_by("id")
            .first()
        )
        if customer is None:
            customer = Customer.objects.create(name=name, email=email, phone=phone)
        elif not customer.phone and phone:
            customer.phone = phone
            customer.save(update_fields=["phone", "updated_at"])
        user.save()
        account = PortalAccount.objects.create(user=user, customer=customer)
    return account


def portal_access_for_customer(tenant, customer):
    """Akses portal satu pelanggan pada satu tenant."""
    if not tenant or not customer:
        return None
    return PortalTenantAccess.objects.filter(
        tenant=tenant, customer=customer,
    ).first()


def portal_accesses_for_customer(customer):
    """Semua akses portal milik satu pelanggan (semua tenant)."""
    return (
        PortalTenantAccess.objects.filter(customer=customer)
        .select_related("tenant")
        .order_by("tenant__name")
    )


def approved_tenant_accesses(customer):
    """Akses portal yang sudah disetujui untuk satu pelanggan."""
    return [
        access for access in portal_accesses_for_customer(customer)
        if access.status == PortalTenantAccess.Status.APPROVED
    ]


def resolve_portal_tenant(customer, tenant_id=None):
    """Tenant yang dipakai pelanggan di portal.

    Hanya tenant dengan akses ``approved`` yang bisa dipilih. Bila
    ``tenant_id`` tidak tersedia atau tidak lagi disetujui, memakai tenant
    approved pertama (diurutkan nama tenant).
    """
    accesses = approved_tenant_accesses(customer)
    if tenant_id:
        try:
            wanted = int(tenant_id)
        except (TypeError, ValueError):
            wanted = None
        if wanted is not None:
            for access in accesses:
                if access.tenant_id == wanted:
                    return access.tenant
    if accesses:
        return accesses[0].tenant
    return None


def request_tenant_access(*, customer, tenant_slug, note=""):
    """Pelanggan meminta akses portal pada satu tenant.

    Permintaan baru berstatus ``pending``; tenant wajib menyetujuinya sebelum
    pelanggan dapat memakai portal tenant tersebut.
    """
    slug = (tenant_slug or "").strip()
    if not slug:
        raise ValueError("Isi nama atau alamat tenant yang dituju.")
    tenant = Tenant.objects.filter(
        slug__iexact=slug, status=Tenant.Status.ACTIVE,
    ).first()
    if tenant is None:
        tenant = Tenant.objects.filter(
            name__iexact=slug, status=Tenant.Status.ACTIVE,
        ).first()
    if tenant is None:
        raise ValueError("Tenant tidak ditemukan atau belum aktif.")

    note = (note or "").strip()[:240]
    with transaction.atomic():
        access = (
            PortalTenantAccess.objects.select_for_update()
            .filter(tenant=tenant, customer=customer)
            .first()
        )
        if access is None:
            access = PortalTenantAccess(
                tenant=tenant, customer=customer, note=note,
                requested_at=timezone.now(),
            )
            try:
                # Savepoint supaya IntegrityError tidak merusak transaksi luar.
                with transaction.atomic():
                    access.save()
            except IntegrityError:
                access = (
                    PortalTenantAccess.objects.select_for_update()
                    .filter(tenant=tenant, customer=customer)
                    .first()
                )
                if access is None:
                    raise
        elif access.status in _REQUESTABLE_STATUSES:
            access.status = PortalTenantAccess.Status.PENDING
            access.requested_at = timezone.now()
            access.decided_by = None
            access.decided_at = None
            access.note = note
            access.save()
    return access


def portal_accesses_for_tenant(tenant, *, status=None):
    """Daftar akses portal pada satu tenant (seluruh pelanggan)."""
    queryset = (
        PortalTenantAccess.objects.filter(tenant=tenant)
        .select_related("customer", "decided_by")
        .order_by("-requested_at", "-id")
    )
    if status:
        queryset = queryset.filter(status=status)
    return queryset


def _decide_access(*, tenant, access_id, user, status, note="", allowed_statuses=None, after=None):
    """Ubah status akses portal dengan baris terkunci.

    ``after`` adalah callback yang dijalankan di dalam transaksi yang sama,
    dipakai ``approve_portal_access`` untuk menyiapkan tautan Customer.
    """
    note = (note or "").strip()[:240]
    with transaction.atomic():
        access = (
            PortalTenantAccess.objects.select_for_update()
            .filter(pk=access_id, tenant=tenant)
            .select_related("customer")
            .first()
        )
        if access is None:
            raise ValueError("Permintaan akses tidak ditemukan pada tenant ini.")
        if allowed_statuses and access.status not in allowed_statuses:
            raise ValueError(
                f"Status akses saat ini {access.get_status_display()} tidak dapat diubah "
                "menjadi status tersebut."
            )
        access.status = status
        access.decided_by = user
        access.decided_at = timezone.now()
        if note:
            access.note = note
        access.save()
        if after is not None:
            after(access)
    return access


def _ensure_customer_link(tenant, access, user):
    """Buat atau aktifkan tautan Customer pembeli untuk akses portal."""
    link = TenantCustomer.objects.filter(
        tenant=tenant, customer=access.customer,
    ).first()
    if link is None:
        link = TenantCustomer(
            tenant=tenant, customer=access.customer,
            is_buyer=True, is_active=True, created_by=user,
        )
        link.save()
    elif not link.is_buyer or not link.is_active:
        link.is_buyer = True
        link.is_active = True
        link.save(update_fields=["is_buyer", "is_active", "updated_at"])


def _after_approve(tenant, access, user):
    """Siapkan tautan pelanggan lalu kabari pelanggan lewat notifikasi."""
    _ensure_customer_link(tenant, access, user)
    notify_access_decided(tenant, access, approved=True)


def approve_portal_access(*, tenant, access_id, user, note=""):
    """Setujui akses portal pelanggan; tautan Customer dibuat/aktifkan."""
    return _decide_access(
        tenant=tenant, access_id=access_id, user=user,
        status=PortalTenantAccess.Status.APPROVED, note=note,
        after=lambda access: _after_approve(tenant, access, user),
    )


def restore_portal_access(*, tenant, access_id, user, note=""):
    """Aktifkan kembali akses yang sebelumnya ditolak atau dicabut."""
    return _decide_access(
        tenant=tenant, access_id=access_id, user=user,
        status=PortalTenantAccess.Status.APPROVED, note=note,
        allowed_statuses={
            PortalTenantAccess.Status.REJECTED,
            PortalTenantAccess.Status.REVOKED,
        },
        after=lambda access: _after_approve(tenant, access, user),
    )


def reject_portal_access(*, tenant, access_id, user, note=""):
    """Tolak permintaan akses portal pelanggan."""
    return _decide_access(
        tenant=tenant, access_id=access_id, user=user,
        status=PortalTenantAccess.Status.REJECTED, note=note,
        allowed_statuses={PortalTenantAccess.Status.PENDING},
        after=lambda access: notify_access_decided(tenant, access, approved=False),
    )


def revoke_portal_access(*, tenant, access_id, user, note=""):
    """Cabut akses portal pelanggan yang sedang aktif."""
    return _decide_access(
        tenant=tenant, access_id=access_id, user=user,
        status=PortalTenantAccess.Status.REVOKED, note=note,
        allowed_statuses={PortalTenantAccess.Status.APPROVED},
    )


def is_staff_user(user):
    """True bila pengguna adalah staf tenant (bukan pelanggan portal)."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return Membership.objects.filter(user=user, is_active=True).exists()
