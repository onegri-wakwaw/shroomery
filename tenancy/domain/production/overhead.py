"""Layanan input dan tutup bulan overhead produksi (pool baglog dan fruiting)."""

from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from ..reports.periods import shift_month
from ...models import (
    BaglogLogging,
    Harvest,
    HarvestCostAdjustment,
    ProductionOverheadAllocation,
    ProductionOverheadItem,
    ProductionOverheadPeriod,
    Tenant,
)

ZERO = Decimal("0")
MONEY_PLACES = Decimal("0.0001")
RATE_PLACES = Decimal("0.00000001")

Scope = ProductionOverheadPeriod.Scope


def overhead_items(tenant, month_start, scope=Scope.BAGLOG):
    """Ambil item overhead satu tenant, satu bulan, dan satu pool."""
    return ProductionOverheadItem.objects.filter(
        tenant=tenant,
        period__period=month_start.replace(day=1),
        period__scope=scope,
    ).select_related("period", "created_by")


def overhead_summary(tenant, month_start, scope=Scope.BAGLOG):
    """Ringkas total overhead draft/final untuk kartu metrik."""
    items = list(overhead_items(tenant, month_start, scope))
    total = sum((item.amount for item in items), ZERO)
    labor_items = (
        item.amount for item in items
        if item.category == ProductionOverheadItem.Category.LABOR
    )
    labor_total = sum(labor_items, ZERO)
    period = ProductionOverheadPeriod.objects.filter(
        tenant=tenant, period=month_start.replace(day=1), scope=scope,
    ).first()
    return {
        "total": total,
        "count": len(items),
        "labor_total": labor_total,
        "period": period,
        "status": period.get_status_display() if period else "Belum ada data",
    }


def save_overhead_item(*, tenant, user, month_start, category, description, amount, item=None, scope=Scope.BAGLOG):
    """Simpan item draft; periode dibuat otomatis dan item final ditolak."""
    month_start = month_start.replace(day=1)
    with transaction.atomic():
        if item is not None and item.period.scope != scope:
            raise ValueError("Pool item tidak sesuai dengan scope yang dipilih.")
        overhead_period, _ = ProductionOverheadPeriod.objects.get_or_create(
            tenant=tenant, period=month_start, scope=scope,
            defaults={"created_by": user},
        )
        overhead_period = ProductionOverheadPeriod.objects.select_for_update(of=("self",)).get(
            pk=overhead_period.pk,
        )
        if overhead_period.status == ProductionOverheadPeriod.Status.FINAL:
            raise ValueError("Periode ini sudah final dan tidak dapat diubah.")
        old_period = None
        if item is None:
            item = ProductionOverheadItem(tenant=tenant, created_by=user)
        else:
            item = ProductionOverheadItem.objects.select_for_update(of=("self",)).select_related(
                "period",
            ).get(pk=item.pk, tenant=tenant)
            old_period = item.period
            if old_period.status == ProductionOverheadPeriod.Status.FINAL:
                raise ValueError("Periode ini sudah final dan tidak dapat diubah.")
        item.tenant = tenant
        item.period = overhead_period
        item.category = category
        item.description = description
        item.amount = amount
        item.save()
        if old_period is not None and old_period.pk != overhead_period.pk:
            _delete_empty_period(old_period)
    return item


def _month_loggings(tenant, month_start):
    return list(
        BaglogLogging.objects.filter(
            tenant=tenant,
            process_date__gte=month_start,
            process_date__lt=shift_month(month_start, 1),
        ).order_by("process_date", "id")
    )


def previous_final_period(tenant, month_start, scope=Scope.BAGLOG):
    """Periode final terakhir sebelum bulan terkait, bila ada."""
    return ProductionOverheadPeriod.objects.filter(
        tenant=tenant, period__lt=month_start, scope=scope,
        status=ProductionOverheadPeriod.Status.FINAL,
    ).order_by("-period").first()


def fruiting_provisional(tenant, month_start):
    """Tarif fruiting final terakhir sebelum bulan terkait, bila ada.

    Panen bulan itu memakai tarif ini sebagai snapshot provisional; selisih
    terhadap tarif final bulan ditutup saat tutup bulan fruiting
    (``close_fruiting_month``) melalui ``HarvestCostAdjustment``.
    """
    period = previous_final_period(tenant, month_start, scope=Scope.FRUITING)
    if period is None or period.rate_per_kg is None:
        return ZERO, None
    return period.rate_per_kg, period


def _month_harvests(tenant, month_start):
    return list(
        Harvest.objects.filter(
            tenant=tenant,
            harvest_date__gte=month_start,
            harvest_date__lt=shift_month(month_start, 1),
        ).select_related("allocation", "rack").order_by("harvest_date", "id")
    )


def _rate_per_kg(total, kg):
    if not kg:
        return ZERO
    return (Decimal(total) / Decimal(kg)).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)


def fruiting_close_preview(tenant, month_start):
    """Pratinjau pool fruiting, tarif per kg, dan true-up panen sebelum tutup."""
    month_start = month_start.replace(day=1)
    period = ProductionOverheadPeriod.objects.filter(
        tenant=tenant, period=month_start, scope=Scope.FRUITING,
    ).first()
    previous_period = previous_final_period(tenant, month_start, scope=Scope.FRUITING)
    previous_rate = previous_period.rate_per_kg if previous_period and previous_period.rate_per_kg is not None else ZERO

    if period is not None and period.status == ProductionOverheadPeriod.Status.FINAL:
        adjustments = {
            adjustment.harvest_id: adjustment
            for adjustment in period.harvest_cost_adjustments.select_related("harvest").all()
        }
        harvests = _month_harvests(tenant, month_start)
        return {
            "period": period,
            "is_final": True,
            "total": period.total_cost,
            "harvest_kg_total": period.harvest_kg_total or ZERO,
            "rate": period.rate_per_kg or ZERO,
            "previous_period": previous_period,
            "previous_rate": previous_rate,
            "provisional_total": period.provisional_total,
            "true_up_total": period.true_up_total,
            "rows": [
                {
                    "harvest": harvest,
                    "provisional_amount": (Decimal(harvest.quantity_kg) * Decimal(harvest.oh_per_kg)).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP),
                    "amount": (Decimal(harvest.quantity_kg) * Decimal(period.rate_per_kg or ZERO)).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP),
                    "true_up_amount": adjustments[harvest.pk].amount if harvest.pk in adjustments else ZERO,
                }
                for harvest in harvests
            ],
            "can_close": False,
            "reason": "Periode sudah final.",
        }

    items = list(overhead_items(tenant, month_start, scope=Scope.FRUITING))
    total = sum((item.amount for item in items), ZERO)
    harvests = _month_harvests(tenant, month_start)
    kg_total = sum((Decimal(harvest.quantity_kg) for harvest in harvests), ZERO)
    rate = _rate_per_kg(total, kg_total)
    rows = []
    provisional_total = ZERO
    for harvest in harvests:
        provisional_amount = (Decimal(harvest.quantity_kg) * Decimal(harvest.oh_per_kg)).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        provisional_total += provisional_amount
        rows.append({
            "harvest": harvest,
            "provisional_amount": provisional_amount,
            "amount": (Decimal(harvest.quantity_kg) * rate).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP),
            "true_up_amount": (Decimal(harvest.quantity_kg) * (rate - Decimal(harvest.oh_per_kg))).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP),
        })
    reason = ""
    if not items:
        reason = "Belum ada item overhead fruiting pada bulan ini."
    elif not harvests:
        reason = "Belum ada panen jamur pada bulan ini."
    return {
        "period": period,
        "is_final": False,
        "total": total,
        "harvest_kg_total": kg_total,
        "rate": rate,
        "previous_period": previous_period,
        "previous_rate": previous_rate,
        "provisional_total": provisional_total,
        "true_up_total": total - provisional_total,
        "rows": rows,
        "can_close": bool(items and harvests and total > 0 and kg_total > 0),
        "reason": reason,
    }


def close_fruiting_month(*, tenant, user, month_start):
    """Kunci pool fruiting dan true-up tarif per kg seluruh panen bulan itu.

    Snapshot ``oh_per_kg`` panen tidak ditimpa; selisih final terhadap
    provisional dicatat sebagai ``HarvestCostAdjustment`` bertanda. Jurnal GL
    untuk true-up menunggu keputusan late cost terpisah (di luar cakupan).
    """
    month_start = month_start.replace(day=1)
    with transaction.atomic():
        Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
        period = ProductionOverheadPeriod.objects.select_for_update(of=("self",)).filter(
            tenant=tenant, period=month_start, scope=Scope.FRUITING,
        ).first()
        if period is None:
            raise ValueError("Belum ada data overhead fruiting pada bulan ini.")
        if period.status == ProductionOverheadPeriod.Status.FINAL:
            raise ValueError("Periode overhead fruiting ini sudah final.")

        items = list(period.items.all())
        total = sum((item.amount for item in items), ZERO)
        if total <= 0:
            raise ValueError("Belum ada biaya fruiting yang bisa ditutup.")
        harvests = list(
            Harvest.objects.select_for_update(of=("self",)).filter(
                tenant=tenant,
                harvest_date__gte=month_start,
                harvest_date__lt=shift_month(month_start, 1),
            ).order_by("harvest_date", "id")
        )
        if not harvests:
            raise ValueError("Belum ada panen jamur pada bulan ini.")
        kg_total = sum((Decimal(harvest.quantity_kg) for harvest in harvests), ZERO)
        if kg_total <= 0:
            raise ValueError("Total kg panen bulan ini tidak valid.")

        rate = _rate_per_kg(total, kg_total)
        provisional_total = ZERO
        true_up_total = ZERO
        pending_adjustments = []
        for harvest in harvests:
            provisional_amount = (Decimal(harvest.quantity_kg) * Decimal(harvest.oh_per_kg)).quantize(
                MONEY_PLACES, rounding=ROUND_HALF_UP,
            )
            final_amount = (Decimal(harvest.quantity_kg) * rate).quantize(
                MONEY_PLACES, rounding=ROUND_HALF_UP,
            )
            delta = final_amount - provisional_amount
            provisional_total += provisional_amount
            true_up_total += delta
            if delta:
                pending_adjustments.append((harvest, delta))
        period.status = ProductionOverheadPeriod.Status.FINAL
        period.total_cost = total
        period.rate_per_kg = rate
        period.harvest_kg_total = kg_total
        period.provisional_total = provisional_total
        period.true_up_total = true_up_total
        period.finalized_by = user
        period.finalized_at = timezone.now()
        period.save(update_fields=[
            "status", "total_cost", "rate_per_kg", "harvest_kg_total",
            "provisional_total", "true_up_total", "finalized_by",
            "finalized_at", "updated_at",
        ])
        # Penyesuaian dibuat setelah periode final agar snapshot panen tetap
        # abadi dan selisih tercatat sebagai koreksi bertanda.
        for harvest, delta in pending_adjustments:
            HarvestCostAdjustment.objects.create(
                tenant=tenant,
                period=period,
                harvest=harvest,
                amount=delta,
                rate_before=Decimal(harvest.oh_per_kg),
                rate_after=rate,
                note=f"True-up tarif fruiting {month_start:%m/%Y}.",
                created_by=user,
            )
        # Baris tagihan jamur yang masih provisional ikut dikoreksi agar
        # HPP dan margin penjualan mencerminkan tarif final.
        from ..sales.mushroom_sales import post_late_costs_for_fruiting

        post_late_costs_for_fruiting(period=period, user=user)
    return period


def provisional_overhead_amount(logging, rate):
    """Overhead provisional satu Logging dari tarif final terakhir."""
    if not rate:
        return ZERO
    return (Decimal(logging.baglog_count) * rate).quantize(
        MONEY_PLACES, rounding=ROUND_HALF_UP,
    )


def _rate(total, baglog_count):
    if not baglog_count:
        return ZERO
    return (total / Decimal(baglog_count)).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)


def _allocation_rows(loggings, total, provisional_rate=ZERO):
    """Bagi pool proporsional dengan residu pembulatan di Logging terakhir."""
    if not loggings:
        return []
    total_qty = sum(logging.baglog_count for logging in loggings)
    if not total_qty:
        return []
    rows = []
    cumulative_qty = 0
    allocated = ZERO
    for index, logging in enumerate(loggings):
        cumulative_qty += logging.baglog_count
        if index == len(loggings) - 1:
            amount = total - allocated
        else:
            cumulative = (
                total * Decimal(cumulative_qty) / Decimal(total_qty)
            ).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
            amount = cumulative - allocated
            allocated = cumulative
        provisional_amount = provisional_overhead_amount(logging, provisional_rate)
        rows.append({
            "logging": logging,
            "amount": amount,
            "provisional_amount": provisional_amount,
            "true_up_amount": amount - provisional_amount,
        })
    return rows


def overhead_close_preview(tenant, month_start):
    """Pratinjau pool dan pembagian ke Logging sebelum tutup bulan."""
    period = ProductionOverheadPeriod.objects.filter(
        tenant=tenant, period=month_start, scope=Scope.BAGLOG,
    ).first()
    previous_period = previous_final_period(tenant, month_start)
    previous_rate = previous_period.rate_per_baglog if previous_period else ZERO

    if period and period.status == ProductionOverheadPeriod.Status.FINAL:
        allocations = list(
            period.allocations.select_related("logging").order_by(
                "logging__process_date", "logging_id",
            )
        )
        return {
            "period": period,
            "is_final": True,
            "total": period.total_cost,
            "baglog_count": period.baglog_count,
            "rate": period.rate_per_baglog,
            "previous_period": previous_period,
            "previous_rate": period.provisional_rate_per_baglog,
            "provisional_total": period.provisional_total,
            "true_up_total": period.true_up_total,
            "rows": [
                {
                    "logging": allocation.logging,
                    "amount": allocation.amount,
                    "provisional_amount": allocation.provisional_amount,
                    "true_up_amount": allocation.true_up_amount,
                }
                for allocation in allocations
            ],
            "can_close": False,
            "reason": "Periode sudah final.",
        }

    items = list(overhead_items(tenant, month_start))
    total = sum((item.amount for item in items), ZERO)
    loggings = _month_loggings(tenant, month_start)
    baglog_count = sum(logging.baglog_count for logging in loggings)
    rows = _allocation_rows(loggings, total, previous_rate)
    provisional_total = sum((row["provisional_amount"] for row in rows), ZERO)
    reason = ""
    if not items:
        reason = "Belum ada item overhead pada bulan ini."
    elif not loggings:
        reason = "Belum ada Logging baglog pada bulan ini."
    return {
        "period": period,
        "is_final": False,
        "total": total,
        "baglog_count": baglog_count,
        "rate": _rate(total, baglog_count),
        "previous_period": previous_period,
        "previous_rate": previous_rate,
        "provisional_total": provisional_total,
        "true_up_total": total - provisional_total,
        "rows": rows,
        "can_close": bool(items and loggings and total > 0),
        "reason": reason,
    }


def close_overhead_month(*, tenant, user, month_start):
    """Kunci pool dan snapshot alokasi ke seluruh Logging bulan itu."""
    month_start = month_start.replace(day=1)
    with transaction.atomic():
        Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
        period = ProductionOverheadPeriod.objects.select_for_update(of=("self",)).filter(
            tenant=tenant, period=month_start, scope=Scope.BAGLOG,
        ).first()
        if period is None:
            raise ValueError("Belum ada data overhead pada bulan ini.")
        if period.status == ProductionOverheadPeriod.Status.FINAL:
            raise ValueError("Periode overhead ini sudah final.")

        items = list(period.items.all())
        total = sum((item.amount for item in items), ZERO)
        if total <= 0:
            raise ValueError("Belum ada biaya overhead yang bisa ditutup.")
        loggings = list(
            BaglogLogging.objects.select_for_update(of=("self",)).filter(
                tenant=tenant,
                process_date__gte=month_start,
                process_date__lt=shift_month(month_start, 1),
            ).order_by("process_date", "id")
        )
        if not loggings:
            raise ValueError("Belum ada Logging baglog pada bulan ini.")

        baglog_count = sum(logging.baglog_count for logging in loggings)
        rate = _rate(total, baglog_count)
        previous_period = previous_final_period(tenant, month_start)
        provisional_rate = previous_period.rate_per_baglog if previous_period else ZERO
        rows = _allocation_rows(loggings, total, provisional_rate)
        provisional_total = sum((row["provisional_amount"] for row in rows), ZERO)
        true_up_total = total - provisional_total
        period.status = ProductionOverheadPeriod.Status.FINAL
        period.baglog_count = baglog_count
        period.total_cost = total
        period.rate_per_baglog = rate
        period.provisional_rate_per_baglog = provisional_rate
        period.provisional_total = provisional_total
        period.true_up_total = true_up_total
        period.finalized_by = user
        period.finalized_at = timezone.now()
        period.save(update_fields=[
            "status", "baglog_count", "total_cost", "rate_per_baglog",
            "provisional_rate_per_baglog", "provisional_total", "true_up_total",
            "finalized_by", "finalized_at", "updated_at",
        ])
        for row in rows:
            ProductionOverheadAllocation.objects.create(
                tenant=tenant,
                period=period,
                logging=row["logging"],
                baglog_count=row["logging"].baglog_count,
                rate_per_baglog=rate,
                amount=row["amount"],
                provisional_rate_per_baglog=provisional_rate,
                provisional_amount=row["provisional_amount"],
                true_up_amount=row["true_up_amount"],
                created_by=user,
            )
        from ..sales.baglog_costs import post_late_costs_for_overhead
        post_late_costs_for_overhead(period=period, user=user)
    return period


def delete_overhead_item(*, tenant, item_id):
    """Hapus item draft dan bersihkan periode yang menjadi kosong."""
    with transaction.atomic():
        item = ProductionOverheadItem.objects.select_for_update(of=("self",)).select_related(
            "period",
        ).get(pk=item_id, tenant=tenant)
        if item.period.status == ProductionOverheadPeriod.Status.FINAL:
            raise ValueError("Periode ini sudah final dan tidak dapat diubah.")
        period = item.period
        item.delete()
        _delete_empty_period(period)


def _delete_empty_period(period):
    if period.status == ProductionOverheadPeriod.Status.DRAFT and not period.items.exists():
        period.delete()


def category_totals(tenant, month_start, scope=Scope.BAGLOG):
    """Total per kategori; uang dijumlahkan di Python dengan Decimal."""
    totals = {}
    for item in overhead_items(tenant, month_start, scope):
        totals[item.category] = totals.get(item.category, ZERO) + item.amount
    labels = dict(ProductionOverheadItem.Category.choices)
    order = {
        value: index
        for index, (value, _label) in enumerate(ProductionOverheadItem.Category.choices)
    }
    return [
        {"category": category, "label": labels.get(category, category), "total": totals[category]}
        for category in sorted(totals, key=lambda value: order.get(value, 999))
    ]
