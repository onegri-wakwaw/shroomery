"""Pembelian jamur segar dari Portal Pelanggan.

Keputusan owner 2026-12-16 (desain portal §4.4):

- pelanggan **membeli langsung** di portal; pembelian langsung menjadi
  tagihan (tidak ada model pesanan/approval pesanan);
- stok turun **saat tagihan terbit**; tidak ada reservasi;
- alokasi lot memakai **FIFO** — lot dengan panen terlama lebih dulu;
- harga dan HPP lot dibekukan saat tagihan terbit (snapshot);
- jurnal tagihan portal tetap **draft** sampai owner mem-posting, karena
  aktor portal bukan owner tenant (pola non-owner yang sudah dipakai).
"""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from core.angka import format_angka

from ...models import MushroomInvoice, Tenant, TenantCustomer, Variety
from ...services import feature_enabled
from ..sales.mushroom_sales import create_mushroom_invoice, lot_harvests, mushroom_stock_rows
from .catalog import MIN_ORDER_KG
from .notifications import notify_invoice_issued

QTY_PLACES = Decimal("0.0001")


def _quantity(value):
    return Decimal(value or 0).quantize(QTY_PLACES, rounding=ROUND_HALF_UP)


def fifo_lot_rows(tenant, variety):
    """Lot dengan saldo untuk satu jenis, diurutkan panen terlama lebih dulu.

    Satu lot hanya berisi satu jenis jamur. Urutan FIFO memakai tanggal
    panen pertama lot, lalu nomor lot sebagai pemutus seri.
    """
    rows = []
    for row in mushroom_stock_rows(tenant):
        if row["variety"].pk != variety.pk:
            continue
        harvests = lot_harvests(row["allocation"])
        first_harvest_date = harvests[0].harvest_date if harvests else date.min
        rows.append({
            "allocation": row["allocation"],
            "variety": row["variety"],
            "available_kg": row["available_kg"],
            "first_harvest_date": first_harvest_date,
        })
    rows.sort(key=lambda item: (item["first_harvest_date"], item["allocation"].pk))
    return rows


def allocate_fifo(*, tenant, variety, quantity_kg):
    """Alokasi kg ke lot FIFO; hasil ``[{allocation, quantity_kg}]``.

    Melempar ``ValueError`` bila stok tidak cukup.
    """
    remaining = _quantity(quantity_kg)
    if remaining <= 0:
        raise ValueError("Jumlah pembelian harus lebih besar dari nol.")
    allocations = []
    for row in fifo_lot_rows(tenant, variety):
        if remaining <= 0:
            break
        available = _quantity(row["available_kg"])
        if available <= 0:
            continue
        take = min(available, remaining)
        allocations.append({"allocation": row["allocation"], "quantity_kg": take})
        remaining = _quantity(remaining - take)
    if remaining > 0:
        raise ValueError(
            f"Stok {variety.name} tidak mencukupi (kurang {remaining} kg)."
        )
    return allocations


@transaction.atomic
def purchase_portal_mushroom(
    *,
    tenant,
    customer_link,
    user,
    lines,
    payment_method,
    invoice_date=None,
    note="",
):
    """Terbitkan tagihan portal dari pembelian pelanggan.

    ``lines`` berisi dict ``{"variety_id": ..., "quantity_kg": ...}``.
    Setiap jenis dialokasikan ke lot secara FIFO, lalu tagihan terbit dengan
    snapshot harga dan HPP lot (lewat ``create_mushroom_invoice``).
    """
    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    if not feature_enabled(tenant, "portal-customer"):
        raise ValueError("Portal Pelanggan belum aktif pada tenant ini.")
    if payment_method not in {
        MushroomInvoice.PaymentMethod.TRANSFER,
        MushroomInvoice.PaymentMethod.COD,
    }:
        raise ValueError("Cara bayar tidak valid.")

    customer = (
        TenantCustomer.objects.select_for_update(of=("self",))
        .filter(pk=customer_link.pk, tenant=tenant, is_active=True, is_buyer=True)
        .first()
    )
    if customer is None:
        raise ValueError("Pelanggan pembeli aktif tidak ditemukan pada tenant ini.")

    if not lines:
        raise ValueError("Pilih minimal satu jenis jamur untuk dibeli.")

    invoice_lines = []
    seen = set()
    for entry in lines:
        variety_id = int(entry.get("variety_id") or 0)
        variety = (
            Variety.objects.select_for_update(of=("self",))
            .filter(pk=variety_id, tenant=tenant)
            .first()
        )
        if variety is None:
            raise ValueError("Jenis jamur tidak ditemukan pada tenant ini.")
        if variety.pk in seen:
            raise ValueError("Jenis jamur hanya boleh masuk satu kali dalam satu pembelian.")
        seen.add(variety.pk)
        quantity_kg = _quantity(entry.get("quantity_kg") or 0)
        if quantity_kg < MIN_ORDER_KG:
            raise ValueError(
                f"Pembelian minimum {variety.name} adalah "
                f"{format_angka(MIN_ORDER_KG)} kg."
            )
        for allocation in allocate_fifo(
            tenant=tenant, variety=variety, quantity_kg=quantity_kg,
        ):
            invoice_lines.append({
                "allocation_id": allocation["allocation"].pk,
                "quantity_kg": allocation["quantity_kg"],
            })

    invoice = create_mushroom_invoice(
        tenant=tenant,
        user=user,
        customer_id=customer.pk,
        invoice_date=invoice_date or timezone.localdate(),
        lines=invoice_lines,
        note=note,
        source=MushroomInvoice.Source.PORTAL,
        payment_method=payment_method,
    )
    notify_invoice_issued(tenant, customer.customer, invoice)
    return invoice
