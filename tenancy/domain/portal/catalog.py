"""Katalog stok Portal Pelanggan: kg tersedia per jenis jamur.

Pelanggan hanya boleh melihat **kg tersedia per jenis** dan harga/kg.
Nomor lot, HPP, reject, write-off, dan overhead tidak pernah masuk ke
katalog ini; data internal tetap dihitung di domain penjualan jamur.
"""

from decimal import Decimal

from ..sales.mushroom_sales import current_mushroom_price, mushroom_stock_rows

# Minimum pembelian per jenis jamur (Q14 desain portal).
MIN_ORDER_KG = Decimal("0.1")


def portal_stock_rows(*, tenant, customer_link):
    """Stok jamur per jenis untuk satu pelanggan portal.

    ``customer_link`` adalah ``TenantCustomer`` pelanggan pada tenant ini;
    harga khusus pelanggan dipakai bila tersedia, jika tidak harga dasar.
    """
    totals = {}
    for row in mushroom_stock_rows(tenant):
        variety = row["variety"]
        entry = totals.setdefault(
            variety.pk, {"variety": variety, "available_kg": Decimal("0")},
        )
        entry["available_kg"] += row["available_kg"]

    rows = []
    for entry in sorted(totals.values(), key=lambda item: item["variety"].name):
        variety = entry["variety"]
        price = None
        try:
            price = current_mushroom_price(
                tenant=tenant, customer=customer_link, variety=variety,
            )
        except ValueError:
            # Harga belum diatur tenant: jenis ini belum bisa dibeli.
            price = None
        available_kg = entry["available_kg"]
        rows.append({
            "variety": variety,
            "available_kg": available_kg,
            "price_per_kg": price,
            "can_order": bool(price is not None and available_kg >= MIN_ORDER_KG),
        })
    return rows
