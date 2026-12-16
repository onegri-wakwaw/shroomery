"""Formulir pencatatan Logging baglog."""

import re
from decimal import Decimal

from django import forms
from django.utils import timezone

from ..angka import AngkaDecimalField, AngkaInput
from ...domain.inventory.material_filters import logging_materials
from ...domain.inventory.material_rules import baglog_quantity_for_material
from ...models import BaglogLogging, MixingBatch
from ..validation import ContextualValidationMixin, validation_message


class BaglogLoggingForm(ContextualValidationMixin, forms.Form):
    process_date = forms.DateField(
        label="Tanggal Logging", initial=timezone.localdate, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )
    mixing_batch_id = forms.ChoiceField(
        label="Hasil Mixing", choices=[("", "Pilih hasil Mixing")],
        widget=forms.Select(attrs={"class": "form-field", "data-logging-batch-select": "true"}),
    )
    baglog_count = AngkaDecimalField(
        label="Jumlah Baglog Aktual", max_digits=12, decimal_places=4, min_value=1,
        widget=AngkaInput(preset="int", attrs={"class": "form-field", "placeholder": "0"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.batches = list(
            MixingBatch.objects.filter(tenant=tenant)
            .exclude(logging_record__isnull=False)
            .select_related("recipe_version__recipe")
            .order_by("-process_date", "-id")
        )
        self.batch_by_id = {str(batch.pk): batch for batch in self.batches}
        self.fields["mixing_batch_id"].choices = [("", "Pilih hasil Mixing")] + [
            (str(batch.pk), f"{batch.batch_number} · {batch.recipe_version.recipe.name if batch.recipe_version_id else 'Manual'} · {batch.estimated_baglog_count} baglog")
            for batch in self.batches
        ]
        self.materials = list(logging_materials(tenant).select_related("unit", "balance"))
        self.material_by_id = {str(material.pk): material for material in self.materials}
        self.material_lines = []
        if self.is_bound:
            indices = sorted(
                {match.group(1) for key in self.data if (match := re.fullmatch(r"material_id_(\d+)", key))},
                key=int,
            )
            for index in indices:
                self.fields[f"material_id_{index}"] = forms.ChoiceField(
                    required=False,
                    choices=[("", "Pilih bahan Logging…"), *[(str(item.pk), item.name) for item in self.materials]],
                    error_messages={"invalid_choice": validation_message(
                        "rows.unavailable", row=f"Baris {int(index)}", item="bahan", context="fase Logging",
                    )},
                    widget=forms.Select(attrs={"class": "form-field min-w-0"}),
                )
                self.fields[f"material_qty_{index}"] = AngkaDecimalField(
                    required=False, max_digits=15, decimal_places=4, min_value=Decimal("0.0001"),
                    label="Jumlah bahan", widget=AngkaInput(preset="qty", attrs={"class": "form-field min-w-0", "placeholder": "0"}),
                )

    def clean_baglog_count(self):
        count = self.cleaned_data["baglog_count"]
        if count != count.to_integral_value():
            raise forms.ValidationError("Jumlah baglog harus berupa bilangan bulat.")
        return int(count)

    def clean(self):
        cleaned = super().clean()
        batch_id = cleaned.get("mixing_batch_id")
        batch = self.batch_by_id.get(str(batch_id)) if batch_id else None
        if batch_id and batch is None:
            self.add_error("mixing_batch_id", "Hasil Mixing tidak tersedia atau sudah dicatat Logging.")
        cleaned["mixing_batch"] = batch
        baglog_count = cleaned.get("baglog_count")

        self.material_lines = self.clean_material_rows(
            materials_by_id=self.material_by_id,
            context="fase Logging",
            item="bahan",
            auto_quantity=(
                lambda material: baglog_quantity_for_material(material, baglog_count)
                if isinstance(baglog_count, int) else None
            ),
        )
        if not self.material_lines:
            self.add_error(None, validation_message("rows.minimum", item="satu bahan", context="untuk pencatatan Logging"))
        return cleaned
