"""Pembacaan saldo dan pemindahan lot baglog secara atomik."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from ...models import (
    BaglogLocation, BaglogLogging, BaglogRack, BaglogRackStockMovement,
    BaglogReservationMovement, InoculationAllocation, InoculationRun, MixingBatch,
    SterilizationRun, Tenant,
)


def baglog_stock_rows(tenant):
    """Kembalikan saldo positif per lot, lokasi, dan rak dalam tenant."""
    totals = {}
    movements = BaglogRackStockMovement.objects.filter(
        allocation__run__tenant=tenant,
    ).select_related("allocation__run", "allocation__variety", "location", "rack")
    for movement in movements:
        key = (movement.allocation_id, movement.location_id, movement.rack_id)
        row = totals.setdefault(key, {
            "allocation": movement.allocation,
            "location": movement.location,
            "rack": movement.rack,
            "quantity": 0,
        })
        row["quantity"] += movement.quantity_delta
    return [row for row in totals.values() if row["quantity"] > 0]


def baglog_readiness(allocation, *, today=None):
    """Perkirakan kesiapan jual dari tanggal Inokulasi dan masa varietas."""
    today = today or timezone.localdate()
    incubation_days = allocation.variety.incubation_days
    if incubation_days is None:
        return {
            "ready_date": None,
            "days_until_ready": None,
            "readiness_status": "unconfigured",
        }

    ready_date = allocation.run.process_date + timedelta(days=incubation_days)
    days_until_ready = (ready_date - today).days
    if days_until_ready <= 0:
        status = "ready"
    elif days_until_ready <= 7:
        status = "soon"
    else:
        status = "incubating"
    return {
        "ready_date": ready_date,
        "days_until_ready": days_until_ready,
        "readiness_status": status,
    }


def _balance_for(allocation, location, rack):
    return sum(
        BaglogRackStockMovement.objects.filter(allocation=allocation, location=location, rack=rack)
        .values_list("quantity_delta", flat=True)
    )


@transaction.atomic
def move_baglog_to_rack(
    *, tenant, user, allocation_id, quantity, target_location_id=None,
    target_rack_id=None, source_location_id=None, source_rack_id=None,
    source_kind=None, target_kind=None, reject_count=0, transfer_date=None,
):
    """Pindahkan saldo satu lot antar lokasi/rak dalam satu tenant."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    allocation = InoculationAllocation.objects.select_for_update(of=("self",)).select_related("run", "variety").filter(
        pk=allocation_id, run__tenant=tenant,
    ).first()
    if allocation is None:
        raise ValueError("Lot baglog tidak ditemukan pada tenant ini.")

    source_location = _locked_location(source_location_id, tenant, allow_inactive=True)
    if source_location_id is None and source_rack_id is None:
        source_location = BaglogLocation.objects.select_for_update(of=("self",)).filter(
            tenant=tenant, name="Inkubasi — belum ditempatkan",
        ).first()
    target_location = _locked_location(target_location_id, tenant)
    source_rack = _locked_rack(source_rack_id, tenant, allow_inactive=True)
    target_rack = _locked_rack(target_rack_id, tenant)

    if source_rack:
        if source_location and source_location.pk != source_rack.location_id:
            raise ValueError("Rak sumber tidak berada di lokasi sumber yang dipilih.")
        source_location = source_rack.location
    if target_rack:
        if target_location and target_location.pk != target_rack.location_id:
            raise ValueError("Rak tujuan tidak berada di lokasi tujuan yang dipilih.")
        target_location = target_rack.location
    if source_location == target_location and source_rack == target_rack:
        raise ValueError("Lokasi sumber dan tujuan harus berbeda.")
    if source_kind and source_location and source_location.kind != source_kind:
        raise ValueError("Lokasi asal tidak sesuai dengan alur transfer yang dipilih.")
    if target_kind and target_location and target_location.kind != target_kind:
        raise ValueError("Lokasi tujuan tidak sesuai dengan alur transfer yang dipilih.")

    try:
        amount = int(quantity)
    except (TypeError, ValueError) as error:
        raise ValueError("Jumlah baglog harus berupa bilangan bulat.") from error
    if amount <= 0:
        raise ValueError("Jumlah baglog yang dipindahkan harus lebih besar dari nol.")
    try:
        reject = int(reject_count)
    except (TypeError, ValueError) as error:
        raise ValueError("Jumlah baglog reject harus berupa bilangan bulat.") from error
    if reject < 0 or reject >= amount:
        raise ValueError("Jumlah reject harus nol atau lebih kecil dari jumlah baglog yang diperiksa.")
    good = amount - reject
    if good <= 0:
        raise ValueError("Jumlah baglog baik yang dipindahkan harus lebih besar dari nol.")

    list(BaglogRackStockMovement.objects.select_for_update(of=("self",)).filter(
        allocation=allocation,
    ).order_by("id").values_list("id", flat=True))
    source_balance = _balance_for(allocation, source_location, source_rack)
    reserved = sum(
        BaglogReservationMovement.objects.filter(
            reservation__allocation=allocation, reservation__rack=source_rack,
        ).values_list("quantity_delta", flat=True)
    )
    if source_balance - max(reserved, 0) < amount:
        raise ValueError(
            f"Stok lot {allocation.lot_number} di lokasi sumber tidak mencukupi setelah reservasi penjualan."
        )

    source_label = source_rack.name if source_rack else source_location.name if source_location else "belum ditempatkan"
    target_label = target_rack.name if target_rack else target_location.name if target_location else "belum ditempatkan"
    date_note = f" pada {transfer_date:%d/%m/%Y}" if transfer_date else ""
    BaglogRackStockMovement.objects.create(
        allocation=allocation, location=source_location, rack=source_rack,
        quantity_delta=-good, note=f"Pemindahan ke {target_label}{date_note}", created_by=user,
    )
    if reject:
        BaglogRackStockMovement.objects.create(
            allocation=allocation, location=source_location, rack=source_rack,
            quantity_delta=-reject, note=f"Reject saat transfer ke Inkubasi{date_note}", created_by=user,
        )
    BaglogRackStockMovement.objects.create(
        allocation=allocation, location=target_location, rack=target_rack,
        quantity_delta=good, note=f"Pemindahan dari {source_label}{date_note}", created_by=user,
    )
    return allocation


def rack_stock_rows(tenant, rack):
    """Saldo per lot pada satu rak; digunakan saat scan QR dan transfer keluar."""
    return [row for row in baglog_stock_rows(tenant) if row["rack"] and row["rack"].pk == rack.pk]


@transaction.atomic
def transfer_baglog_to_kumbung(*, tenant, user, allocation_id, source_rack_id, target_rack_id, good_count, reject_count=0):
    """Pindahkan baglog baik ke rak Kumbung dan afkir reject secara atomik."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    allocation = InoculationAllocation.objects.select_for_update(of=("self",)).select_related("run").filter(
        pk=allocation_id, run__tenant=tenant,
    ).first()
    if allocation is None:
        raise ValueError("Lot baglog tidak ditemukan pada tenant ini.")
    source_rack = _locked_rack(source_rack_id, tenant, allow_inactive=True)
    target_rack = _locked_rack(target_rack_id, tenant)
    if source_rack.location.kind != BaglogLocation.Kind.INCUBATION:
        raise ValueError("Rak asal harus berada di ruang inkubasi.")
    if target_rack.location.kind != BaglogLocation.Kind.KUMBUNG:
        raise ValueError("Rak tujuan harus berada di Kumbung.")
    try:
        good = int(good_count)
        reject = int(reject_count)
    except (TypeError, ValueError) as error:
        raise ValueError("Jumlah baglog baik dan reject harus berupa bilangan bulat.") from error
    if good <= 0 or reject < 0:
        raise ValueError("Jumlah baglog baik harus lebih dari nol dan reject tidak boleh negatif.")
    list(BaglogRackStockMovement.objects.select_for_update(of=("self",)).filter(
        allocation=allocation,
    ).order_by("id").values_list("id", flat=True))
    source_balance = _balance_for(allocation, source_rack.location, source_rack)
    if source_balance < good + reject:
        raise ValueError(f"Stok lot {allocation.lot_number} di rak asal tidak mencukupi.")
    wip_quantity = _wip_baglog_quantity(tenant)
    good_movement = BaglogRackStockMovement.objects.create(
        allocation=allocation, location=source_rack.location, rack=source_rack,
        quantity_delta=-good, note=f"Transfer ke Kumbung {target_rack.code or target_rack.name}", created_by=user,
    )
    BaglogRackStockMovement.objects.create(
        allocation=allocation, location=target_rack.location, rack=target_rack,
        quantity_delta=good, note=f"Baglog baik dari Inkubasi {source_rack.code or source_rack.name}", created_by=user,
    )
    if reject:
        BaglogRackStockMovement.objects.create(
            allocation=allocation, location=source_rack.location, rack=source_rack,
            quantity_delta=-reject, note="Reject saat transfer ke Kumbung", created_by=user,
        )
    _post_transfer_journal(
        tenant=tenant, user=user, allocation=allocation, movement=good_movement,
        quantity=good + reject, remaining_quantity=wip_quantity,
        good_count=good, reject_count=reject,
    )
    return allocation


def _wip_baglog_quantity(tenant):
    """Perkiraan baglog hidup yang biayanya masih berada di WIP.

    Baglog dihitung selama masih di Mixing, Logging, Sterilisasi, atau inkubasi.
    Reject Sterilisasi/Inokulasi tidak dihitung karena biayanya sudah diserap
    baglog hidup; reject saat transfer masih ikut dihitung sampai keluar rak.
    """
    from django.db.models import Sum

    total = sum(
        MixingBatch.objects.filter(
            tenant=tenant, logging_record__isnull=True,
        ).values_list("estimated_baglog_count", flat=True)
    )
    for logging in BaglogLogging.objects.filter(tenant=tenant).annotate(
        used=Sum("sterilization_inputs__loaded_count"),
    ):
        total += max(logging.baglog_count - (logging.used or 0), 0)
    legacy_used = dict(
        InoculationRun.objects.filter(tenant=tenant, sources__isnull=True)
        .values("source_run_id").annotate(total=Sum("baglog_count"))
        .values_list("source_run_id", "total")
    )
    for run in SterilizationRun.objects.filter(tenant=tenant).annotate(
        used=Sum("inoculation_sources__baglog_count"),
    ):
        used = (run.used or 0) + legacy_used.get(run.pk, 0)
        total += max(run.good_count - used, 0)
    for delta in BaglogRackStockMovement.objects.filter(
        allocation__run__tenant=tenant,
        location__tenant=tenant,
        location__kind=BaglogLocation.Kind.INCUBATION,
    ).values_list("quantity_delta", flat=True):
        total += delta
    return total


def _post_transfer_journal(*, tenant, user, allocation, movement, quantity, remaining_quantity, good_count, reject_count):
    """Catat biaya WIP lot yang pindah ke Kumbung sebagai baglog siap jual."""
    from finance.api import post_baglog_transfer

    note = (
        f"Baglog siap jual {allocation.lot_number} · {allocation.variety.name} "
        f"({good_count} baglog, {reject_count} reject)"
    )
    post_baglog_transfer(
        tenant=tenant,
        transfer_id=movement.pk,
        date_value=timezone.localdate(),
        quantity=quantity,
        remaining_quantity=remaining_quantity,
        note=note,
        user=user,
    )


def _locked_location(location_id, tenant, allow_inactive=False):
    if location_id is None:
        return None
    locations = BaglogLocation.objects.select_for_update(of=("self",)).filter(pk=location_id, tenant=tenant)
    if not allow_inactive:
        locations = locations.filter(is_active=True)
    location = locations.first()
    if location is None:
        raise ValueError("Lokasi tidak aktif atau bukan milik tenant ini.")
    return location


def _locked_rack(rack_id, tenant, allow_inactive=False):
    if rack_id is None:
        return None
    # location boleh NULL; kunci hanya baris rak agar PostgreSQL tidak menolak
    # FOR UPDATE pada sisi luar join.
    racks = BaglogRack.objects.select_for_update(of=("self",)).select_related("location").filter(pk=rack_id, tenant=tenant)
    if not allow_inactive:
        racks = racks.filter(is_active=True)
    rack = racks.first()
    if rack is None:
        raise ValueError("Rak tidak aktif atau bukan milik tenant ini.")
    return rack
