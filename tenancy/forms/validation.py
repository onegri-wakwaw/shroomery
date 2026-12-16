"""Utilitas validasi form bersama dengan pesan yang dapat memuat konteks."""

import re
from decimal import Decimal

from django import forms

from .angka import AngkaDecimalField


VALIDATION_MESSAGES = {
    "rows.select_required": "{row}: Pilih {item} untuk baris ini.",
    "rows.unavailable": "{row}: {item} tidak tersedia untuk {context} tenant ini.",
    "rows.quantity_required": "{row}: Jumlah {item} wajib diisi.",
    "rows.incomplete": "{row}: Lengkapi {fields}, atau kosongkan baris ini.",
    "rows.duplicate": "{name}: {item} tidak boleh dipilih lebih dari satu kali.",
    "rows.duplicate_in_context": "{item} {name} hanya boleh muncul satu kali {context}.",
    "rows.minimum": "Tambahkan minimal {item} {context}.",
    "quantity.exceeds_available": "Jumlah melebihi sisa {available} {unit}.",
    "quantity.exceeds_capacity": "Total muatan {total} melebihi kapasitas {equipment} {capacity} {unit}.",
}


def validation_message(code, **context):
    """Bentuk pesan dari katalog bersama dengan data kontekstual yang eksplisit."""
    try:
        template = VALIDATION_MESSAGES[code]
    except KeyError as error:
        raise ValueError(f"Kode pesan validasi tidak dikenal: {code}") from error
    try:
        return template.format_map(context)
    except KeyError as error:
        raise ValueError(f"Konteks pesan validasi {code!r} kurang lengkap: {error.args[0]}") from error


def form_row_label(form, default="Baris ini"):
    """Ambil nomor baris dari prefix Django form dinamis bila tersedia."""
    match = re.search(r"-(\d+)$", getattr(form, "prefix", "") or "")
    return f"Baris {int(match.group(1)) + 1}" if match else default


def clean_complete_row(form, field_names, *, fields_label, row=None):
    """Tolak baris yang hanya terisi sebagian dan jelaskan konteks barisnya."""
    if any(form.errors.get(name) for name in field_names):
        return
    values = [form.cleaned_data.get(name) for name in field_names]
    present = [value not in form.fields[name].empty_values for name, value in zip(field_names, values)]
    if any(present) and not all(present):
        form.add_error(None, validation_message(
            "rows.incomplete", row=row or form_row_label(form), fields=fields_label,
        ))


def require_rows(rows, *, item, context):
    """Pastikan koleksi baris operasional memiliki setidaknya satu entri."""
    if not rows:
        raise forms.ValidationError(validation_message(
            "rows.minimum", item=item, context=context,
        ))
    return rows


def clean_unique_formset(
    formset, *, field_name, item_label, context, minimum_item, minimum_context,
):
    """Validasi keunikan dan keberadaan baris formset yang merujuk objek tenant."""
    lines = []
    seen = set()
    for form in formset.forms:
        if not form.cleaned_data:
            continue
        item = form.cleaned_data.get(field_name)
        if item is None:
            continue
        if item.pk in seen:
            raise forms.ValidationError(validation_message(
                "rows.duplicate_in_context", item=item_label,
                name=getattr(item, "name", str(item)), context=context,
            ))
        seen.add(item.pk)
        lines.append((item.pk, form.cleaned_data.get("quantity")))
    require_rows(lines, item=minimum_item, context=minimum_context)
    formset.lines = lines
    return lines


class ContextualValidationMixin:
    """Menyediakan penyisipan pesan katalog ke error Django pada field/form."""

    def add_context_error(self, field, code, **context):
        if field == "__field__":
            field = None
        self.add_error(field, forms.ValidationError(validation_message(code, **context)))

    def clean_material_rows(
        self,
        *,
        materials_by_id,
        context,
        item="bahan",
        duplicate_error_on_form=False,
        auto_quantity=None,
        minimum_quantity=Decimal("0.0001"),
    ):
        """Validasi baris dinamis bahan; aturan khusus proses tetap di form pemanggil."""
        indices = sorted(
            {
                match.group(1)
                for key in self.data
                if (match := re.fullmatch(r"material_id_(\d+)", key))
            },
            key=int,
        )
        submitted = {}
        for index in indices:
            row = f"Baris {int(index)}"
            material_field = f"material_id_{index}"
            quantity_field = f"material_qty_{index}"
            if self.errors.get(material_field) or self.errors.get(quantity_field):
                continue
            material_id = self.data.get(material_field, "").strip()
            raw_quantity = self.data.get(quantity_field, "").strip()
            if not material_id and not raw_quantity:
                continue
            if not material_id:
                self.add_context_error(material_field, "rows.select_required", row=row, item=item)
                continue
            material = materials_by_id.get(material_id)
            if material is None:
                self.add_context_error(
                    material_field, "rows.unavailable", row=row, item=item, context=context,
                )
                continue
            if material.pk in submitted:
                error_field = None if duplicate_error_on_form else material_field
                self.add_context_error(error_field, "rows.duplicate", name=material.name, item=item)
                continue
            quantity = auto_quantity(material) if auto_quantity else None
            if quantity is None:
                if not raw_quantity:
                    self.add_context_error(
                        quantity_field, "rows.quantity_required", row=row, item=item,
                    )
                    continue
                try:
                    quantity = AngkaDecimalField(
                        max_digits=15, decimal_places=4, min_value=minimum_quantity,
                    ).clean(raw_quantity)
                except forms.ValidationError as error:
                    self.add_error(quantity_field, error)
                    continue
            submitted.setdefault(material.pk, (material, quantity))
        return list(submitted.values())
