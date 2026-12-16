"""Notifikasi Portal Pelanggan: panen, keputusan akses, dan tagihan.

Notifikasi dibuat sistem saat kejadian terjadi; tidak ada tombol "kirim".
Semua query dibatasi **tenant dan pelanggan** (dua lapis) secara eksplisit.

Isi notifikasi hanya data yang boleh dilihat pelanggan: jenis jamur, kg,
dan status. Lot, HPP, reject, write-off, serta overhead tidak pernah ikut.
"""

from django.utils import timezone

from core.angka import format_angka

from ...models import Customer, PortalNotification, PortalTenantAccess
from ...services import feature_enabled


def approved_portal_customers(tenant):
    """Customer yang akses portalnya sudah disetujui tenant ini."""
    return (
        Customer.objects.filter(
            portal_accesses__tenant=tenant,
            portal_accesses__status=PortalTenantAccess.Status.APPROVED,
        )
        .distinct()
        .order_by("id")
    )


def notify_harvest_available(tenant, harvest):
    """Kabari pelanggan portal bahwa panen baru tersedia.

    Notifikasi hanya dibuat bila fitur ``portal-customer`` aktif dan ada
    pelanggan dengan akses ``approved`` pada tenant tersebut.
    """
    if not feature_enabled(tenant, "portal-customer"):
        return []
    variety = harvest.allocation.variety
    notifications = []
    for customer in approved_portal_customers(tenant):
        notifications.append(
            PortalNotification.objects.create(
                tenant=tenant,
                customer=customer,
                kind=PortalNotification.Kind.HARVEST,
                title=f"Panen {variety.name} tersedia",
                body=(
                    f"{format_angka(harvest.quantity_kg)} kg {variety.name} "
                    "baru dipanen dan siap dipesan."
                ),
                harvest=harvest,
                variety=variety,
                quantity_kg=harvest.quantity_kg,
            )
        )
    return notifications


def notify_access_decided(tenant, access, *, approved):
    """Kabari pelanggan tentang keputusan akses tenant."""
    if not feature_enabled(tenant, "portal-customer"):
        return None
    if approved:
        title = "Akses portal disetujui"
        body = f"Anda dapat memakai portal {tenant.name} sekarang."
        kind = PortalNotification.Kind.ACCESS_APPROVED
    else:
        title = "Akses portal ditolak"
        body = f"Permintaan akses {tenant.name} belum disetujui."
        kind = PortalNotification.Kind.ACCESS_REJECTED
    return PortalNotification.objects.create(
        tenant=tenant,
        customer=access.customer,
        kind=kind,
        title=title,
        body=body,
    )


def notify_invoice_issued(tenant, customer, invoice):
    """Kabari pelanggan bahwa tagihan baru diterbitkan."""
    return PortalNotification.objects.create(
        tenant=tenant,
        customer=customer,
        kind=PortalNotification.Kind.INVOICE_ISSUED,
        title=f"Tagihan {invoice.invoice_number} terbit",
        body=(
            f"Total tagihan Rp {format_angka(invoice.total)}. "
            "Pembayaran dapat dilakukan lewat portal."
        ),
        invoice=invoice,
    )


def portal_notifications(tenant, customer, *, unread_only=False):
    """Notifikasi satu pelanggan pada satu tenant."""
    queryset = PortalNotification.objects.filter(
        tenant=tenant, customer=customer,
    ).select_related("variety", "invoice")
    if unread_only:
        queryset = queryset.filter(read_at__isnull=True)
    return queryset


def unread_notification_count(tenant, customer):
    """Jumlah notifikasi yang belum dibaca pelanggan."""
    return PortalNotification.objects.filter(
        tenant=tenant, customer=customer, read_at__isnull=True,
    ).count()


def mark_notifications_read(tenant, customer, *, notification_id=None):
    """Tandai notifikasi pelanggan sebagai sudah dibaca.

    Tanpa ``notification_id`` semua notifikasi yang belum dibaca pada tenant
    tersebut ditandai; dengan ``notification_id`` hanya notifikasi itu.
    """
    queryset = PortalNotification.objects.filter(
        tenant=tenant, customer=customer, read_at__isnull=True,
    )
    if notification_id is not None:
        queryset = queryset.filter(pk=notification_id)
    return queryset.update(read_at=timezone.now())
