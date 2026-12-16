"""Aturan pemakaian bahan yang dapat dikonfigurasi per tenant."""

from decimal import Decimal, ROUND_HALF_UP

QUANTITY_PLACES = Decimal("0.0001")


def baglog_quantity_for_material(material, baglog_count):
    """Kembalikan jumlah otomatis, atau None jika bahan diisi manual.

    Aturan disimpan pada material, bukan pada nama bahan. Tenant yang memakai
    cincin, majun, tali, atau bahan lain dapat menandai bahannya sendiri dan
    menentukan faktor pemakaian per baglog.
    """
    if material is None or not material.follows_baglog_count:
        return None
    return (Decimal(baglog_count) * Decimal(material.quantity_per_baglog)).quantize(
        QUANTITY_PLACES, rounding=ROUND_HALF_UP,
    )
