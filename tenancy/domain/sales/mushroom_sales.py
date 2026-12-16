"""Penjualan jamur segar: daftar harga, tagihan, pembayaran, dan write-off.

Tagihan terbit langsung tanpa pesanan/reservasi (Q9 desain jamur segar).
Baris tagihan memakai snapshot HPP **rata-rata berjalan per lot**:

    avg_cost_per_kg lot = Σ (biaya panen + true-up) / Σ kg panen lot

Snapshot dibekukan saat tagihan terbit dan disimpan lengkap dengan basis
biayanya (``cost_basis_kg`` + ``cost_basis_total``) sehingga true-up tarif
fruiting berikutnya dapat dihitung sebagai late cost tanpa mengubah
baris tagihan.

Stok jamur per lot diturunkan dari data panen dikurangi terjual dan
write-off; tidak ada tabel stok terpisah yang bisa menyimpang.
"""

from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from ...models import (
    BaglogRack,
    BaglogRackStockMovement,
    Harvest,
    InoculationAllocation,
    MushroomInvoice,
    MushroomInvoiceLine,
    MushroomLateCost,
    MushroomPayment,
    MushroomSalePrice,
    MushroomWriteOff,
    ProductionOverheadPeriod,
    Tenant,
    TenantCustomer,
)
from ..reports.periods import shift_month

ZERO = Decimal("0")
MONEY_PLACES = Decimal("0.0001")
RATE_PLACES = Decimal("0.00000001")
QTY_PLACES = Decimal("0.0001")
PRICE_PLACES = Decimal("0.01")

Scope = ProductionOverheadPeriod.Scope


def _money(value):
    return Decimal(value or 0).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def _rate(value):
    return Decimal(value or 0).quantize(RATE_PLACES, rounding=ROUND_HALF_UP)


def _quantity(value):
    """Bulatkan kg ke 4 desimal agar sama dengan kolom basis data."""
    return Decimal(value or 0).quantize(QTY_PLACES, rounding=ROUND_HALF_UP)


def _price(value):
    """Bulatkan nilai rupiah (harga/kg atau pembayaran) ke 2 desimal."""
    return Decimal(value or 0).quantize(PRICE_PLACES, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# Harga jual
# ---------------------------------------------------------------------------


def current_mushroom_price(*, tenant, customer, variety, on_date=None):
    """Harga pelanggan yang berlaku; jika tidak ada, gunakan harga dasar tenant."""
    on_date = on_date or timezone.localdate()
    customer_price = MushroomSalePrice.objects.filter(
        tenant=tenant, customer=customer, variety=variety, effective_from__lte=on_date,
    ).order_by("-effective_from", "-id").first()
    price = customer_price or MushroomSalePrice.objects.filter(
        tenant=tenant, customer__isnull=True, variety=variety, effective_from__lte=on_date,
    ).order_by("-effective_from", "-id").first()
    if price is None:
        raise ValueError(f"Harga jamur untuk jenis {variety.name} belum diatur.")
    return price.price_per_kg


# ---------------------------------------------------------------------------
# Basis biaya lot dan snapshot HPP
# ---------------------------------------------------------------------------


def lot_harvests(allocation, *, as_of=None):
    """Panen satu lot beserta true-up biaya fruiting-nya.

    ``as_of`` membatasi hasil pada panen yang sudah tercatat sebelum waktu
    tersebut; dipakai untuk menyusun basis snapshot baris tagihan.
    """
    queryset = Harvest.objects.filter(allocation=allocation)
    if as_of is not None:
        queryset = queryset.filter(created_at__lte=as_of)
    return list(
        queryset.prefetch_related("cost_adjustments").order_by("harvest_date", "id")
    )


def harvest_effective_cost(harvest):
    """Biaya efektif satu panen: total panen ditambah true-up bertanda."""
    adjustment = sum(
        (item.amount for item in harvest.cost_adjustments.all()), ZERO,
    )
    return Decimal(harvest.harvest_cost_total) + adjustment


def harvest_basis_totals(harvests):
    """Total kg dan total biaya efektif dari sekumpulan panen."""
    total_kg = sum((Decimal(item.quantity_kg) for item in harvests), ZERO)
    total_cost = sum((harvest_effective_cost(item) for item in harvests), ZERO)
    return total_kg, total_cost


def lot_average_cost(allocation, *, as_of=None):
    """Rata-rata berjalan HPP per kg untuk satu lot; 0 bila belum ada panen."""
    total_kg, total_cost = harvest_basis_totals(lot_harvests(allocation, as_of=as_of))
    if not total_kg:
        return ZERO
    return _rate(total_cost / total_kg)


def final_fruiting_months(tenant):
    """Bulan yang pool fruiting-nya sudah final (satu kali per pemanggilan)."""
    return set(
        ProductionOverheadPeriod.objects.filter(
            tenant=tenant, scope=Scope.FRUITING,
            status=ProductionOverheadPeriod.Status.FINAL,
        ).values_list("period", flat=True)
    )


def basis_is_final(harvests, final_months):
    """True bila semua bulan panen basis sudah punya tarif fruiting final."""
    if not harvests:
        return False
    return all(
        item.harvest_date.replace(day=1) in final_months for item in harvests
    )


# ---------------------------------------------------------------------------
# Stok jamur per lot
# ---------------------------------------------------------------------------


def lot_mushroom_stock(allocation):
    """Saldo jamur lot: dipanen dikurangi terjual dan write-off busuk."""
    tenant_id = allocation.run.tenant_id
    harvested_kg = sum(
        (Decimal(item.quantity_kg) for item in lot_harvests(allocation)), ZERO,
    )
    sold_kg = sum(
        (
            Decimal(value)
            for value in MushroomInvoiceLine.objects.filter(
                allocation=allocation, invoice__tenant_id=tenant_id,
            ).values_list("quantity_kg", flat=True)
        ),
        ZERO,
    )
    spoiled_kg = sum(
        (
            Decimal(value)
            for value in MushroomWriteOff.objects.filter(
                allocation=allocation, tenant_id=tenant_id,
                category=MushroomWriteOff.Category.SPOILED,
            ).values_list("quantity_kg", flat=True)
        ),
        ZERO,
    )
    return {
        "harvested_kg": harvested_kg,
        "sold_kg": sold_kg,
        "spoiled_kg": spoiled_kg,
        "available_kg": harvested_kg - sold_kg - spoiled_kg,
    }


def mushroom_stock_rows(tenant):
    """Lot dengan saldo jamur tersedia, untuk pilihan baris tagihan."""
    allocations = list(
        InoculationAllocation.objects.filter(run__tenant=tenant)
        .select_related("variety", "run")
        .order_by("run__process_date", "id")
    )
    rows = []
    for allocation in allocations:
        stock = lot_mushroom_stock(allocation)
        if stock["available_kg"] <= 0:
            continue
        rows.append({
            "allocation": allocation,
            "variety": allocation.variety,
            "available_kg": stock["available_kg"],
            "harvested_kg": stock["harvested_kg"],
            "sold_kg": stock["sold_kg"],
            "spoiled_kg": stock["spoiled_kg"],
            "average_cost_per_kg": lot_average_cost(allocation),
        })
    return rows


def mushroom_sales_metrics(tenant):
    """Ringkasan stok jamur, kilogram terjual, dan tagihan aktif tenant."""
    rows = mushroom_stock_rows(tenant)
    available_kg = sum((row["available_kg"] for row in rows), ZERO)
    inventory_value = sum(
        (row["available_kg"] * row["average_cost_per_kg"] for row in rows), ZERO,
    )
    invoices = list(
        MushroomInvoice.objects.filter(tenant=tenant).prefetch_related("payments"),
    )
    receivable = ZERO
    for invoice in invoices:
        receivable += invoice_balance(invoice)
    return {
        "available_kg": available_kg,
        "inventory_value": _money(inventory_value),
        "invoice_count": len(invoices),
        "receivable": _money(receivable),
    }


def mushroom_month_summaries(tenant, month_starts):
    """Ringkasan satu bulan untuk beberapa bulan dalam satu pemindaian data.

    Mengembalikan dict ``{bulan_pertama: ringkasan}``. Ringkasan memuat
    panen (kg, biaya efektif, HPP/kg), tarif pool fruiting, penjualan
    (pendapatan, HPP, late cost, margin, kg terjual), dan write-off.

    Semua query dibatasi tenant secara eksplisit dan hanya menyentuh rentang
    bulan yang diminta.
    """
    starts = sorted({month.replace(day=1) for month in month_starts})
    if not starts:
        return {}
    window_start = starts[0]
    window_end = shift_month(starts[-1], 1)

    harvests = list(
        Harvest.objects.filter(
            tenant=tenant, harvest_date__gte=window_start, harvest_date__lt=window_end,
        ).prefetch_related("cost_adjustments").order_by("harvest_date", "id")
    )
    invoices = list(
        MushroomInvoice.objects.filter(
            tenant=tenant, invoice_date__gte=window_start, invoice_date__lt=window_end,
        ).prefetch_related("lines__late_costs")
    )
    write_offs = list(
        MushroomWriteOff.objects.filter(
            tenant=tenant, write_off_date__gte=window_start, write_off_date__lt=window_end,
        )
    )
    periods = {
        period.period: period
        for period in ProductionOverheadPeriod.objects.filter(
            tenant=tenant, scope=Scope.FRUITING,
            period__gte=window_start, period__lt=window_end,
        )
    }

    harvest_rows = {start: [] for start in starts}
    for harvest in harvests:
        key = harvest.harvest_date.replace(day=1)
        harvest_rows.setdefault(key, []).append(harvest)
    invoice_rows = {start: [] for start in starts}
    for invoice in invoices:
        key = invoice.invoice_date.replace(day=1)
        invoice_rows.setdefault(key, []).append(invoice)
    write_off_rows = {start: [] for start in starts}
    for write_off in write_offs:
        key = write_off.write_off_date.replace(day=1)
        write_off_rows.setdefault(key, []).append(write_off)

    summaries = {}
    for start in starts:
        month_harvests = harvest_rows.get(start, [])
        harvest_kg, harvest_cost = harvest_basis_totals(month_harvests)
        avg_cost = _rate(harvest_cost / harvest_kg) if harvest_kg else ZERO
        month_invoices = invoice_rows.get(start, [])
        revenue = sum((invoice.total for invoice in month_invoices), ZERO)
        cogs = ZERO
        late_cost = ZERO
        sold_kg = ZERO
        for invoice in month_invoices:
            totals = invoice_totals(invoice)
            cogs += totals["cogs"]
            late_cost += totals["late_cost"]
            sold_kg += sum((line.quantity_kg for line in invoice.lines.all()), ZERO)
        write_off_value = sum(
            (item.book_value for item in write_off_rows.get(start, [])), ZERO,
        )
        period = periods.get(start)
        summaries[start] = {
            "month": start,
            "harvest_kg": _quantity(harvest_kg),
            "harvest_cost": _money(harvest_cost),
            "avg_cost_per_kg": avg_cost,
            "fruiting_rate": period.rate_per_kg if period else None,
            "fruiting_status": period.get_status_display() if period else "",
            "fruiting_is_final": bool(period and period.status == ProductionOverheadPeriod.Status.FINAL),
            "sold_kg": _quantity(sold_kg),
            "revenue": _money(revenue),
            "cogs": _money(cogs),
            "late_cost": _money(late_cost),
            "margin": _money(revenue - cogs),
            "write_off": _money(write_off_value),
            "invoice_count": len(month_invoices),
            "has_activity": bool(
                harvest_kg or month_invoices or write_off_value or period is not None,
            ),
        }
    return summaries


def mushroom_month_summary(tenant, month_start):
    """Ringkasan satu bulan: panen, tarif fruiting, penjualan, dan write-off."""
    month_start = month_start.replace(day=1)
    return mushroom_month_summaries(tenant, [month_start])[month_start]


def mushroom_monthly_recap(tenant, *, months=12, today=None):
    """Rekap beberapa bulan terakhir untuk halaman penjualan jamur.

    Bulan tanpa aktivitas dilewati di bagian atas supaya tabel tidak
    menampilkan baris kosong yang tidak informatif.
    """
    today = today or timezone.localdate()
    current = today.replace(day=1)
    starts = [shift_month(current, -offset) for offset in range(months - 1, -1, -1)]
    summaries = mushroom_month_summaries(tenant, starts)
    rows = [summaries[start] for start in starts]
    while rows and not rows[0]["has_activity"]:
        rows.pop(0)
    # Tampilkan bulan terbaru lebih dulu seperti tabel lain di halaman ini.
    rows.reverse()
    return rows


# ---------------------------------------------------------------------------
# Tagihan
# ---------------------------------------------------------------------------


def invoice_totals(invoice):
    """Total HPP, late cost, margin, dan status biaya satu tagihan jamur."""
    lines = list(invoice.lines.all())
    late_cost = sum(
        (cost.amount for line in lines for cost in line.late_costs.all()), ZERO,
    )
    cogs = sum((line.cost_total for line in lines), ZERO) + late_cost
    statuses = {line.cost_status for line in lines}
    status = (
        MushroomInvoiceLine.CostStatus.FINAL
        if statuses and MushroomInvoiceLine.CostStatus.PROVISIONAL not in statuses
        else MushroomInvoiceLine.CostStatus.PROVISIONAL
    )
    return {
        "cogs": _money(cogs),
        "late_cost": _money(late_cost),
        "margin": _money(invoice.total - cogs),
        "cost_status": status,
        "cost_status_label": dict(MushroomInvoiceLine.CostStatus.choices)[status],
    }


def invoice_balance(invoice):
    """Sisa tagihan dengan Decimal di Python, bukan agregasi database."""
    paid = sum(
        MushroomPayment.objects.filter(
            invoice=invoice, invoice__tenant_id=invoice.tenant_id,
        ).values_list("amount", flat=True),
        ZERO,
    )
    return Decimal(invoice.total) - paid


@transaction.atomic
def create_mushroom_invoice(
    *,
    tenant,
    user,
    customer_id,
    invoice_date,
    lines,
    note="",
    source=MushroomInvoice.Source.TENANT,
    payment_method=MushroomInvoice.PaymentMethod.TRANSFER,
):
    """Terbitkan tagihan jamur langsung; baris memakai snapshot HPP lot.

    ``lines`` berisi dict: ``allocation_id``, ``quantity_kg``, dan opsional
    ``unit_price`` (override harga daftar). ``source`` menandai asal tagihan
    (``tenant`` atau ``portal``) dan ``payment_method`` cara bayarnya; keduanya
    tidak mengubah snapshot biaya.
    """
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    customer = TenantCustomer.objects.select_for_update(of=("self",)).filter(
        pk=customer_id, tenant=tenant, is_active=True, is_buyer=True,
    ).first()
    if customer is None:
        raise ValueError("Pelanggan pembeli aktif tidak ditemukan pada tenant ini.")
    if not lines:
        raise ValueError("Tagihan harus memiliki setidaknya satu baris jamur.")

    prepared = []
    seen = set()
    for entry in lines:
        allocation_id = int(entry.get("allocation_id") or 0)
        allocation = InoculationAllocation.objects.select_for_update(of=("self",)).select_related(
            "run", "variety",
        ).filter(pk=allocation_id, run__tenant=tenant).first()
        if allocation is None:
            raise ValueError("Lot jamur tidak ditemukan pada tenant ini.")
        if allocation.pk in seen:
            raise ValueError("Lot yang sama hanya boleh masuk satu kali dalam satu tagihan.")
        seen.add(allocation.pk)
        quantity_kg = _quantity(entry.get("quantity_kg") or 0)
        if quantity_kg <= 0:
            raise ValueError("Jumlah kg tagihan harus lebih besar dari nol.")
        stock = lot_mushroom_stock(allocation)
        if quantity_kg > stock["available_kg"]:
            raise ValueError(
                f"Stok jamur lot {allocation.lot_number or allocation.pk} tidak mencukupi "
                f"(tersedia {stock['available_kg']} kg)."
            )
        unit_price = entry.get("unit_price")
        if unit_price is None or unit_price == "":
            unit_price = current_mushroom_price(
                tenant=tenant, customer=customer, variety=allocation.variety,
                on_date=invoice_date,
            )
        unit_price = Decimal(unit_price)
        if unit_price < 0:
            raise ValueError("Harga jual tidak boleh negatif.")
        unit_price = _price(unit_price)
        basis = lot_harvests(allocation)
        basis_kg, basis_cost = harvest_basis_totals(basis)
        if not basis_kg:
            raise ValueError(
                f"Lot {allocation.lot_number or allocation.pk} belum punya catatan panen."
            )
        unit_cost = _rate(basis_cost / basis_kg)
        prepared.append({
            "allocation": allocation,
            "basis": basis,
            "basis_kg": basis_kg,
            "basis_cost": basis_cost,
            "quantity_kg": quantity_kg,
            "unit_price": unit_price,
            "line_total": (unit_price * quantity_kg).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            "unit_cost": unit_cost,
            "cost_total": (unit_cost * quantity_kg).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP),
        })

    total = sum((item["line_total"] for item in prepared), ZERO)
    if total <= 0:
        raise ValueError("Total tagihan harus lebih besar dari nol.")

    invoice = MushroomInvoice(
        tenant=tenant, customer=customer, invoice_date=invoice_date,
        total=total, note=note, created_by=user,
        source=source, payment_method=payment_method,
    )
    invoice.save()
    final_months = final_fruiting_months(tenant)
    for item in prepared:
        is_final = basis_is_final(item["basis"], final_months)
        MushroomInvoiceLine.objects.create(
            invoice=invoice,
            allocation=item["allocation"],
            variety=item["allocation"].variety,
            quantity_kg=item["quantity_kg"],
            unit_price=item["unit_price"],
            line_total=item["line_total"],
            unit_cost=item["unit_cost"],
            cost_basis_kg=item["basis_kg"],
            cost_basis_total=item["basis_cost"],
            cost_total=item["cost_total"],
            cost_status=(
                MushroomInvoiceLine.CostStatus.FINAL if is_final
                else MushroomInvoiceLine.CostStatus.PROVISIONAL
            ),
            cost_finalized_at=timezone.now() if is_final else None,
        )

    from finance.mushroom_sales import post_mushroom_invoice

    cost_total = sum((item["cost_total"] for item in prepared), ZERO)
    post_mushroom_invoice(
        tenant=tenant,
        invoice_id=invoice.pk,
        invoice_number=invoice.invoice_number,
        invoice_date=invoice.invoice_date,
        total=invoice.total,
        cost_total=cost_total,
        memo=f"Penjualan jamur segar {invoice.invoice_number} · {customer.customer.name}",
        customer_id=customer.customer_id,
        customer_name=customer.customer.name,
        user=user,
    )
    return invoice


@transaction.atomic
def record_mushroom_payment(*, tenant, invoice_id, user, payment_date, amount, reference="", note=""):
    """Catat pembayaran sebagian/lunas dengan saldo dihitung dari ledger pembayaran."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    invoice = MushroomInvoice.objects.select_for_update(of=("self",)).filter(
        tenant=tenant, pk=invoice_id,
    ).first()
    if invoice is None:
        raise ValueError("Tagihan tidak ditemukan pada tenant ini.")
    amount = _price(Decimal(amount))
    if amount <= 0:
        raise ValueError("Jumlah pembayaran harus lebih besar dari nol.")
    paid = sum(
        MushroomPayment.objects.filter(
            invoice=invoice, invoice__tenant_id=tenant.pk,
        ).values_list("amount", flat=True),
        ZERO,
    )
    if amount + paid > invoice.total:
        raise ValueError("Pembayaran melebihi sisa tagihan.")
    payment = MushroomPayment.objects.create(
        invoice=invoice, payment_date=payment_date, amount=amount,
        reference=reference, note=note, created_by=user,
    )
    from finance.mushroom_sales import post_mushroom_payment

    post_mushroom_payment(
        tenant=tenant,
        payment_id=payment.pk,
        invoice_number=invoice.invoice_number,
        payment_date=payment.payment_date,
        amount=payment.amount,
        user=user,
    )
    return payment


# ---------------------------------------------------------------------------
# Write-off
# ---------------------------------------------------------------------------


@transaction.atomic
def record_mushroom_write_off(
    *,
    tenant,
    user,
    allocation_id,
    write_off_date,
    category,
    quantity_kg=Decimal("0"),
    quantity_baglog=0,
    rack_id=None,
    note="",
):
    """Keluarkan nilai buku jamur: jamur busuk atau afkir baglog akhir siklus."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    allocation = InoculationAllocation.objects.select_for_update(of=("self",)).select_related(
        "run", "variety",
    ).filter(pk=allocation_id, run__tenant=tenant).first()
    if allocation is None:
        raise ValueError("Lot jamur tidak ditemukan pada tenant ini.")

    if category == MushroomWriteOff.Category.SPOILED:
        quantity_kg = _quantity(quantity_kg or 0)
        if quantity_kg <= 0:
            raise ValueError("Jumlah kg write-off jamur busuk harus lebih besar dari nol.")
        stock = lot_mushroom_stock(allocation)
        if quantity_kg > stock["available_kg"]:
            raise ValueError(
                f"Stok jamur lot {allocation.lot_number or allocation.pk} tidak mencukupi "
                f"untuk write-off (tersedia {stock['available_kg']} kg)."
            )
        unit_cost = lot_average_cost(allocation)
        book_value = (quantity_kg * unit_cost).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        rack = None
        baglog_count = 0
    else:
        quantity_kg = Decimal("0")
        baglog_count = int(quantity_baglog or 0)
        if baglog_count <= 0:
            raise ValueError("Jumlah baglog write-off harus lebih besar dari nol.")
        if not rack_id:
            raise ValueError("Rak wajib diisi untuk afkir baglog akhir siklus.")
        rack = BaglogRack.objects.select_for_update(of=("self",)).select_related(
            "location",
        ).filter(pk=rack_id, tenant=tenant).first()
        if rack is None:
            raise ValueError("Rak tidak ditemukan pada tenant ini.")
        balance = sum(
            BaglogRackStockMovement.objects.filter(
                allocation=allocation, rack=rack, rack__tenant=tenant,
            ).values_list("quantity_delta", flat=True)
        )
        if baglog_count > balance:
            raise ValueError(
                f"Jumlah baglog afkir melebihi saldo lot pada rak "
                f"{rack.code or rack.name} (saldo {balance})."
            )
        unit_cost = Decimal(allocation.cost_per_baglog)
        book_value = (Decimal(baglog_count) * unit_cost).quantize(
            MONEY_PLACES, rounding=ROUND_HALF_UP,
        )

    write_off = MushroomWriteOff.objects.create(
        tenant=tenant,
        allocation=allocation,
        rack=rack,
        write_off_date=write_off_date,
        category=category,
        quantity_kg=quantity_kg,
        quantity_baglog=baglog_count,
        unit_cost=unit_cost,
        book_value=book_value,
        note=note,
        created_by=user,
    )
    if category == MushroomWriteOff.Category.BAGLOG_RETIRED:
        BaglogRackStockMovement.objects.create(
            allocation=allocation,
            location=rack.location,
            rack=rack,
            quantity_delta=-baglog_count,
            note=f"Afkir baglog akhir siklus {write_off_date:%d/%m/%Y}",
            created_by=user,
        )

    from finance.mushroom_sales import post_mushroom_write_off

    post_mushroom_write_off(
        tenant=tenant,
        write_off_id=write_off.pk,
        write_off_date=write_off.write_off_date,
        category=write_off.category,
        book_value=write_off.book_value,
        lot_label=allocation.lot_number or f"#{allocation.pk}",
        note=write_off.note,
        user=user,
    )
    return write_off


# ---------------------------------------------------------------------------
# Late cost (true-up tarif fruiting)
# ---------------------------------------------------------------------------


@transaction.atomic
def post_late_costs_for_fruiting(*, period, user):
    """Catat selisih HPP tagihan provisional setelah periode fruiting final.

    Basis biaya baris tagihan adalah panen lot yang sudah tercatat saat
    tagihan terbit; true-up tarif fruiting pada panen tersebut dihitung
    sebagai selisih rata-rata biaya final terhadap snapshot baris.
    """
    if period.status != ProductionOverheadPeriod.Status.FINAL:
        raise ValueError("Late cost hanya dicatat setelah periode fruiting final.")
    lines = (
        MushroomInvoiceLine.objects.filter(
            invoice__tenant_id=period.tenant_id,
            cost_status=MushroomInvoiceLine.CostStatus.PROVISIONAL,
        )
        .select_related("invoice", "allocation")
        .prefetch_related("late_costs")
        .order_by("id")
    )
    final_months = final_fruiting_months(period.tenant_id)
    for line in lines:
        basis = lot_harvests(line.allocation, as_of=line.invoice.created_at)
        basis_kg, basis_cost = harvest_basis_totals(basis)
        if not basis_kg:
            continue
        target_unit_cost = _rate(basis_cost / basis_kg)
        late_total = sum((cost.amount for cost in line.late_costs.all()), ZERO)
        current_total = Decimal(line.cost_total) + late_total
        target_total = _money(target_unit_cost * Decimal(line.quantity_kg))
        delta = target_total - current_total
        if delta:
            unit_before = _rate(current_total / Decimal(line.quantity_kg))
            MushroomLateCost.objects.create(
                tenant_id=period.tenant_id,
                invoice_line=line,
                overhead_period=period,
                amount=_money(delta),
                unit_cost_before=unit_before,
                unit_cost_after=target_unit_cost,
                note=f"Penyesuaian HPP tarif fruiting {period.period:%m/%Y}",
                created_by=user,
            )
        if basis_is_final(basis, final_months):
            MushroomInvoiceLine.objects.filter(pk=line.pk).update(
                cost_status=MushroomInvoiceLine.CostStatus.FINAL,
                cost_finalized_at=timezone.now(),
            )
