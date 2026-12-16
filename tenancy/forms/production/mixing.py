"""Formulir pengaturan resep dan pencatatan batch Mixing."""

import re
from decimal import Decimal, ROUND_HALF_UP

from django import forms
from django.utils import timezone

from ..angka import AngkaDecimalField, AngkaInput, AngkaIntegerField
from ...domain.inventory.material_filters import mixing_recipe_materials
from ...models import MixingRecipe, MixingRecipeVersion
from ..validation import ContextualValidationMixin, validation_message


class MixingRecipeForm(ContextualValidationMixin, forms.Form):
    name = forms.CharField(label="Nama Resep", max_length=120)
    standard_baglog_count = AngkaDecimalField(
        label="Jumlah Baglog Standar", max_digits=12, decimal_places=4,
        min_value=1, max_value=2147483647,
        widget=AngkaInput(preset="int", attrs={"class": "form-field", "placeholder": "0"}),
    )
    reference_material_id = forms.IntegerField(label="Nama Bahan Acuan", min_value=1)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.materials = mixing_recipe_materials(tenant)
        self.material_by_id = {str(material.pk): material for material in self.materials}
        self.fields["name"].widget.attrs.update({"class": "form-field", "placeholder": "Nama resep"})
        material_choices = [(str(item.pk), item.name) for item in self.materials]
        self.fields["reference_material_id"] = forms.ChoiceField(
            label="Nama Bahan Acuan", choices=[("", "Pilih bahan acuan"), *material_choices],
            error_messages={"invalid_choice": "Bahan tidak tersedia untuk resep Mixing tenant ini."},
            widget=forms.Select(attrs={"class": "form-field"}),
        )
        self.material_lines = []
        if self.is_bound:
            indices = sorted({match.group(1) for key in self.data if (match := re.fullmatch(r"material_id_(\d+)", key))}, key=int)
            for index in indices:
                self.fields[f"material_id_{index}"] = forms.ChoiceField(
                    required=False, choices=[("", "Pilih bahan baku…"), *material_choices],
                    error_messages={"invalid_choice": validation_message(
                        "rows.unavailable", row=f"Baris {int(index)}", item="bahan", context="resep Mixing",
                    )},
                    widget=forms.Select(attrs={"class": "form-field min-w-0"}),
                )
                self.fields[f"material_qty_{index}"] = AngkaDecimalField(
                    required=False, max_digits=15, decimal_places=4, min_value=Decimal("0.0001"),
                    label="Jumlah bahan", widget=AngkaInput(preset="qty", attrs={"class": "form-field min-w-0", "placeholder": "0"}),
                )

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if MixingRecipe.objects.filter(tenant=self.tenant, name__iexact=name).exists():
            raise forms.ValidationError("Nama resep ini sudah digunakan pada tenant ini.")
        return name

    def clean_standard_baglog_count(self):
        count = self.cleaned_data["standard_baglog_count"]
        if count != count.to_integral_value():
            raise forms.ValidationError("Jumlah baglog standar harus berupa bilangan bulat.")
        return int(count)

    def clean(self):
        cleaned = super().clean()
        self.material_lines = self.clean_material_rows(
            materials_by_id=self.material_by_id,
            context="resep Mixing",
            item="bahan",
            duplicate_error_on_form=True,
        )

        ids = [material.pk for material, _ in self.material_lines]
        reference_id = cleaned.get("reference_material_id")
        if reference_id is not None and str(reference_id) not in {str(item_id) for item_id in ids}:
            self.add_error("reference_material_id", "Bahan acuan harus termasuk dalam daftar bahan resep.")
        if not self.material_lines:
            self.add_error(None, validation_message("rows.minimum", item="satu bahan", context="ke resep"))
        return cleaned


class MixingBatchForm(ContextualValidationMixin, forms.Form):
    process_date = forms.DateField(
        label="Tanggal", initial=timezone.localdate, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )
    recipe_version_id = forms.ChoiceField(
        label="Resep", choices=[("", "Pilih resep")], required=False,
        widget=forms.Select(attrs={
            "class": "form-field", "data-mixing-recipe-select": "true",
            "onchange": "window.dispatchEvent(new CustomEvent('mixing-recipe-selected', {detail: {id: this.value}}))",
        }),
    )
    estimated_baglog_count = AngkaIntegerField(
        label="Estimasi Jumlah Baglog", required=False,
        min_value=1, max_value=2147483647,
        widget=AngkaInput(preset="int", attrs={"class": "form-field", "placeholder": "0"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.materials = list(mixing_recipe_materials(tenant).select_related("balance", "unit"))
        self.material_by_id = {str(material.pk): material for material in self.materials}
        self.versions = list(
            MixingRecipeVersion.objects.filter(recipe__tenant=tenant, recipe__is_active=True)
            .select_related("recipe", "reference_material")
            .prefetch_related("lines__material__unit")
            .order_by("recipe__name", "-version")
        )
        latest_by_recipe = {}
        for version in self.versions:
            latest_by_recipe.setdefault(version.recipe_id, version)
        self.versions = list(latest_by_recipe.values())
        self.version_by_id = {str(version.pk): version for version in self.versions}
        self.fields["recipe_version_id"].choices = [("", "Pilih resep")] + [
            (str(version.pk), f"{version.recipe.name} (v{version.version})") for version in self.versions
        ]
        self.material_lines = []
        if self.is_bound:
            indices = sorted({match.group(1) for key in self.data if (match := re.fullmatch(r"material_id_(\d+)", key))}, key=int)
            for index in indices:
                self.fields[f"material_id_{index}"] = forms.ChoiceField(
                    required=False, choices=[("", "Pilih bahan baku…"), *[(str(item.pk), item.name) for item in self.materials]],
                    error_messages={"invalid_choice": validation_message(
                        "rows.unavailable", row=f"Baris {int(index)}", item="bahan", context="batch Mixing",
                    )},
                    widget=forms.Select(attrs={"class": "form-field min-w-0"}),
                )
                self.fields[f"material_qty_{index}"] = AngkaDecimalField(
                    required=False, max_digits=15, decimal_places=4, min_value=Decimal("0.0001"),
                    label="Jumlah bahan", widget=AngkaInput(preset="qty", attrs={"class": "form-field min-w-0", "placeholder": "0"}),
                )

    def clean(self):
        cleaned = super().clean()
        self.material_lines = []
        version_id = cleaned.get("recipe_version_id")
        version = self.version_by_id.get(str(version_id)) if version_id else None
        if version_id and version is None:
            self.add_error("recipe_version_id", "Resep tidak tersedia untuk tenant ini.")
        cleaned["recipe_version"] = version

        self.material_lines = self.clean_material_rows(
            materials_by_id=self.material_by_id,
            context="batch Mixing",
            item="bahan",
            duplicate_error_on_form=True,
        )
        submitted = {material.pk: (material, quantity) for material, quantity in self.material_lines}
        if not self.material_lines:
            self.add_error(None, validation_message("rows.minimum", item="satu bahan", context="untuk batch Mixing"))

        if version:
            recipe_lines = {line.material_id: line for line in version.lines.all()}
            reference = version.reference_material
            reference_line = recipe_lines.get(reference.pk)
            if reference_line is None:
                self.add_error(None, "Resep tidak memiliki takaran bahan acuan yang valid.")
            if reference.pk not in submitted:
                self.add_error(None, "Bahan acuan resep wajib disertakan dalam pemakaian bahan.")
            if not any(line.material_id in submitted for line in recipe_lines.values()):
                self.add_error(None, "Pemakaian bahan harus mengikuti resep yang dipilih.")
            if reference_line and reference.pk in submitted:
                reference_quantity = submitted[reference.pk][1]
                estimate = Decimal(version.standard_baglog_count) * reference_quantity / reference_line.quantity
                cleaned["estimated_baglog_count"] = max(1, int(estimate.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
        else:
            manual_count = cleaned.get("estimated_baglog_count")
            if manual_count is None:
                self.add_error("estimated_baglog_count", "Isi estimasi jumlah baglog untuk mode manual.")
            else:
                cleaned["estimated_baglog_count"] = int(manual_count)
        return cleaned
