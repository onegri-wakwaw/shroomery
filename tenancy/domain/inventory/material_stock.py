"""Posting mutasi stok dan biaya rata-rata tertimbang bergerak."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.material_costing import post_stock_change

from ...models import Material, MaterialBalance, MaterialMovement


INBOUND_KINDS = {
    MaterialMovement.Kind.OPENING,
    MaterialMovement.Kind.PURCHASE,
    MaterialMovement.Kind.ADJUSTMENT_IN,
}
OUTBOUND_KINDS = {
    MaterialMovement.Kind.CONSUMPTION,
    MaterialMovement.Kind.ADJUSTMENT_OUT,
}


@transaction.atomic
def post_material_movement(*, tenant, material_id, kind, quantity, unit_cost=None, note="", user=None, purchase_line=None, recorded_at=None):
    """Simpan mutasi append-only dan perbarui cache saldo secara atomik.

    Biaya mutasi keluar selalu diambil dari nilai persediaan saat ini, bukan
    dari input pengguna. Harga mutasi masuk memakai harga aktual yang dikirim.
    """
    if kind not in INBOUND_KINDS | OUTBOUND_KINDS:
        raise ValueError("Jenis mutasi stok tidak dikenal.")
    amount = abs(Decimal(quantity))
    if amount <= 0:
        raise ValueError("Jumlah mutasi harus lebih besar dari nol.")
    material = Material.objects.select_for_update(of=("self",)).filter(pk=material_id, tenant=tenant).first()
    if material is None:
        raise ValueError("Material tidak ditemukan pada tenant aktif.")
    if kind == MaterialMovement.Kind.OPENING:
        from finance.api import material_opening_setup_error

        setup_error = material_opening_setup_error(
            tenant, timezone.localdate(recorded_at or timezone.now()), user=user,
        )
        if setup_error:
            raise ValueError(setup_error)

    balance, _ = MaterialBalance.objects.select_for_update(of=("self",)).get_or_create(material=material)
    signed_quantity = amount if kind in INBOUND_KINDS else -amount
    if kind in {MaterialMovement.Kind.OPENING, MaterialMovement.Kind.PURCHASE}:
        if unit_cost is None:
            raise ValueError("Harga aktual wajib diisi untuk saldo awal atau pembelian.")
        incoming_cost = Decimal(unit_cost)
    elif kind == MaterialMovement.Kind.ADJUSTMENT_IN:
        incoming_cost = Decimal(unit_cost) if unit_cost not in (None, "") else balance.average_unit_cost
        if balance.on_hand == 0 and unit_cost in (None, ""):
            raise ValueError("Isi biaya per unit untuk penyesuaian masuk saat stok masih nol.")
    else:
        incoming_cost = Decimal("0")

    try:
        new_qty, new_value, new_average, cost_snapshot = post_stock_change(
            balance.on_hand,
            balance.inventory_value,
            signed_quantity,
            incoming_cost,
        )
    except ValueError as error:
        raise ValueError(str(error)) from error

    movement = MaterialMovement.objects.create(
        tenant=tenant,
        material=material,
        kind=kind,
        quantity_delta=signed_quantity,
        unit_cost=cost_snapshot,
        note=note,
        created_by=user,
        purchase_line=purchase_line,
        recorded_at=recorded_at or timezone.now(),
    )
    balance.on_hand = new_qty
    balance.inventory_value = new_value
    balance.average_unit_cost = new_average
    balance.save(update_fields=["on_hand", "inventory_value", "average_unit_cost", "updated_at"])
    if kind in {MaterialMovement.Kind.OPENING, MaterialMovement.Kind.PURCHASE}:
        material.unit_price = cost_snapshot
        material.save(update_fields=["unit_price", "updated_at"])
    movement.finance_journal = _post_movement_journal(movement, user)
    return movement


def _post_movement_journal(movement, user):
    """Turunkan mutasi bahan ke jurnal bila buku besar sudah siap."""
    from finance.api import post_material_consumption, post_material_opening

    if movement.kind == MaterialMovement.Kind.OPENING:
        return post_material_opening(
            tenant=movement.tenant,
            movement_id=movement.pk,
            material_name=movement.material.name,
            date_value=timezone.localdate(movement.recorded_at),
            total=abs(Decimal(movement.quantity_delta)) * movement.unit_cost,
            note=movement.note,
            user=user,
        )
    if movement.kind == MaterialMovement.Kind.CONSUMPTION:
        return post_material_consumption(
            tenant=movement.tenant,
            movement_id=movement.pk,
            date_value=timezone.localdate(movement.recorded_at),
            total=abs(Decimal(movement.quantity_delta)) * movement.unit_cost,
            note=movement.note,
            user=user,
        )
    return None
