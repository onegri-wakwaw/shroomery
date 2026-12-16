"""Snapshot HPP penjualan baglog dan penyesuaian late cost."""

from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from ...models import BaglogInvoice, BaglogInvoiceLine, BaglogLateCost, ProductionOverheadPeriod
from ..reports.hpp import (
    HppLot, _overhead_rate_data, allocation_source_loggings,
    overhead_for_allocation,
)
from ..reports.periods import shift_month

ZERO = Decimal("0")
MONEY_PLACES = Decimal("0.0001")
RATE_PLACES = Decimal("0.00000001")


def _money(value):
    return Decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def allocation_cost_snapshot(allocation, *, rates=None, final_months=None):
    """HPP per baglog baik dan status finalitas overhead lot saat ini."""
    if rates is None or final_months is None:
        rates, final_months = _overhead_rate_data(allocation.run.tenant)
    lot = HppLot.from_allocation(
        allocation, overhead_for_allocation(allocation, rates, final_months),
    )
    loggings = list(allocation_source_loggings(allocation))
    is_final = all(
        logging.process_date.replace(day=1) in final_months for logging in loggings
    )
    return lot.cost_per_baglog, is_final


def invoice_totals(invoice):
    """Total HPP, late cost, margin, dan status biaya satu tagihan."""
    lines = list(invoice.lines.all())
    late_cost = sum(
        (cost.amount for line in lines for cost in line.late_costs.all()), ZERO,
    )
    cogs = sum((line.cost_total for line in lines), ZERO) + late_cost
    statuses = {line.cost_status for line in lines}
    if BaglogInvoiceLine.CostStatus.UNSET in statuses:
        status = BaglogInvoiceLine.CostStatus.UNSET
    elif BaglogInvoiceLine.CostStatus.PROVISIONAL in statuses:
        status = BaglogInvoiceLine.CostStatus.PROVISIONAL
    else:
        status = BaglogInvoiceLine.CostStatus.FINAL
    return {
        "cogs": _money(cogs),
        "late_cost": _money(late_cost),
        "margin": _money(invoice.total - cogs),
        "cost_status": status,
        "cost_status_label": dict(BaglogInvoiceLine.CostStatus.choices)[status],
    }


def sales_month_metrics(tenant, month_start):
    """Pendapatan, HPP, margin, dan late cost yang dibukukan pada satu bulan."""
    next_month = shift_month(month_start, 1)
    invoices = list(
        BaglogInvoice.objects.filter(
            tenant=tenant, invoice_date__gte=month_start, invoice_date__lt=next_month,
        ).prefetch_related("lines__late_costs")
    )
    revenue = sum((invoice.total for invoice in invoices), ZERO)
    cogs = sum((invoice_totals(invoice)["cogs"] for invoice in invoices), ZERO)
    late_posted = sum(
        BaglogLateCost.objects.filter(
            tenant=tenant,
            overhead_period__period=month_start,
            overhead_period__scope=ProductionOverheadPeriod.Scope.BAGLOG,
        ).values_list("amount", flat=True),
        ZERO,
    )
    return {
        "revenue": _money(revenue),
        "cogs": _money(cogs),
        "margin": _money(revenue - cogs),
        "late_cost_posted": _money(late_posted),
        "invoice_count": len(invoices),
    }


@transaction.atomic
def post_late_costs_for_overhead(*, period, user):
    """Catat selisih HPP tagihan provisional setelah periode overhead final."""
    if period.status != ProductionOverheadPeriod.Status.FINAL:
        raise ValueError("Late cost hanya dicatat setelah periode overhead final.")
    rates, final_months = _overhead_rate_data(period.tenant)
    lines = (
        BaglogInvoiceLine.objects.filter(
            invoice__tenant=period.tenant,
            cost_status=BaglogInvoiceLine.CostStatus.PROVISIONAL,
        )
        .select_related("invoice", "allocation__variety", "allocation__run__source_run")
        .prefetch_related(
            "late_costs",
            "allocation__run__sources__sterilization_run__inputs__logging__overhead_allocation",
            "allocation__run__source_run__inputs__logging__overhead_allocation",
        )
        .order_by("id")
    )
    for line in lines:
        unit_cost, is_final = allocation_cost_snapshot(
            line.allocation, rates=rates, final_months=final_months,
        )
        late_total = sum((cost.amount for cost in line.late_costs.all()), ZERO)
        current_total = line.cost_total + late_total
        target_total = _money(unit_cost * line.quantity)
        delta = target_total - current_total
        if delta:
            unit_before = (
                current_total / Decimal(line.quantity)
            ).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)
            BaglogLateCost.objects.create(
                tenant=period.tenant,
                invoice_line=line,
                overhead_period=period,
                amount=_money(delta),
                unit_cost_before=unit_before,
                unit_cost_after=unit_cost,
                note=f"Penyesuaian HPP overhead {period.period:%m/%Y}",
                created_by=user,
            )
        if is_final:
            BaglogInvoiceLine.objects.filter(pk=line.pk).update(
                cost_status=BaglogInvoiceLine.CostStatus.FINAL,
                cost_finalized_at=timezone.now(),
            )
