"""Pencatatan panen jamur segar dari rak kumbung (DESAIN-PENJUALAN-JAMUR-SEGAR)."""

from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum

from ...models import (
    BaglogLocation,
    BaglogRack,
    BaglogRackStockMovement,
    Harvest,
    InoculationAllocation,
    Tenant,
)
from ..reports.periods import shift_month
from .overhead import fruiting_provisional

MONEY_PLACES = Decimal("0.0001")
RATE_PLACES = Decimal("0.00000001")


def kumbung_lot_options(tenant):
    """Pair rak-Kumbung dan lot dengan saldo baglog positif, untuk form panen."""
    rows = (
        BaglogRackStockMovement.objects.filter(
            rack__tenant=tenant,
            rack__is_active=True,
            rack__location__kind=BaglogLocation.Kind.KUMBUNG,
        )
        .values(
            "rack_id", "rack__code", "rack__name",
            "allocation_id", "allocation__lot_number",
        )
        .annotate(balance=Sum("quantity_delta"))
        .filter(balance__gt=0)
        .order_by("rack__code", "rack__name", "allocation_id")
    )
    return [
        {
            "rack_id": row["rack_id"],
            "rack_label": row["rack__code"] or row["rack__name"],
            "allocation_id": row["allocation_id"],
            "lot_label": row["allocation__lot_number"] or f"Lot #{row['allocation_id']}",
            "balance": row["balance"],
        }
        for row in rows
    ]


def month_harvest_summary(tenant, month_start):
    """Metrik panen satu bulan: kg, baglog diafkir, dan biaya rata-rata."""
    month_start = month_start.replace(day=1)
    harvests = list(
        Harvest.objects.filter(
            tenant=tenant,
            harvest_date__gte=month_start,
            harvest_date__lt=shift_month(month_start, 1),
        )
    )
    total_kg = sum((Decimal(item.quantity_kg) for item in harvests), Decimal("0"))
    total_cost = sum((Decimal(item.harvest_cost_total) for item in harvests), Decimal("0"))
    retired = sum(item.baglogs_retired for item in harvests)
    rate, _ = fruiting_provisional(tenant, month_start)
    return {
        "count": len(harvests),
        "total_kg": total_kg,
        "total_cost": total_cost,
        "baglogs_retired": retired,
        "avg_cost_per_kg": (total_cost / total_kg).quantize(RATE_PLACES, rounding=ROUND_HALF_UP) if total_kg else Decimal("0"),
        "provisional_oh_per_kg": rate,
    }


@transaction.atomic
def create_harvest(
    *,
    tenant,
    user,
    allocation_id,
    rack_id,
    harvest_date,
    quantity_kg,
    baglogs_retired=0,
    price_per_kg=None,
    note="",
):
    """Catat panen, mutasi afkir baglog, dan jurnal kapitalisasi secara atomik.

    Opsi A DESAIN-PENJUALAN-JAMUR-SEGAR §4.1: biaya baglog dikonversi saat
    baglog diafkir pada panen ini (``baglogs_retired × cost_per_baglog``
    snapshot alokasi); tarif overhead fruiting per kg dibekukan dari periode
    final terakhir (provisional) dan dikoreksi saat tutup bulan fruiting.
    """
    month_start = harvest_date.replace(day=1)
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    rack = BaglogRack.objects.select_for_update(of=("self",)).select_related("location").filter(
        pk=rack_id, tenant=tenant,
    ).first()
    if rack is None:
        raise ValueError("Rak tidak tersedia untuk tenant aktif.")
    if rack.location_id is None or rack.location.kind != BaglogLocation.Kind.KUMBUNG:
        raise ValueError("Panen hanya boleh dicatat dari rak Kumbung.")
    allocation = InoculationAllocation.objects.select_for_update(of=("self",)).select_related(
        "run", "variety",
    ).filter(pk=allocation_id, run__tenant=tenant).first()
    if allocation is None:
        raise ValueError("Lot tidak tersedia untuk tenant aktif.")

    quantity_kg = Decimal(quantity_kg)
    if quantity_kg <= 0:
        raise ValueError("Kg panen harus lebih besar dari nol.")
    baglogs_retired = int(baglogs_retired or 0)
    if baglogs_retired < 0:
        raise ValueError("Jumlah baglog diafkir tidak boleh negatif.")

    balance = sum(
        BaglogRackStockMovement.objects.filter(
            allocation=allocation,
            rack_id=rack.pk,
            rack__tenant=tenant,
        ).values_list("quantity_delta", flat=True)
    )
    if baglogs_retired > balance:
        raise ValueError(
            f"Baglog diafkir melebihi saldo lot pada rak "
            f"{rack.code or rack.name} (saldo {balance})."
        )

    baglog_cost = (Decimal(baglogs_retired) * Decimal(allocation.cost_per_baglog)).quantize(
        MONEY_PLACES, rounding=ROUND_HALF_UP,
    )
    oh_rate, oh_period = fruiting_provisional(tenant, month_start)
    fruiting_cost = (quantity_kg * oh_rate).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
    total_cost = baglog_cost + fruiting_cost
    cost_per_kg = (total_cost / quantity_kg).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)

    harvest = Harvest.objects.create(
        tenant=tenant,
        allocation=allocation,
        rack=rack,
        harvest_date=harvest_date,
        quantity_kg=quantity_kg,
        baglogs_retired=baglogs_retired,
        baglog_cost_converted=baglog_cost,
        oh_per_kg=oh_rate,
        oh_source_period=oh_period,
        harvest_cost_total=total_cost,
        cost_per_kg=cost_per_kg,
        price_per_kg=price_per_kg,
        note=note,
        created_by=user,
    )
    if baglogs_retired:
        BaglogRackStockMovement.objects.create(
            allocation=allocation,
            location=rack.location,
            rack=rack,
            quantity_delta=-baglogs_retired,
            note=f"Panen {harvest_date:%d/%m/%Y}: {baglogs_retired} baglog diafkir",
            created_by=user,
        )
    from finance.mushroom import post_harvest_journal

    harvest.finance_journal = post_harvest_journal(tenant=tenant, harvest=harvest, user=user)

    # Notifikasi Portal Pelanggan: panen baru dikabari pelanggan yang
    # aksesnya sudah disetujui tenant ini (bila fitur portal aktif).
    from ..portal.notifications import notify_harvest_available

    notify_harvest_available(tenant, harvest)
    return harvest