"""Field angka Indonesia reusable untuk formulir tenancy."""

from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError

from core.angka import format_angka, parse_angka

# Preset ini harus sejajar dengan ``scales`` di tenancy/static/tenancy/app.js.
ANGKA_PRESETS = {
    "rupiah": 0,
    "uang": 2,
    "selisih": 0,
    "int": 0,
    "qty": 4,
    "tarif": 4,
    "takaran": 6,
}


class AngkaInput(forms.TextInput):
    """Widget input angka yang dikelola formatter global server dan JavaScript."""

    def __init__(self, attrs=None, *, preset="rupiah"):
        if preset not in ANGKA_PRESETS:
            raise ValueError(f"Preset angka tidak dikenal: {preset}")
        self.preset = preset
        attrs = {"type": "text", "inputmode": "decimal", "autocomplete": "off", **(attrs or {})}
        attrs.setdefault("data-angka", preset)
        super().__init__(attrs)

    def format_value(self, value):
        if isinstance(value, (Decimal, int)) and not isinstance(value, bool):
            return format_angka(value, desimal=ANGKA_PRESETS[self.preset])
        return super().format_value(value)


class AngkaIntegerField(forms.IntegerField):
    """Integer field berbasis parser angka global untuk jumlah unit."""

    default_error_messages = {
        **forms.IntegerField.default_error_messages,
        "invalid": "Masukkan bilangan bulat yang valid.",
    }

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, int) and not isinstance(value, bool):
            return super().to_python(value)
        if isinstance(value, Decimal):
            if value != value.to_integral_value():
                raise ValidationError("Masukkan bilangan bulat tanpa desimal.", code="invalid")
            return super().to_python(int(value))
        try:
            parsed = parse_angka(value)
        except ValueError as error:
            raise ValidationError(str(error), code="invalid") from error
        if parsed != parsed.to_integral_value():
            raise ValidationError("Masukkan bilangan bulat tanpa desimal.", code="invalid")
        return super().to_python(int(parsed))


class AngkaDecimalField(forms.DecimalField):
    """DecimalField yang menerima format Indonesia atau desimal bertitik."""

    default_error_messages = {
        **forms.DecimalField.default_error_messages,
        "invalid": "Format angka tidak valid. Contoh: 1.234,5, 0.5, atau 0,5",
        "max_digits": "Jumlah digit angka maksimal {max_digits}.",
        "max_decimal_places": "Jumlah angka desimal maksimal {max_decimal_places}.",
    }

    def to_python(self, value):
        if value in self.empty_values:
            return None
        if isinstance(value, (Decimal, int)) and not isinstance(value, bool):
            return super().to_python(value)
        try:
            parsed = parse_angka(value)
        except ValueError as error:
            raise ValidationError(str(error), code="invalid") from error
        return super().to_python(parsed)
