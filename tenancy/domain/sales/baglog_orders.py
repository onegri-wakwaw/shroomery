"""Layanan transaksi pesanan, reservasi, pemenuhan, harga, dan tagihan baglog."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import connection, transaction
from django.utils import timezone

from .baglog_costs import allocation_cost_snapshot
from ..inventory.baglog import baglog_readiness
from ...models import (
    BaglogInvoice, BaglogInvoiceLine, BaglogOrder, BaglogOrderLine,
    BaglogPayment, BaglogRack, BaglogRackStockMovement, BaglogReservation,
    BaglogReservationMovement, BaglogSalePrice, InoculationAllocation,
    Membership, Tenant, TenantCustomer, Variety,
)


def current_baglog_price(*, tenant, customer, variety, on_date=None):
    """Harga pelanggan yang berlaku; jika tidak ada, gunakan harga dasar tenant."""
    on_date = on_date or timezone.localdate()
    customer_price = BaglogSalePrice.objects.filter(
        tenant=tenant, customer=customer, variety=variety, effective_from__lte=on_date,
    ).order_by("-effective_from", "-id").first()
    price = customer_price or BaglogSalePrice.objects.filter(
        tenant=tenant, customer__isnull=True, variety=variety, effective_from__lte=on_date,
    ).order_by("-effective_from", "-id").first()
    if price is None:
        raise ValueError(f"Harga baglog untuk jenis {variety.name} belum diatur.")
    return price.price_per_baglog


def _stock_rows(*, tenant, variety, on_date):
    """Lot siap jual di rak Kumbung; kesiapan tanggal adalah perkiraan operasional."""
    allocations = InoculationAllocation.objects.filter(
        run__tenant=tenant, variety=variety,
    ).select_related("run", "variety").order_by("run__process_date", "id")
    eligible = {
        allocation.pk: allocation
        for allocation in allocations
        if baglog_readiness(allocation, today=on_date)["readiness_status"] == "ready"
    }
    if not eligible:
        return []
    movements_query = BaglogRackStockMovement.objects.filter(
        allocation_id__in=eligible, rack__tenant=tenant,
        rack__is_active=True, rack__location__kind="kumbung", rack__location__is_active=True,
    ).select_related("rack", "allocation").order_by("allocation__run__process_date", "id")
    if connection.in_atomic_block:
        # rack boleh NULL; kunci hanya baris pergerakan agar FOR UPDATE tidak
        # mengenai sisi luar join di PostgreSQL.
        movements_query = movements_query.select_for_update(of=("self",))
    movements = list(movements_query)
    physical = {}
    for movement in movements:
        key = (movement.allocation_id, movement.rack_id)
        physical[key] = physical.get(key, 0) + movement.quantity_delta
    reserved = {}
    reservation_movements = BaglogReservationMovement.objects.filter(
        reservation__order_line__order__tenant=tenant,
        reservation__allocation_id__in=eligible,
        reservation__rack__location__kind="kumbung",
    ).select_related("reservation")
    if connection.in_atomic_block:
        reservation_movements = reservation_movements.select_for_update(of=("self",))
    for movement in reservation_movements:
        key = movement.reservation_id
        reserved[key] = reserved.get(key, 0) + movement.quantity_delta
    rows = []
    rack_by_id = {movement.rack_id: movement.rack for movement in movements}
    for (allocation_id, rack_id), quantity in physical.items():
        if quantity <= 0:
            continue
        rack = rack_by_id[rack_id]
        allocation = eligible[allocation_id]
        already_reserved = 0
        for reservation in BaglogReservation.objects.filter(allocation_id=allocation_id, rack_id=rack_id):
            already_reserved += reserved.get(reservation.pk, 0)
        rows.append({"allocation": allocation, "rack": rack, "physical": quantity, "reserved": already_reserved, "available": max(quantity - already_reserved, 0)})
    return rows


def _reservation_balance(reservation):
    return sum(BaglogReservationMovement.objects.filter(reservation=reservation).values_list("quantity_delta", flat=True))


def _line_fulfilled(line):
    return sum(BaglogInvoiceLine.objects.filter(order_line=line).values_list("quantity", flat=True))


@transaction.atomic
def create_baglog_order(*, tenant, customer_id, user, order_date, note, lines):
    """Buat pesanan tenant-scoped dan snapshot harga yang sedang berlaku."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    customer = TenantCustomer.objects.select_for_update(of=("self",)).filter(
        pk=customer_id, tenant=tenant, is_active=True, is_buyer=True,
    ).first()
    if customer is None:
        raise ValueError("Pelanggan pembeli aktif tidak ditemukan pada tenant ini.")
    order = BaglogOrder(tenant=tenant, customer=customer, created_by=user, order_date=order_date, note=note)
    order.save()
    seen = set()
    for variety_id, quantity in lines:
        variety = Variety.objects.filter(tenant=tenant, is_active=True, pk=variety_id).first()
        if variety is None:
            raise ValueError("Jenis jamur tidak aktif atau bukan milik tenant ini.")
        if variety.pk in seen:
            raise ValueError("Jenis jamur yang sama hanya boleh dimasukkan satu kali.")
        seen.add(variety.pk)
        if int(quantity) <= 0:
            raise ValueError("Jumlah pesanan harus lebih dari nol.")
        price = current_baglog_price(tenant=tenant, customer=customer, variety=variety, on_date=order_date)
        BaglogOrderLine.objects.create(order=order, variety=variety, quantity=int(quantity), unit_price=price)
    if not seen:
        raise ValueError("Pesanan harus memiliki setidaknya satu jenis baglog.")
    return order


def _reserve_available(*, tenant, order, user, on_date):
    for line in order.lines.select_related("variety").order_by("id"):
        remaining = max(line.quantity - _line_fulfilled(line) - order_reserved_quantity(line), 0)
        if not remaining:
            continue
        for row in _stock_rows(tenant=tenant, variety=line.variety, on_date=on_date):
            take = min(remaining, row["available"])
            if not take:
                continue
            reservation = BaglogReservation.objects.create(
                order_line=line, allocation=row["allocation"], rack=row["rack"],
                quantity=take, created_by=user,
            )
            BaglogReservationMovement.objects.create(
                reservation=reservation, quantity_delta=take,
                note=f"Reservasi pesanan {order.order_number}", created_by=user,
            )
            remaining -= take
            if not remaining:
                break


@transaction.atomic
def confirm_baglog_order(*, tenant, order_id, user, on_date=None):
    """Konfirmasi pesanan, reservasi stok Kumbung yang tersedia, dan biarkan kekurangan menunggu."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    order = BaglogOrder.objects.select_for_update(of=("self",)).filter(tenant=tenant, pk=order_id).first()
    if order is None or order.status != BaglogOrder.Status.SUBMITTED:
        raise ValueError("Pesanan tidak ditemukan atau statusnya bukan Diajukan.")
    _reserve_available(tenant=tenant, order=order, user=user, on_date=on_date or timezone.localdate())
    order.status = BaglogOrder.Status.APPROVED
    order.confirmed_by = user
    order.save(update_fields=["status", "confirmed_by", "updated_at"])
    return order


@transaction.atomic
def reserve_new_baglog_stock(*, tenant, order_id, user, on_date=None):
    """Cadangkan stok yang baru tersedia untuk kekurangan pada pesanan aktif."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    order = BaglogOrder.objects.select_for_update(of=("self",)).filter(tenant=tenant, pk=order_id).first()
    if order is None or order.status not in {BaglogOrder.Status.APPROVED, BaglogOrder.Status.PARTIAL}:
        raise ValueError("Pesanan tidak ditemukan atau tidak lagi menunggu stok.")
    _reserve_available(tenant=tenant, order=order, user=user, on_date=on_date or timezone.localdate())
    return order


@transaction.atomic
def reject_or_cancel_baglog_order(*, tenant, order_id, user, cancel=False):
    """Tolak pesanan diajukan atau batalkan pesanan tenant yang sudah dikonfirmasi."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    order = BaglogOrder.objects.select_for_update(of=("self",)).filter(tenant=tenant, pk=order_id).first()
    if order is None:
        raise ValueError("Pesanan tidak ditemukan pada tenant ini.")
    allowed = {BaglogOrder.Status.SUBMITTED, BaglogOrder.Status.APPROVED, BaglogOrder.Status.PARTIAL}
    if order.status not in allowed:
        raise ValueError("Pesanan ini tidak dapat ditolak atau dibatalkan pada status sekarang.")
    if cancel and order.status == BaglogOrder.Status.SUBMITTED:
        raise ValueError("Pesanan yang belum disetujui tidak dapat dibatalkan tenant; gunakan penolakan.")
    if cancel:
        reservations = BaglogReservation.objects.filter(order_line__order=order).order_by("id")
        for reservation in reservations:
            remaining = _reservation_balance(reservation)
            if remaining:
                BaglogReservationMovement.objects.create(
                    reservation=reservation, quantity_delta=-remaining,
                    note=f"Pelepasan reservasi pesanan {order.order_number}", created_by=user,
                )
        order.status = BaglogOrder.Status.CANCELLED
    else:
        if order.status != BaglogOrder.Status.SUBMITTED:
            raise ValueError("Pesanan yang sudah disetujui dibatalkan, bukan ditolak.")
        order.status = BaglogOrder.Status.REJECTED
    order.save(update_fields=["status", "updated_at"])
    return order


@transaction.atomic
def fulfill_baglog_order(*, tenant, order_id, user, quantities, invoice_date=None):
    """Penuhi jumlah yang dicadangkan; stok rak keluar dan invoice dibuat dalam satu transaksi."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    order = BaglogOrder.objects.select_for_update(of=("self",)).filter(tenant=tenant, pk=order_id).first()
    if order is None or order.status not in {BaglogOrder.Status.APPROVED, BaglogOrder.Status.PARTIAL}:
        raise ValueError("Pesanan tidak ditemukan atau belum disetujui.")
    invoice_date = invoice_date or timezone.localdate()
    requested = {int(key): int(value or 0) for key, value in quantities.items()}
    order_lines = list(order.lines.select_related("variety").order_by("id"))
    order_line_ids = {line.pk for line in order_lines}
    if any(line_id not in order_line_ids for line_id in requested):
        raise ValueError("Baris pemenuhan tidak sesuai dengan pesanan.")
    total = Decimal("0")
    for line in order_lines:
        amount = requested.get(line.pk, 0)
        if amount < 0 or amount > line.quantity - _line_fulfilled(line):
            raise ValueError("Jumlah pemenuhan melebihi sisa pesanan.")
        reserved = sum(BaglogReservationMovement.objects.filter(
            reservation__order_line=line,
        ).values_list("quantity_delta", flat=True))
        if amount > reserved:
            raise ValueError("Jumlah yang diminta melebihi stok pesanan yang sudah dicadangkan.")
        total += line.unit_price * amount
    if total <= 0:
        raise ValueError("Masukkan jumlah baglog yang akan dipenuhi.")
    invoice = BaglogInvoice(
        tenant=tenant, order=order, invoice_date=invoice_date,
        created_by=user, total=total,
    )
    invoice.save()
    from ..reports.hpp import _overhead_rate_data
    rates, final_months = _overhead_rate_data(tenant)
    for line in order_lines:
        remaining_request = requested.get(line.pk, 0)
        reservations = list(BaglogReservation.objects.select_for_update(of=("self",)).filter(
            order_line=line,
        ).select_related(
            "allocation__variety", "allocation__run__source_run", "rack__location",
        ).prefetch_related(
            "allocation__run__sources__sterilization_run__inputs__logging__overhead_allocation",
            "allocation__run__source_run__inputs__logging__overhead_allocation",
        ).order_by("created_at", "id"))
        for reservation in reservations:
            if not remaining_request:
                break
            reserved = _reservation_balance(reservation)
            amount = min(reserved, remaining_request)
            if not amount:
                continue
            rack_rows = list(BaglogRackStockMovement.objects.select_for_update(of=("self",)).filter(
                allocation=reservation.allocation, rack=reservation.rack,
            ).order_by("id"))
            physical = sum(row.quantity_delta for row in rack_rows)
            if physical < amount:
                raise ValueError("Stok fisik di rak tidak lagi mencukupi untuk pemenuhan. Periksa reservasi pesanan.")
            BaglogRackStockMovement.objects.create(
                allocation=reservation.allocation, location=reservation.rack.location,
                rack=reservation.rack, quantity_delta=-amount,
                note=f"Pemenuhan pesanan {order.order_number}", created_by=user,
            )
            BaglogReservationMovement.objects.create(
                reservation=reservation, quantity_delta=-amount,
                note=f"Pemenuhan pesanan {order.order_number}", created_by=user,
            )
            unit_cost, cost_is_final = allocation_cost_snapshot(
                reservation.allocation, rates=rates, final_months=final_months,
            )
            BaglogInvoiceLine.objects.create(
                invoice=invoice, order_line=line, allocation=reservation.allocation,
                rack=reservation.rack, quantity=amount, unit_price=line.unit_price,
                line_total=line.unit_price * amount,
                unit_cost=unit_cost,
                cost_total=(unit_cost * amount).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
                cost_status=(
                    BaglogInvoiceLine.CostStatus.FINAL if cost_is_final
                    else BaglogInvoiceLine.CostStatus.PROVISIONAL
                ),
                cost_finalized_at=timezone.now() if cost_is_final else None,
            )
            remaining_request -= amount
        if remaining_request:
            raise ValueError("Jumlah yang diminta melebihi stok pesanan yang sudah dicadangkan.")
    complete = all(_line_fulfilled(line) >= line.quantity for line in order_lines)
    order.status = BaglogOrder.Status.FULFILLED if complete else BaglogOrder.Status.PARTIAL
    order.save(update_fields=["status", "updated_at"])
    from finance.baglog_sales import post_baglog_invoice

    customer = order.customer.customer
    post_baglog_invoice(
        tenant=tenant,
        invoice_id=invoice.pk,
        invoice_number=invoice.invoice_number,
        invoice_date=invoice.invoice_date,
        total=invoice.total,
        cost_total=sum(
            BaglogInvoiceLine.objects.filter(invoice=invoice).values_list("cost_total", flat=True),
            Decimal("0"),
        ),
        memo=f"Penjualan baglog {invoice.invoice_number} · {customer.name}",
        customer_id=customer.pk,
        customer_name=customer.name,
        user=user,
    )
    return invoice


@transaction.atomic
def record_baglog_payment(*, tenant, invoice_id, user, payment_date, amount, reference="", note=""):
    """Catat pembayaran sebagian/lunas dengan saldo dihitung dari ledger pembayaran."""
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    invoice = BaglogInvoice.objects.select_for_update(of=("self",)).filter(tenant=tenant, pk=invoice_id).first()
    if invoice is None:
        raise ValueError("Tagihan tidak ditemukan pada tenant ini.")
    amount = Decimal(amount)
    if amount <= 0:
        raise ValueError("Jumlah pembayaran harus lebih besar dari nol.")
    paid = sum(BaglogPayment.objects.filter(invoice=invoice).values_list("amount", flat=True), Decimal("0"))
    if amount + paid > invoice.total:
        raise ValueError("Pembayaran melebihi sisa tagihan.")
    payment = BaglogPayment.objects.create(
        invoice=invoice, payment_date=payment_date, amount=amount,
        reference=reference, note=note, created_by=user,
    )
    from finance.baglog_sales import post_baglog_payment

    post_baglog_payment(
        tenant=tenant,
        payment_id=payment.pk,
        invoice_number=invoice.invoice_number,
        payment_date=payment.payment_date,
        amount=payment.amount,
        user=user,
    )
    return payment


def invoice_balance(invoice):
    """Hitung sisa tagihan dengan Decimal di Python, bukan agregasi database."""
    paid = sum(BaglogPayment.objects.filter(invoice=invoice).values_list("amount", flat=True), Decimal("0"))
    return invoice.total - paid


def order_reserved_quantity(order_line):
    """Jumlah stok yang saat ini dicadangkan untuk satu baris pesanan."""
    return sum(
        BaglogReservationMovement.objects.filter(reservation__order_line=order_line)
        .values_list("quantity_delta", flat=True)
    )


def order_shortage(order_line):
    """Kekurangan stok setelah reservasi dan pemenuhan pesanan."""
    reserved = order_reserved_quantity(order_line)
    fulfilled = _line_fulfilled(order_line)
    return max(order_line.quantity - reserved - fulfilled, 0)


def baglog_sales_metrics(tenant, *, on_date=None):
    """Ringkasan stok, reservasi, dan kesiapan jual tenant."""
    on_date = on_date or timezone.localdate()
    stock_rows = []
    varieties = Variety.objects.filter(tenant=tenant, is_active=True).order_by("name", "id")
    for variety in varieties:
        stock_rows.extend(_stock_rows(tenant=tenant, variety=variety, on_date=on_date))
    physical = sum(row["physical"] for row in stock_rows)
    reserved = sum(row["reserved"] for row in stock_rows)
    return {
        "physical_stock": physical,
        "reserved_stock": reserved,
        "available_stock": max(physical - reserved, 0),
        "ready_stock": physical,
    }
