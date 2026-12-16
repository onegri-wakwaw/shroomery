"""Mencatat run Sterilisasi FIFO, reject, dan snapshot biaya secara atomik."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from core.sterilization import allocate_reject_proportionally, sterilization_cost

from ..inventory.material_stock import post_material_movement
from .machines import prepare_machine_usage, record_machine_usage
from ...models import BaglogLogging, Material, MaterialBalance, MaterialMovement, ProductionMachine, ProductionMachineCategory, SterilizationInput, SterilizationRun, SterilizationRunMaterial, Tenant


MONEY_PLACES = Decimal("0.0001")


def source_cost_per_baglog(logging):
    """Biaya kumulatif Mixing+Logging per jumlah baglog aktual Logging.

    Komponen menjadi fallback untuk catatan lama yang belum memiliki total_cost
    terisi, tanpa menggandakan biaya pada catatan yang sudah punya total.
    """
    mixing = logging.mixing_batch
    mixing_total = Decimal(mixing.total_cost)
    if mixing_total == 0:
        mixing_total = sum((Decimal(mixing.material_cost), Decimal(mixing.machine_overhead), Decimal(mixing.labor_cost)), Decimal("0"))
    logging_total = Decimal(logging.total_cost)
    if logging_total == 0:
        logging_total = Decimal(logging.material_cost) + Decimal(logging.machine_overhead)
    total_source_cost = mixing_total + logging_total
    return (total_source_cost / Decimal(logging.baglog_count)).quantize(
        MONEY_PLACES, rounding=ROUND_HALF_UP,
    )


def available_logging_queue(tenant, *, lock=False):
    """Kembalikan saldo lot Logging yang belum masuk run Sterilisasi."""
    records = BaglogLogging.objects.filter(tenant=tenant)
    if lock:
        records = records.select_for_update(of=("self",))
    records = records.select_related("mixing_batch").prefetch_related(
        "sterilization_inputs",
    ).order_by("process_date", "id")
    queue = []
    for record in records:
        consumed = sum(item.loaded_count for item in record.sterilization_inputs.all())
        remaining = record.baglog_count - consumed
        if remaining > 0:
            queue.append({"logging": record, "remaining": remaining})
    return queue


def _fifo_contributions(queue, *, limit):
    contributions = []
    remaining_capacity = limit
    for item in queue:
        record = item["logging"]
        amount = min(item["remaining"], remaining_capacity)
        contributions.append((record, amount, source_cost_per_baglog(record)))
        remaining_capacity -= amount
        if remaining_capacity == 0:
            break
    return contributions


def _selected_contributions(queue, *, source_lines, capacity):
    available_by_id = {item["logging"].pk: item["remaining"] for item in queue}
    logging_by_id = {item["logging"].pk: item["logging"] for item in queue}
    contributions = []
    selected_ids = set()
    total_loaded = 0
    for line in source_lines:
        try:
            logging_id = int(line["logging_id"])
            quantity = int(line["loaded_count"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Pilihan lot Sterilisasi tidak valid.") from None
        if logging_id in selected_ids:
            raise ValueError("Lot Logging yang sama tidak boleh dipilih lebih dari satu kali.")
        selected_ids.add(logging_id)
        logging = logging_by_id.get(logging_id)
        if logging is None:
            raise ValueError("Lot Logging tidak tersedia untuk tenant ini atau saldonya sudah habis.")
        if quantity <= 0:
            raise ValueError("Jumlah per lot Logging harus lebih besar dari nol.")
        available = available_by_id[logging_id]
        if quantity > available:
            raise ValueError(f"Jumlah lot {logging.log_number} melebihi sisa {available} baglog.")
        total_loaded += quantity
        contributions.append((logging, quantity, source_cost_per_baglog(logging)))
    if not contributions:
        raise ValueError("Pilih minimal satu lot Logging untuk run Sterilisasi.")
    if total_loaded > capacity:
        raise ValueError(f"Total muatan {total_loaded} melebihi kapasitas Steamer {capacity} baglog.")
    return contributions


@transaction.atomic
def create_sterilization_run(*, tenant, user, process_date, machine_id, reject_count, material_lines=(), duration_hours=None, source_lines=None):
    """Buat run selesai dari antrean Logging FIFO dan lot Sterilisasi baru."""
    # Kunci Tenant lebih dulu (pola semua alur tulis lain) untuk menghindari
    # deadlock lock-inversion terhadap alur Mixing/Inokulasi yang mengunci
    # Tenant lalu mesin.
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    machine = ProductionMachine.objects.select_for_update(of=("self",)).select_related(
        "category_config", "energy_type_config__material",
    ).filter(
        tenant=tenant,
        pk=machine_id,
        category=ProductionMachine.Category.STEAMER,
        is_active=True,
        steamer_capacity__gt=0,
    ).first()
    if machine is None:
        raise ValueError("Steamer tidak tersedia atau belum memiliki kapasitas untuk tenant ini.")

    capacity = machine.steamer_capacity
    queue = available_logging_queue(tenant, lock=True)
    contributions = (
        _fifo_contributions(queue, limit=capacity)
        if source_lines is None else _selected_contributions(
            queue, source_lines=source_lines, capacity=capacity,
        )
    )
    if not contributions:
        raise ValueError("Belum ada baglog Logging yang tersedia di antrean Sterilisasi.")

    quantities = [amount for _, amount, _ in contributions]
    source_costs = [cost for _, _, cost in contributions]
    loaded_count = sum(quantities)
    prepared_machine_usage = None
    if machine.configuration_status == ProductionMachine.ConfigurationStatus.READY:
        prepared_machine_usage = prepare_machine_usage(
            tenant=tenant,
            machine=machine,
            process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
            process_date=process_date,
            process_quantity=loaded_count,
            duration_hours=duration_hours,
            lock=True,
        )
    elif (
        machine.category_config_id or machine.energy_type_config_id
        or machine.energy_mode != ProductionMachine.EnergyMode.NEEDS_MAPPING
        or machine.energy_consumption_per_hour is not None
    ):
        raise ValueError("Mesin belum dipetakan dan tidak dapat dipakai pada transaksi baru.")
    elif duration_hours not in (None, ""):
        duration_hours = Decimal(duration_hours).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if duration_hours <= 0:
            raise ValueError("Durasi Sterilisasi harus lebih besar dari nol.")
    if int(reject_count) >= loaded_count:
        raise ValueError("Jumlah reject harus lebih kecil dari jumlah yang dimuat agar Lot Sterilisasi memiliki baglog baik.")
    reject_allocations = allocate_reject_proportionally(quantities, reject_count)
    material_cost = Decimal("0")
    material_snapshots = []
    lines = list(material_lines)
    material_ids = [material.pk for material, _ in lines]
    if (
        prepared_machine_usage and prepared_machine_usage["material"]
        and prepared_machine_usage["material"].pk in material_ids
    ):
        raise ValueError("Material energi yang dikonsumsi otomatis tidak boleh ditambahkan lagi sebagai bahan manual.")
    if len(material_ids) != len(set(material_ids)):
        raise ValueError("Setiap bahan Sterilisasi hanya boleh dipilih satu kali.")
    for material, quantity in lines:
        locked_material = Material.objects.select_for_update(of=("self",)).filter(
            pk=material.pk,
            tenant=tenant,
            is_active=True,
            kind__in=[Material.Kind.RAW, Material.Kind.ENERGY],
            production_phases__tenant=tenant,
            production_phases__code="sterilization",
            material_use__tenant=tenant,
            material_use__code__in=["baglog", "both"],
            unit__tenant=tenant,
        ).first()
        if locked_material is None:
            raise ValueError("Bahan tidak tersedia untuk Sterilisasi tenant ini.")
        balance, _ = MaterialBalance.objects.select_for_update(of=("self",)).get_or_create(material=locked_material)
        quantity = Decimal(quantity)
        if quantity <= 0:
            raise ValueError("Jumlah bahan Sterilisasi harus lebih besar dari nol.")
        if balance.on_hand < quantity:
            raise ValueError(f"Stok {locked_material.name} tidak mencukupi. Tersedia {balance.on_hand} {locked_material.unit.code}.")
        unit_cost = balance.average_unit_cost if balance.on_hand > 0 else Decimal("0")
        line_cost = (quantity * unit_cost).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        material_cost += line_cost
        material_snapshots.append((locked_material, quantity, unit_cost, line_cost))

    machine_direct_cost = prepared_machine_usage["direct_cost"] if prepared_machine_usage else Decimal("0")
    machine_material_cost = prepared_machine_usage["material_cost"] if prepared_machine_usage else Decimal("0")
    totals = sterilization_cost(
        contribution_quantities=quantities,
        contribution_unit_costs=source_costs,
        direct_cost=machine_direct_cost,
        material_cost=material_cost + machine_material_cost,
        reject_count=reject_count,
    )
    input_costs = [
        (Decimal(amount) * source_cost).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        for amount, source_cost in zip(quantities, source_costs)
    ]
    input_costs[-1] += totals["input_cost"] - sum(input_costs, Decimal("0"))

    run = SterilizationRun.objects.create(
        tenant=tenant,
        process_date=process_date,
        machine=machine,
        steamer_capacity=capacity,
        effective_capacity=min(capacity, loaded_count),
        loaded_count=loaded_count,
        reject_count=totals["reject_count"],
        good_count=totals["good_count"],
        input_cost=totals["input_cost"],
        material_cost=totals["material_cost"],
        direct_cost=totals["direct_cost"],
        total_cost=totals["total_cost"],
        reject_memo=totals["reject_memo"],
        cost_per_baglog=totals["cost_per_baglog"],
        duration_hours=(
            prepared_machine_usage["duration_hours"] if prepared_machine_usage
            else duration_hours
        ),
        created_by=user,
    )
    for material, quantity, unit_cost, line_cost in material_snapshots:
        SterilizationRunMaterial.objects.create(
            run=run, material=material, quantity=quantity, unit_cost=unit_cost, line_cost=line_cost,
        )
        post_material_movement(
            tenant=tenant,
            material_id=material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION,
            quantity=quantity,
            note=f"Pemakaian Sterilisasi {run.run_number}",
            user=user,
        )

    if prepared_machine_usage:
        record_machine_usage(
            tenant=tenant, user=user, document=run, prepared=prepared_machine_usage,
        )

    for (logging, amount, source_cost), reject_for_source, input_cost in zip(contributions, reject_allocations, input_costs):
        SterilizationInput.objects.create(
            run=run,
            logging=logging,
            loaded_count=amount,
            reject_count=reject_for_source,
            good_count=amount - reject_for_source,
            source_cost_per_baglog=source_cost,
            input_cost=input_cost,
        )
    return run
