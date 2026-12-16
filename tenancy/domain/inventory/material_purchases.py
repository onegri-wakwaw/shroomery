"""Mencatat draft, penerimaan, pembayaran, dan alokasi biaya pembelian bahan."""
from decimal import Decimal, ROUND_HALF_UP
from django.db import IntegrityError, transaction
from django.utils import timezone

from .material_stock import post_material_movement
from ...models import (
    Material, MaterialPurchase, MaterialPurchaseLine, MaterialPurchasePayment,
    TenantCustomer,
)


COST_SCALE = Decimal("0.00000001")
MONEY = Decimal("0.01")


def allocate_extra_cost(lines, extra_cost):
    """Alokasikan biaya tambahan secara proporsional terhadap subtotal baris."""
    extra_cost = Decimal(extra_cost or 0)
    total = sum((line["quantity"] * line["unit_cost"] for line in lines), Decimal("0"))
    if extra_cost and total <= 0:
        raise ValueError("Biaya tambahan tidak dapat dialokasikan karena total nilai bahan nol.")
    allocated = []
    remaining = extra_cost
    for index, line in enumerate(lines):
        subtotal = line["quantity"] * line["unit_cost"]
        if index == len(lines) - 1:
            share = remaining
        elif total:
            share = (extra_cost * subtotal / total).quantize(COST_SCALE, rounding=ROUND_HALF_UP)
            share = min(max(share, Decimal("0")), remaining)
            remaining -= share
        else:
            share = Decimal("0")
        unit_cost = (line["unit_cost"] + (share / line["quantity"] if line["quantity"] else 0)).quantize(COST_SCALE, rounding=ROUND_HALF_UP)
        allocated.append({"subtotal": subtotal, "extra_cost": share, "effective_unit_cost": unit_cost})
    return allocated


def create_purchase_draft(
    *, tenant, user, purchase_date, supplier, extra_cost, note, line_data,
    payment_type="cash",
):
    """Buat draft pembelian tenant dengan baris bahan yang tervalidasi."""
    if not line_data:
        raise ValueError("Tambahkan minimal satu baris bahan.")
    payment_type = str(payment_type or "")
    if payment_type not in MaterialPurchase.PaymentType.values:
        raise ValueError("Pilih jenis pembayaran tunai atau kredit.")
    for line in line_data:
        quantity = Decimal(line["quantity"])
        unit_cost = Decimal(line["unit_cost"])
        if quantity <= 0 or unit_cost < 0:
            raise ValueError("Jumlah bahan harus lebih dari nol dan harga tidak boleh negatif.")
        if quantity.as_tuple().exponent < -4 or unit_cost.as_tuple().exponent < -4:
            raise ValueError("Jumlah dan harga maksimal memiliki empat angka desimal.")
    if supplier and (supplier.tenant_id != tenant.pk or not supplier.is_supplier or not supplier.is_active):
        raise ValueError("Pemasok tidak valid untuk tenant aktif.")

    material_ids = {line["material"].pk for line in line_data}
    materials = {
        item.pk: item for item in Material.objects.filter(
            tenant=tenant, is_active=True, pk__in=material_ids,
        ).select_related("unit")
    }
    if material_ids != set(materials):
        raise ValueError("Material tidak valid untuk tenant aktif.")

    try:
        with transaction.atomic():
            purchase = MaterialPurchase.objects.create(
                tenant=tenant, created_by=user,
                purchase_date=purchase_date, received_date=None, supplier=supplier,
                payment_type=payment_type,
                extra_cost=extra_cost, note=note,
            )
            purchase.reference = f"PB-{purchase_date:%Y%m%d}-{purchase.pk:06d}"
            purchase.save(update_fields=["reference"])
            for line in line_data:
                MaterialPurchaseLine.objects.create(
                    purchase=purchase, material=materials[line["material"].pk],
                    quantity=line["quantity"], unit_cost=line["unit_cost"],
                    line_subtotal=line["quantity"] * line["unit_cost"],
                )
    except IntegrityError as error:
        raise ValueError("Nomor referensi pembelian gagal dibuat. Coba simpan ulang draft.") from error
    return purchase


@transaction.atomic
def receive_purchase(*, tenant, purchase_id, user):
    """Terima pembelian, tambahkan stok, dan posting jurnal dalam satu transaksi."""
    purchase = MaterialPurchase.objects.select_for_update(of=("self",)).filter(
        pk=purchase_id, tenant=tenant,
    ).first()
    if not purchase:
        raise ValueError("Pembelian tidak ditemukan pada tenant aktif.")
    if purchase.status != MaterialPurchase.Status.DRAFT:
        raise ValueError("Pembelian ini sudah diterima atau tidak lagi berstatus draft.")
    lines = list(purchase.lines.select_for_update(of=("self",)).select_related("material").order_by("material_id", "id"))
    if not lines:
        raise ValueError("Pembelian tidak memiliki baris bahan.")
    if purchase.supplier_id and (
        purchase.supplier.tenant_id != tenant.pk or not purchase.supplier.is_supplier
    ):
        raise ValueError("Pemasok pembelian tidak valid untuk tenant aktif.")

    allocations = allocate_extra_cost(
        [{"quantity": line.quantity, "unit_cost": line.unit_cost} for line in lines],
        purchase.extra_cost,
    )
    for line, allocation in zip(lines, allocations):
        material = Material.objects.select_for_update(of=("self",)).filter(
            pk=line.material_id, tenant=tenant, is_active=True,
        ).first()
        if material is None:
            raise ValueError("Material pembelian tidak lagi aktif atau bukan milik tenant ini.")
        line.line_subtotal = allocation["subtotal"]
        line.allocated_extra_cost = allocation["extra_cost"]
        line.effective_unit_cost = allocation["effective_unit_cost"]
        line.save(update_fields=["line_subtotal", "allocated_extra_cost", "effective_unit_cost"])
        post_material_movement(
            tenant=tenant, material_id=material.pk, kind="purchase",
            quantity=line.quantity, unit_cost=line.effective_unit_cost,
            note=f"Pembelian {purchase.reference or '#' + str(purchase.pk)}",
            user=user, purchase_line=line,
        )
    received_at = timezone.now()
    MaterialPurchase.objects.filter(pk=purchase.pk, tenant=tenant, status=MaterialPurchase.Status.DRAFT).update(
        status=MaterialPurchase.Status.RECEIVED,
        received_date=timezone.localdate(received_at),
        received_by=user,
        received_at=received_at,
    )
    purchase.status = MaterialPurchase.Status.RECEIVED
    purchase.received_date = timezone.localdate(received_at)
    purchase.received_by = user
    purchase.received_at = received_at

    from finance.api import post_material_receipt

    supplier = purchase.supplier
    purchase.finance_journal = post_material_receipt(
        tenant=tenant,
        purchase_id=purchase.pk,
        reference=purchase.reference,
        date_value=purchase.received_date,
        total=sum((line.line_subtotal + line.allocated_extra_cost for line in lines), Decimal("0")),
        payment_type=purchase.payment_type,
        supplier_id=supplier.customer_id if supplier else "",
        supplier_name=supplier.customer.name if supplier else "",
        user=user,
    )
    return purchase


def purchase_total(purchase):
    """Nilai pembelian yang sudah diterima, termasuk biaya tambahan."""
    return sum(
        (line.line_subtotal + line.allocated_extra_cost for line in purchase.lines.all()),
        Decimal("0"),
    )


def purchase_paid(purchase):
    """Jumlah pembayaran yang sudah tercatat untuk satu pembelian."""
    return sum(
        (payment.amount for payment in purchase.payments.all()), Decimal("0"),
    )


def purchase_remaining(purchase):
    """Sisa utang pembelian setelah seluruh pembayaran tercatat."""
    total = purchase_total(purchase).quantize(MONEY, rounding=ROUND_HALF_UP)
    paid = purchase_paid(purchase).quantize(MONEY, rounding=ROUND_HALF_UP)
    return max(total - paid, Decimal("0.00"))


@transaction.atomic
def pay_purchase(
    *, tenant, purchase_id, user, payment_date, amount, reference="", note="",
):
    """Bayar utang pembelian bahan, sebagian atau penuh."""
    purchase = MaterialPurchase.objects.select_for_update(of=("self",)).filter(
        pk=purchase_id, tenant=tenant,
    ).select_related("supplier__customer").first()
    if not purchase:
        raise ValueError("Pembelian tidak ditemukan pada tenant aktif.")
    if purchase.status != MaterialPurchase.Status.RECEIVED:
        raise ValueError("Pembayaran hanya dapat dicatat untuk pembelian yang sudah diterima.")
    if purchase.payment_type != MaterialPurchase.PaymentType.CREDIT:
        raise ValueError("Pembelian tunai tidak memiliki utang yang perlu dibayar.")
    if payment_date < purchase.received_date:
        raise ValueError("Tanggal pembayaran tidak boleh sebelum tanggal penerimaan barang.")

    amount = Decimal(amount or 0).quantize(MONEY, rounding=ROUND_HALF_UP)
    remaining = purchase_remaining(purchase)
    if amount <= 0:
        raise ValueError("Jumlah pembayaran harus lebih dari nol.")
    if amount > remaining:
        raise ValueError(
            f"Pembayaran melebihi sisa utang pembelian (sisa {remaining:.2f})."
        )

    payment = MaterialPurchasePayment.objects.create(
        purchase=purchase, payment_date=payment_date, amount=amount,
        reference=reference, note=note, created_by=user,
    )
    from finance.api import post_purchase_payment

    supplier = purchase.supplier
    payment.finance_journal = post_purchase_payment(
        tenant=tenant,
        payment_id=payment.pk,
        purchase_id=purchase.pk,
        reference=purchase.reference,
        date_value=payment.payment_date,
        amount=payment.amount,
        supplier_id=supplier.customer_id if supplier else "",
        supplier_name=supplier.customer.name if supplier else "",
        user=user,
    )
    return payment
