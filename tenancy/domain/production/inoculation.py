"""Pencatatan Inokulasi, konsumsi bibit/penunjang, dan snapshot HPP."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from core.inoculation import inoculation_costs, weighted_source_unit_cost

from .machines import prepare_process_machine_usages, record_machine_usage
from ..inventory.material_filters import inoculation_materials, inoculation_preset_materials
from ..inventory.material_stock import post_material_movement
from ...models import (
    InoculationAllocation, InoculationRun, InoculationRunMaterial,
    InoculationRunSource, Material, MaterialBalance, MaterialMovement,
    ProductionMachine, ProductionMachineCategory, SterilizationRun, Tenant, Variety,
)

MONEY_PLACES = Decimal("0.0001")


@transaction.atomic
def create_inoculation_run(*, tenant, user, process_date, allocations, source_runs=None, source_run_id=None, material_lines=(), machine_id=None):
    """Catat run dan alokasi varietas dari campuran lot sumber secara atomik."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    if source_runs is None and source_run_id is not None:
        source_runs = [{
            "source_run_id": source_run_id,
            "baglog_count": sum(int(item["baglog_count"]) for item in allocations),
        }]
    source_runs = source_runs or []
    if not source_runs:
        raise ValueError("Pilih minimal satu lot Sterilisasi.")

    source_quantities = {}
    for item in source_runs:
        source_id = int(item["source_run_id"])
        quantity = int(item["baglog_count"])
        if source_id in source_quantities:
            raise ValueError("Lot Sterilisasi hanya boleh dipilih satu kali.")
        if quantity <= 0:
            raise ValueError("Jumlah yang diambil dari setiap lot Sterilisasi harus lebih besar dari nol.")
        source_quantities[source_id] = quantity

    sources = list(
        SterilizationRun.objects.select_for_update(of=("self",)).filter(
            tenant=tenant, pk__in=source_quantities,
        ).order_by("id")
    )
    source_by_id = {source.pk: source for source in sources}
    if len(source_by_id) != len(source_quantities):
        raise ValueError("Salah satu lot Sterilisasi tidak tersedia untuk tenant ini.")

    weighted_sources = []
    source_snapshots = []
    for source in sources:
        used = sum(InoculationRunSource.objects.select_for_update(of=("self",)).filter(
            sterilization_run=source,
        ).values_list("baglog_count", flat=True))
        # Kompatibilitas: run historis sebelum multi-lot memakai FK tunggal.
        used += sum(InoculationRun.objects.select_for_update(of=("self",)).filter(
            source_run=source,
        ).exclude(sources__isnull=False).values_list("baglog_count", flat=True))
        available = source.good_count - used
        quantity = source_quantities[source.pk]
        if quantity > available:
            raise ValueError(
                f"Jumlah lot {source.run_number} melebihi sisa {available} baglog."
            )
        weighted_sources.append({"quantity": quantity, "unit_cost": source.cost_per_baglog})
        source_cost = (source.cost_per_baglog * quantity).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        source_snapshots.append((source, quantity, source.cost_per_baglog, source_cost))

    weighted = weighted_source_unit_cost(weighted_sources)
    total_source_count = weighted["quantity"]
    total_count = 0
    normalized = []
    seen_varieties = set()
    for item in allocations:
        variety = Variety.objects.select_for_update(of=("self",)).filter(
            tenant=tenant, pk=item["variety_id"], is_active=True,
        ).first()
        if variety is None:
            raise ValueError("Jenis jamur tidak aktif atau bukan milik tenant ini.")
        if variety.pk in seen_varieties:
            raise ValueError("Jenis jamur hanya boleh dialokasikan satu kali.")
        seen_varieties.add(variety.pk)
        count = int(item["baglog_count"])
        rejected = int(item["reject_count"])
        if count <= 0 or rejected < 0 or rejected >= count:
            raise ValueError(f"Alokasi {variety.name} harus memiliki baglog baik dan reject lebih kecil dari jumlah alokasi.")
        seed = Material.objects.select_for_update(of=("self",)).filter(
            pk=item["seed_material_id"], tenant=tenant, is_active=True,
            kind=Material.Kind.RAW,
            material_use__tenant=tenant,
            material_use__code__in=["baglog", "both"],
            production_phases__tenant=tenant,
            production_phases__code="inoculation",
            unit__tenant=tenant,
        ).first()
        if seed is None:
            raise ValueError(f"Bahan bibit untuk {variety.name} tidak tersedia pada tenant ini.")
        if seed.seed_variety_id and seed.seed_variety_id != variety.pk:
            raise ValueError(f"Bahan bibit {seed.name} dipetakan untuk jenis jamur lain.")
        quantity = Decimal(item["seed_quantity"])
        if quantity <= 0:
            raise ValueError("Jumlah pemakaian bibit harus lebih besar dari nol.")
        balance, _ = MaterialBalance.objects.select_for_update(of=("self",)).get_or_create(material=seed)
        unit_cost = balance.average_unit_cost if balance.on_hand > 0 else seed.unit_price
        seed_cost = (quantity * unit_cost).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        normalized.append({
            "variety": variety, "baglog_count": count, "reject_count": rejected,
            "seed": seed, "seed_quantity": quantity, "seed_unit_cost": unit_cost,
            "seed_cost": seed_cost,
        })
        total_count += count
    if not normalized:
        raise ValueError("Tambahkan minimal satu alokasi jenis jamur.")
    if total_count != total_source_count:
        raise ValueError(
            f"Total alokasi {total_count} harus sama dengan jumlah lot sumber {total_source_count} baglog."
        )

    shared_snapshots = []
    shared_cost = Decimal("0")
    seen_materials = set()
    for material, quantity in material_lines:
        locked = Material.objects.select_for_update(of=("self",)).filter(
            pk=material.pk, tenant=tenant, is_active=True,
            kind=Material.Kind.SUPPORT,
            material_use__tenant=tenant, material_use__code__in=["baglog", "both"],
            production_phases__tenant=tenant, production_phases__code="inoculation",
            unit__tenant=tenant,
        ).first()
        if locked is None:
            raise ValueError("Bahan pendukung tidak tersedia untuk Inokulasi tenant ini.")
        if locked.pk in seen_materials:
            raise ValueError("Setiap bahan pendukung hanya boleh dipilih satu kali.")
        seen_materials.add(locked.pk)
        quantity = Decimal(quantity)
        if quantity <= 0:
            raise ValueError("Jumlah bahan pendukung harus lebih besar dari nol.")
        balance, _ = MaterialBalance.objects.select_for_update(of=("self",)).get_or_create(material=locked)
        if balance.on_hand < quantity:
            raise ValueError(f"Stok {locked.name} tidak mencukupi. Tersedia {balance.on_hand} {locked.unit.code}.")
        unit_cost = balance.average_unit_cost if balance.on_hand > 0 else locked.unit_price
        line_cost = (quantity * unit_cost).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        shared_cost += line_cost
        shared_snapshots.append((locked, quantity, unit_cost, line_cost))

    machine = None
    machine_overhead = Decimal("0.0000")
    prepared_machine_usages = []
    if machine_id not in (None, ""):
        try:
            machine_pk = int(machine_id)
        except (TypeError, ValueError) as error:
            raise ValueError("Pilihan mesin Inokulasi tidak valid.") from error
        machine = ProductionMachine.objects.select_for_update(of=("self",)).filter(
            pk=machine_pk, tenant=tenant, is_active=True,
            category=ProductionMachine.Category.INOCULATION,
        ).first()
        if machine is None:
            raise ValueError("Mesin Inokulasi tidak aktif atau bukan milik tenant ini.")
        machine_overhead, prepared_machine_usages = prepare_process_machine_usages(
            tenant=tenant, machine_ids=[machine.pk],
            legacy_category=ProductionMachine.Category.INOCULATION,
            process_function=ProductionMachineCategory.ProcessFunction.INOCULATION,
            process_date=process_date, process_quantity=total_count,
        )

    seed_totals = {}
    for item in normalized:
        seed_totals[item["seed"].pk] = seed_totals.get(item["seed"].pk, Decimal("0")) + item["seed_quantity"]
    for item in normalized:
        balance = MaterialBalance.objects.select_for_update(of=("self",)).get(material=item["seed"])
        if balance.on_hand < seed_totals[item["seed"].pk]:
            raise ValueError(f"Stok bibit {item['seed'].name} tidak mencukupi. Tersedia {balance.on_hand} {item['seed'].unit.code}.")

    cost_rows = inoculation_costs(
        source_unit_cost=weighted["unit_cost"],
        allocations=[{
            "input_count": item["baglog_count"], "reject_count": item["reject_count"],
            "seed_cost": item["seed_cost"],
        } for item in normalized],
        shared_material_cost=shared_cost,
        machine_overhead=machine_overhead,
        source_total_cost=weighted["total_cost"],
    )
    total_reject = sum(item["reject_count"] for item in normalized)
    run = InoculationRun.objects.create(
        tenant=tenant, source_run=source_by_id[source_snapshots[0][0].pk], process_date=process_date,
        machine=machine, baglog_count=total_count, reject_count=total_reject,
        good_count=total_count - total_reject, shared_material_cost=shared_cost,
        machine_overhead=machine_overhead,
        total_cost=sum((row["total_cost"] for row in cost_rows), Decimal("0")),
        reject_memo=sum((row["reject_memo"] for row in cost_rows), Decimal("0")),
        created_by=user,
    )
    for source, quantity, unit_cost, source_cost in source_snapshots:
        InoculationRunSource.objects.create(
            run=run, sterilization_run=source, baglog_count=quantity,
            cost_per_baglog=unit_cost, source_cost=source_cost,
        )
    for item, costs in zip(normalized, cost_rows):
        InoculationAllocation.objects.create(
            run=run, variety=item["variety"], baglog_count=item["baglog_count"],
            reject_count=item["reject_count"], good_count=costs["good_count"],
            seed_material=item["seed"], seed_quantity=item["seed_quantity"],
            seed_unit_cost=item["seed_unit_cost"], seed_cost=item["seed_cost"],
            source_cost=costs["source_cost"], shared_material_cost=costs["shared_material_cost"],
            machine_overhead=costs["machine_overhead"],
            total_cost=costs["total_cost"], reject_memo=costs["reject_memo"],
            cost_per_baglog=costs["cost_per_baglog"],
        )
        post_material_movement(
            tenant=tenant, material_id=item["seed"].pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=item["seed_quantity"],
            note=f"Bibit Inokulasi {run.run_number} · {item['variety'].name}", user=user,
        )
    for material, quantity, unit_cost, line_cost in shared_snapshots:
        InoculationRunMaterial.objects.create(
            run=run, material=material, quantity=quantity, unit_cost=unit_cost, line_cost=line_cost,
        )
        post_material_movement(
            tenant=tenant, material_id=material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=quantity,
            note=f"Bahan pendukung Inokulasi {run.run_number}", user=user,
        )
    for prepared in prepared_machine_usages:
        record_machine_usage(tenant=tenant, user=user, document=run, prepared=prepared)
    return run
