"""Filter tampilan angka berbasis formatter global di ``core.angka``."""

import re
from decimal import Decimal, InvalidOperation

from django import template

from core.angka import format_angka

register = template.Library()

# Angka Indonesia yang sudah memakai titik ribuan, misalnya "1.234" atau
# "-1.234.567". Nilai seperti ini harus dikembalikan apa adanya supaya
# filter tetap idempoten (aman ketika template sudah memformat beforehand).
_GROUPED_TEKS = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")


def _sudah_terformat(value):
    """True bila string sudah memakai format ribuan Indonesia."""
    if not isinstance(value, str):
        return False
    teks = value.strip()
    if not _GROUPED_TEKS.fullmatch(teks):
        return False
    # "0.500" adalah desimal bergaya titik, bukan ribuan; biarkan diformat.
    return teks.lstrip("-").split(".", 1)[0] != "0"


def _format_nilai(value, *, max_decimals=None):
    """Format angka memakai satu sumber kebenaran di ``core.angka``.

    Nilai yang bukan angka (mis. teks bebas) dikembalikan apa adanya agar
    filter tetap aman dipakai di template campuran. String yang sudah
    berformat ribuan Indonesia juga dikembalikan apa adanya supaya memanggil
    ``angka_ringkas`` dua kali tidak merusak angka.
    """
    if value is None or value == "":
        return ""
    if _sudah_terformat(value):
        return value.strip()
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return value
    if not number.is_finite():
        return value
    return format_angka(number, desimal=max_decimals)


@register.filter
def get_item(mapping, key):
    """Ambil item mapping dengan key yang dibuat dinamis di template."""
    return mapping.get(key, "") if hasattr(mapping, "get") else ""


@register.filter
def form_field(form, name):
    """Ambil BoundField memakai nama yang dirangkai dari data template."""
    return form[name] if name in form.fields else ""


@register.filter
def angka_ringkas(value):
    """Format angka Indonesia dengan pemisah ribuan dan desimal ringkas."""
    return _format_nilai(value)


@register.filter(name="rupiah")
def rupiah(value):
    """Format nilai uang dalam Rupiah tanpa angka desimal."""
    formatted = _format_nilai(value, max_decimals=0)
    if formatted == "":
        return "Rp 0"
    if not isinstance(formatted, str) or formatted.startswith(("Rp",)):
        return formatted
    try:
        Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return formatted
    return f"Rp {formatted}"
