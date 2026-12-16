"""Pencatatan batch Mixing dan snapshot biaya/stok secara atomik."""

from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from ...models import (
    Material,
    MaterialBalance,
    MaterialMovement,
    MixingBatch,
    MixingBatchMaterial,
    MixingRecipeVersion,
    ProductionMachine,
    ProductionMachineCategory,
    Tenant,
)
from .machines import prepare_process_machine_usages, record_machine_usage
from ..inventory.material_stock import post_material_movement


MONEY_PLACES = Decimal("0.0001")


def _money(value):
    return Decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


@transaction.atomic
def create_mixing_batch(*, tenant, user, process_date, recipe_version_id, material_lines, estimated_baglog_count, machine_ids=()):
    """Catat batch, konsumsi stok bahan, dan snapshot biaya dalam satu transaksi."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    version = None
    if recipe_version_id:
        version = MixingRecipeVersion.objects.select_for_update(of=("self",)).select_related("recipe").filter(
            pk=recipe_version_id, recipe__tenant=tenant, recipe__is_active=True,
        ).first()
        if version is None:
            raise ValueError("Resep tidak tersedia untuk tenant aktif.")

    try:
        estimated_baglog_count = int(estimated_baglog_count)
    except (TypeError, ValueError):
        raise ValueError("Perkiraan jumlah baglog harus berupa bilangan bulat.") from None
    if estimated_baglog_count <= 0:
        raise ValueError("Perkiraan jumlah baglog harus lebih besar dari nol.")

    lines = list(material_lines)
    if not lines:
        raise ValueError("Tambahkan minimal satu bahan untuk batch Mixing.")
    material_ids = [material.pk for material, _ in lines]
    if len(material_ids) != len(set(material_ids)):
        raise ValueError("Setiap bahan hanya boleh dipilih satu kali.")

    material_cost = Decimal("0")
    snapshots = []
    for material, quantity in lines:
        locked_material = Material.objects.select_for_update(of=("self",)).filter(
            pk=material.pk, tenant=tenant, is_active=True, kind=Material.Kind.RAW,
            production_phases__tenant=tenant, production_phases__code="mixing",
        ).first()
        if locked_material is None:
            raise ValueError("Bahan tidak tersedia untuk Mixing tenant ini.")
        balance, _ = MaterialBalance.objects.select_for_update(of=("self",)).get_or_create(material=locked_material)
        quantity = Decimal(quantity)
        if balance.on_hand < quantity:
            raise ValueError(f"Stok {locked_material.name} tidak mencukupi. Tersedia {balance.on_hand} {locked_material.unit.code}.")
        unit_cost = balance.average_unit_cost if balance.on_hand > 0 else Decimal("0")
        line_cost = _money(quantity * unit_cost)
        material_cost += line_cost
        snapshots.append((locked_material, quantity, unit_cost, line_cost))

    machine_cost, prepared_machine_usages = prepare_process_machine_usages(
        tenant=tenant, machine_ids=machine_ids,
        legacy_category=ProductionMachine.Category.MIXER,
        process_function=ProductionMachineCategory.ProcessFunction.MIXING,
        process_date=process_date, process_quantity=estimated_baglog_count,
    )

    labor_cost = Decimal("0")
    total_cost = _money(material_cost + machine_cost + labor_cost)
    per_baglog = _money(total_cost / Decimal(estimated_baglog_count))
    batch = MixingBatch.objects.create(
        tenant=tenant,
        process_date=process_date,
        recipe_version=version,
        estimated_baglog_count=estimated_baglog_count,
        material_cost=_money(material_cost),
        machine_overhead=_money(machine_cost),
        labor_cost=labor_cost,
        total_cost=total_cost,
        estimated_cost_per_baglog=per_baglog,
        created_by=user,
    )
    for material, quantity, unit_cost, line_cost in snapshots:
        MixingBatchMaterial.objects.create(
            batch=batch, material=material, quantity=quantity,
            unit_cost=unit_cost, line_cost=line_cost,
        )
        post_material_movement(
            tenant=tenant,
            material_id=material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION,
            quantity=quantity,
            note=f"Pemakaian Mixing {batch.batch_number}",
            user=user,
            recorded_at=None,
        )
    for prepared in prepared_machine_usages:
        record_machine_usage(tenant=tenant, user=user, document=batch, prepared=prepared)
    return batch
