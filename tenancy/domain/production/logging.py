"""Pencatatan batch Logging dan konsumsi stok secara atomik."""

from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction

from .machines import prepare_process_machine_usages, record_machine_usage
from ..inventory.material_rules import baglog_quantity_for_material
from ..inventory.material_stock import post_material_movement
from ...models import (
    BaglogLogging,
    BaglogLoggingMaterial,
    Material,
    MaterialBalance,
    MaterialMovement,
    MixingBatch,
    ProductionMachine,
    ProductionMachineCategory,
    Tenant,
)


MONEY_PLACES = Decimal("0.0001")


def _money(value):
    return Decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


@transaction.atomic
def create_baglog_logging(*, tenant, user, process_date, mixing_batch_id, baglog_count, material_lines, machine_ids=()):
    """Simpan Logging, snapshot biaya, dan konsumsi bahan dalam satu transaksi."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    batch = MixingBatch.objects.select_for_update(of=("self",)).filter(tenant=tenant, pk=mixing_batch_id).first()
    if batch is None:
        raise ValueError("Hasil Mixing tidak tersedia untuk tenant aktif.")
    if BaglogLogging.objects.filter(tenant=tenant, mixing_batch=batch).exists():
        raise ValueError("Hasil Mixing ini sudah dicatat pada Logging.")
    baglog_count = int(baglog_count)
    if baglog_count <= 0:
        raise ValueError("Jumlah baglog Logging harus lebih besar dari nol.")
    lines = list(material_lines)
    ids = [material.pk for material, _ in lines]
    if len(ids) != len(set(ids)):
        raise ValueError("Setiap bahan Logging hanya boleh dipilih satu kali.")

    material_cost = Decimal("0")
    snapshots = []
    for material, quantity in lines:
        locked_material = Material.objects.select_for_update(of=("self",)).filter(
            pk=material.pk,
            tenant=tenant,
            is_active=True,
            kind__in=[Material.Kind.RAW, Material.Kind.SUPPORT],
            production_phases__tenant=tenant,
            production_phases__code="logging",
            material_use__tenant=tenant,
            material_use__code__in=["baglog", "both"],
            unit__tenant=tenant,
        ).first()
        if locked_material is None:
            raise ValueError("Bahan tidak tersedia untuk Logging tenant ini.")
        balance, _ = MaterialBalance.objects.select_for_update(of=("self",)).get_or_create(material=locked_material)
        auto_quantity = baglog_quantity_for_material(locked_material, baglog_count)
        quantity = auto_quantity if auto_quantity is not None else Decimal(quantity)
        if quantity <= 0:
            raise ValueError("Jumlah bahan Logging harus lebih besar dari nol.")
        if balance.on_hand < quantity:
            raise ValueError(f"Stok {locked_material.name} tidak mencukupi. Tersedia {balance.on_hand} {locked_material.unit.code}.")
        unit_cost = balance.average_unit_cost if balance.on_hand > 0 else Decimal("0")
        line_cost = _money(quantity * unit_cost)
        material_cost += line_cost
        snapshots.append((locked_material, quantity, unit_cost, line_cost))

    machine_overhead, prepared_machine_usages = prepare_process_machine_usages(
        tenant=tenant, machine_ids=machine_ids,
        legacy_category=ProductionMachine.Category.BAGLOG_PRESS,
        process_function=ProductionMachineCategory.ProcessFunction.LOGGING,
        process_date=process_date, process_quantity=baglog_count,
    )

    material_cost = _money(material_cost)
    machine_overhead = _money(machine_overhead)
    total_cost = _money(material_cost + machine_overhead)
    cost_per_baglog = _money(total_cost / Decimal(baglog_count))
    try:
        record = BaglogLogging.objects.create(
            tenant=tenant,
            process_date=process_date,
            mixing_batch=batch,
            baglog_count=baglog_count,
            material_cost=material_cost,
            machine_overhead=machine_overhead,
            total_cost=total_cost,
            cost_per_baglog=cost_per_baglog,
            created_by=user,
        )
    except IntegrityError as error:
        raise ValueError(
            "Catatan Logging tidak dapat disimpan karena konflik data. Muat ulang halaman dan coba kembali."
        ) from error

    for material, quantity, unit_cost, line_cost in snapshots:
        BaglogLoggingMaterial.objects.create(
            logging=record,
            material=material,
            quantity=quantity,
            unit_cost=unit_cost,
            line_cost=line_cost,
        )
        post_material_movement(
            tenant=tenant,
            material_id=material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION,
            quantity=quantity,
            note=f"Pemakaian Logging {record.log_number}",
            user=user,
        )
    for prepared in prepared_machine_usages:
        record_machine_usage(tenant=tenant, user=user, document=record, prepared=prepared)
    return record
