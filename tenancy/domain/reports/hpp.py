"""Agregasi laporan HPP dari snapshot alokasi Inokulasi."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from ...models import InoculationAllocation, ProductionOverheadPeriod
from .periods import month_label, month_value, parse_month, shift_month
from ..production.overhead import provisional_overhead_amount

COST_QUANTUM = Decimal("0.0001")
ZERO = Decimal("0")


@dataclass(frozen=True)
class HppLot:
    """Snapshot komponen biaya satu lot hasil Inokulasi."""
    process_date: date
    lot_number: str
    variety_name: str
    baglog_count: int
    reject_count: int
    good_count: int
    source_cost: Decimal
    seed_cost: Decimal
    shared_material_cost: Decimal
    machine_overhead: Decimal
    overhead_cost: Decimal
    total_cost: Decimal
    cost_per_baglog: Decimal
    reject_memo: Decimal

    @classmethod
    def from_allocation(cls, allocation, overhead_cost=ZERO):
        total_cost = allocation.total_cost + overhead_cost
        if allocation.good_count:
            cost_per_baglog = (total_cost / Decimal(allocation.good_count)).quantize(
                COST_QUANTUM, rounding=ROUND_HALF_UP,
            )
        else:
            cost_per_baglog = ZERO
        return cls(
            process_date=allocation.run.process_date,
            lot_number=allocation.lot_number or f"Lot #{allocation.pk}",
            variety_name=allocation.variety.name,
            baglog_count=allocation.baglog_count,
            reject_count=allocation.reject_count,
            good_count=allocation.good_count,
            source_cost=allocation.source_cost,
            seed_cost=allocation.seed_cost,
            shared_material_cost=allocation.shared_material_cost,
            machine_overhead=allocation.machine_overhead,
            overhead_cost=overhead_cost,
            total_cost=total_cost,
            cost_per_baglog=cost_per_baglog,
            reject_memo=allocation.reject_memo,
        )


@dataclass(frozen=True)
class HppTotals:
    """Jumlah unit dan biaya untuk sekumpulan lot."""
    baglog_count: int = 0
    reject_count: int = 0
    good_count: int = 0
    source_cost: Decimal = ZERO
    seed_cost: Decimal = ZERO
    shared_material_cost: Decimal = ZERO
    machine_overhead: Decimal = ZERO
    overhead_cost: Decimal = ZERO
    total_cost: Decimal = ZERO
    reject_memo: Decimal = ZERO

    @property
    def cost_per_baglog(self):
        if not self.good_count:
            return ZERO
        return (self.total_cost / Decimal(self.good_count)).quantize(
            COST_QUANTUM, rounding=ROUND_HALF_UP,
        )


@dataclass(frozen=True)
class HppMonth:
    """Ringkasan HPP untuk satu periode bulanan."""
    month_start: date
    label: str
    totals: HppTotals


@dataclass(frozen=True)
class HppReport:
    """Hasil laporan HPP dengan rincian lot, total, dan tren bulanan."""
    month_start: date
    month_label: str
    rows: list[HppLot]
    totals: HppTotals
    months: list[HppMonth]


def _overhead_rate_data(tenant):
    """Tarif final per bulan dan bulan yang sudah ditutup, sekali per laporan."""
    rows = ProductionOverheadPeriod.objects.filter(
        tenant=tenant,
        scope=ProductionOverheadPeriod.Scope.BAGLOG,
        status=ProductionOverheadPeriod.Status.FINAL,
    ).values_list("period", "rate_per_baglog")
    rates = {}
    final_months = set()
    for month_start, rate in rows:
        rates[month_start] = rate
        final_months.add(month_start)
    return rates, final_months


def _rate_before(rates, month_start):
    earlier = [period for period in rates if period < month_start]
    return rates[max(earlier)] if earlier else ZERO


def _logging_overhead_amount(logging, rates, final_months):
    allocation = getattr(logging, "overhead_allocation", None)
    if allocation is not None:
        return allocation.amount
    logging_month = logging.process_date.replace(day=1)
    if logging_month in final_months:
        return ZERO
    return provisional_overhead_amount(logging, _rate_before(rates, logging_month))


def _sterilization_overhead_per_good(sterilization_run, rates, final_months):
    """Overhead per baglog baik yang terserap ke satu run Sterilisasi."""
    if not sterilization_run.good_count:
        return ZERO
    total = ZERO
    for item in sterilization_run.inputs.all():
        amount = _logging_overhead_amount(item.logging, rates, final_months)
        total += (
            amount * Decimal(item.loaded_count)
            / Decimal(item.logging.baglog_count)
        )
    return (total / Decimal(sterilization_run.good_count)).quantize(
        COST_QUANTUM, rounding=ROUND_HALF_UP,
    )


def overhead_for_allocation(allocation, rates, final_months):
    """Bagian overhead Logging sumber yang menempel pada satu lot Inokulasi."""
    run = allocation.run
    if not run.baglog_count:
        return ZERO
    source_links = list(run.sources.all())
    if source_links:
        total = sum((
            _sterilization_overhead_per_good(link.sterilization_run, rates, final_months)
            * Decimal(link.baglog_count)
            for link in source_links
        ), ZERO)
    else:
        total = (
            _sterilization_overhead_per_good(run.source_run, rates, final_months)
            * Decimal(run.baglog_count)
        )
    share = Decimal(allocation.baglog_count) / Decimal(run.baglog_count)
    return (total * share).quantize(COST_QUANTUM, rounding=ROUND_HALF_UP)


def allocation_source_loggings(allocation):
    """Semua Logging yang menyumbang bahan ke satu lot Inokulasi."""
    run = allocation.run
    source_links = list(run.sources.all())
    if source_links:
        for link in source_links:
            for item in link.sterilization_run.inputs.all():
                yield item.logging
    elif run.source_run_id:
        for item in run.source_run.inputs.all():
            yield item.logging


def hpp_lots(tenant, month_start, rates=None, final_months=None):
    """Ambil snapshot HPP lot yang selesai pada bulan tertentu."""
    if rates is None or final_months is None:
        rates, final_months = _overhead_rate_data(tenant)
    next_month = shift_month(month_start, 1)
    allocations = (
        InoculationAllocation.objects.filter(
            run__tenant=tenant,
            run__process_date__gte=month_start,
            run__process_date__lt=next_month,
        )
        .select_related("run", "run__source_run", "variety")
        .prefetch_related(
            "run__sources__sterilization_run__inputs__logging__overhead_allocation",
            "run__source_run__inputs__logging__overhead_allocation",
        )
        .order_by("run__process_date", "lot_number", "id")
    )
    return [
        HppLot.from_allocation(
            allocation, overhead_for_allocation(allocation, rates, final_months),
        )
        for allocation in allocations
    ]


def summarize_lots(rows):
    """Jumlahkan komponen biaya dan kuantitas dari daftar lot."""
    totals = HppTotals()
    if not rows:
        return totals
    return HppTotals(
        baglog_count=sum(row.baglog_count for row in rows),
        reject_count=sum(row.reject_count for row in rows),
        good_count=sum(row.good_count for row in rows),
        source_cost=sum((row.source_cost for row in rows), ZERO),
        seed_cost=sum((row.seed_cost for row in rows), ZERO),
        shared_material_cost=sum((row.shared_material_cost for row in rows), ZERO),
        machine_overhead=sum((row.machine_overhead for row in rows), ZERO),
        overhead_cost=sum((row.overhead_cost for row in rows), ZERO),
        total_cost=sum((row.total_cost for row in rows), ZERO),
        reject_memo=sum((row.reject_memo for row in rows), ZERO),
    )


def build_report(tenant, month_start, *, month_count=12):
    """Bangun laporan HPP tenant untuk bulan terpilih dan tren sebelumnya."""
    rates, final_months = _overhead_rate_data(tenant)
    rows = hpp_lots(tenant, month_start, rates, final_months)
    months = []
    for offset in range(month_count):
        start = shift_month(month_start, -offset)
        month_rows = rows if offset == 0 else hpp_lots(tenant, start, rates, final_months)
        months.append(HppMonth(
            month_start=start,
            label=month_label(start),
            totals=summarize_lots(month_rows),
        ))
    return HppReport(
        month_start=month_start,
        month_label=month_label(month_start),
        rows=rows,
        totals=summarize_lots(rows),
        months=months,
    )
