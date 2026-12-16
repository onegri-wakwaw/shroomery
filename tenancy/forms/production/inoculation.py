"""Formulir preset dan pencatatan Inokulasi."""

import re
from decimal import Decimal

from django import forms
from django.utils import timezone

from ..angka import AngkaDecimalField, AngkaInput, AngkaIntegerField
from ...domain.inventory.material_filters import inoculation_materials, inoculation_preset_materials
from ...models import InoculationPreset, Material, ProductionMachine, SterilizationRun, Variety
from ..validation import ContextualValidationMixin, validation_message


class InoculationPresetForm(ContextualValidationMixin, forms.Form):
    name = forms.CharField(
        label="Nama Preset", max_length=120,
        widget=forms.TextInput(attrs={"class": "form-field", "placeholder": "Contoh: Inokulasi standar"}),
    )
    standard_baglog_count = AngkaDecimalField(
        label="Basis Baglog", max_digits=10, decimal_places=0,
        min_value=1, max_value=2147483647,
        widget=AngkaInput(preset="int", attrs={"class": "form-field", "placeholder": "100"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.materials = list(inoculation_preset_materials(tenant).select_related("unit", "balance"))
        self.material_by_id = {str(material.pk): material for material in self.materials}
        self.material_lines = []
        if self.is_bound:
            indices = sorted(
                {match.group(1) for key in self.data if (match := re.fullmatch(r"material_id_(\d+)", key))},
                key=int,
            )
            choices = [(str(item.pk), item.name) for item in self.materials]
            for index in indices:
                self.fields[f"material_id_{index}"] = forms.ChoiceField(
                    required=False,
                    choices=[("", "Pilih bahan pendukung…"), *choices],
                    error_messages={"invalid_choice": validation_message(
                        "rows.unavailable", row=f"Baris {int(index)}", item="bahan pendukung", context="preset Inokulasi",
                    )},
                    widget=forms.Select(attrs={"class": "form-field min-w-0"}),
                )
                self.fields[f"material_qty_{index}"] = AngkaDecimalField(
                    required=False, max_digits=15, decimal_places=4,
                    min_value=Decimal("0.0001"), label="Jumlah bahan",
                    widget=AngkaInput(preset="qty", attrs={"class": "form-field min-w-0", "placeholder": "0"}),
                )

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if InoculationPreset.objects.filter(tenant=self.tenant, name__iexact=name).exists():
            raise forms.ValidationError("Nama preset ini sudah digunakan pada tenant ini.")
        return name

    def clean_standard_baglog_count(self):
        count = self.cleaned_data["standard_baglog_count"]
        if count != count.to_integral_value():
            raise forms.ValidationError("Basis baglog harus berupa bilangan bulat.")
        return int(count)

    def clean(self):
        cleaned = super().clean()
        self.material_lines = []
        self.material_lines = self.clean_material_rows(
            materials_by_id=self.material_by_id,
            context="preset Inokulasi",
            item="bahan pendukung",
            duplicate_error_on_form=True,
        )
        if not self.material_lines:
            self.add_error(None, validation_message("rows.minimum", item="satu bahan pendukung", context="ke preset Inokulasi"))
        return cleaned


class InoculationRunForm(ContextualValidationMixin, forms.Form):
    process_date = forms.DateField(
        label="Tanggal Inokulasi", initial=timezone.localdate, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )

    def __init__(self, *args, tenant, source_options=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.source_options = {str(item["id"]): item for item in source_options}
        self.selected_sources = []
        self.varieties = list(Variety.objects.filter(tenant=tenant, is_active=True).order_by("name", "id")) if tenant else []
        self.seed_materials = list(inoculation_materials(tenant).filter(kind=Material.Kind.RAW).select_related("unit", "balance")) if tenant else []
        self.support_materials = list(inoculation_preset_materials(tenant).select_related("unit", "balance")) if tenant else []
        self.machine_queryset = ProductionMachine.objects.filter(
            tenant=tenant, is_active=True, category=ProductionMachine.Category.INOCULATION,
        ).order_by("name", "id") if tenant else ProductionMachine.objects.none()
        self.machines = list(self.machine_queryset)
        self.fields["machine"] = forms.ModelChoiceField(
            queryset=self.machine_queryset,
            required=False,
            label="Mesin Inokulasi (opsional)",
            empty_label="Tanpa overhead mesin",
            widget=forms.Select(attrs={"class": "form-field"}),
        )
        self.seed_by_id = {str(material.pk): material for material in self.seed_materials}
        self.support_by_id = {str(material.pk): material for material in self.support_materials}
        self.allocations = []
        self.material_lines = []
        for variety in self.varieties:
            suffix = str(variety.pk)
            self.fields[f"variety_count_{suffix}"] = AngkaIntegerField(
                required=False, min_value=0, label=f"Baglog {variety.name}",
                widget=AngkaInput(preset="int", attrs={"class": "form-field", "placeholder": "0", "data-inoculation-quantity": "true", "data-inoculation-field": "count", "data-variety-id": suffix}),
            )
            self.fields[f"variety_reject_{suffix}"] = AngkaIntegerField(
                required=False, min_value=0, label=f"Reject {variety.name}",
                widget=AngkaInput(preset="int", attrs={"class": "form-field", "placeholder": "0", "data-inoculation-field": "reject", "data-variety-id": suffix}),
            )
            matching_seeds = [item for item in self.seed_materials if item.seed_variety_id == variety.pk]
            generic_seeds = [item for item in self.seed_materials if item.seed_variety_id is None]
            eligible_seeds = matching_seeds or generic_seeds
            seed_choices = [(str(item.pk), item.name) for item in eligible_seeds]
            initial_seed = matching_seeds[0] if len(matching_seeds) == 1 else None
            if initial_seed is None and not matching_seeds and len(generic_seeds) == 1:
                initial_seed = generic_seeds[0]
            self.fields[f"seed_material_{suffix}"] = forms.ChoiceField(
                required=False,
                choices=[("", "Pilih bibit F2…"), *seed_choices],
                initial=str(initial_seed.pk) if initial_seed else None,
                label=f"Bibit F2 {variety.name}",
                error_messages={"invalid_choice": "Bahan bibit tidak dipetakan untuk jenis jamur ini atau tidak tersedia pada tenant."},
                widget=forms.Select(attrs={"class": "form-field", "data-inoculation-field": "seed", "data-variety-id": suffix, **({"data-seed-locked": "true", "disabled": "disabled"} if matching_seeds else {})}),
            )
            self.fields[f"seed_qty_{suffix}"] = AngkaDecimalField(
                required=False, max_digits=15, decimal_places=4, min_value=Decimal("0"),
                label=f"Jumlah bibit {variety.name}",
                widget=AngkaInput(preset="qty", attrs={"class": "form-field", "placeholder": "0", "data-inoculation-field": "seed-quantity", "data-variety-id": suffix}),
            )
        if self.is_bound:
            indices = sorted(
                {match.group(1) for key in self.data if (match := re.fullmatch(r"material_id_(\d+)", key))},
                key=int,
            )
            for index in indices:
                self.fields[f"material_id_{index}"] = forms.ChoiceField(
                    required=False,
                    choices=[("", "Pilih bahan pendukung…"), *((str(item.pk), item.name) for item in self.support_materials)],
                    error_messages={"invalid_choice": validation_message(
                        "rows.unavailable", row=f"Baris {int(index)}", item="bahan pendukung", context="fase Inokulasi",
                    )},
                    widget=forms.Select(attrs={"class": "form-field min-w-0"}),
                )
                self.fields[f"material_qty_{index}"] = AngkaDecimalField(
                    required=False, max_digits=15, decimal_places=4, min_value=Decimal("0.0001"),
                    label="Jumlah bahan pendukung",
                    widget=AngkaInput(preset="qty", attrs={"class": "form-field min-w-0", "placeholder": "0"}),
                )

    def clean(self):
        cleaned = super().clean()
        self.selected_sources = []
        selected_ids = self.data.getlist("source_run") if hasattr(self.data, "getlist") else []
        if not selected_ids and self.data.get("source_run"):
            selected_ids = [self.data.get("source_run")]
        selected_ids = list(dict.fromkeys(str(value).strip() for value in selected_ids if str(value).strip()))
        if not selected_ids:
            self.add_error(None, "Pilih minimal satu lot Sterilisasi.")
        for source_id in selected_ids:
            source = self.source_options.get(source_id)
            raw_quantity = self.data.get(f"source_qty_{source_id}", "").strip()
            if not raw_quantity and len(selected_ids) == 1:
                # Kompatibilitas untuk POST lama dengan satu lot sumber.
                raw_quantity = str(sum(
                    cleaned.get(f"variety_count_{variety.pk}") or 0
                    for variety in self.varieties
                ))
            if source is None:
                self.add_error(None, "Salah satu lot sumber tidak tersedia atau bukan milik tenant ini.")
                continue
            if not raw_quantity:
                self.add_error(None, f"Isi jumlah yang diambil dari lot {source['run_number']}.")
                continue
            try:
                quantity = AngkaIntegerField(min_value=1).clean(raw_quantity)
            except forms.ValidationError as error:
                self.add_error(None, f"Jumlah lot {source['run_number']} tidak valid: {error.messages[0]}")
                continue
            available = int(source["available"])
            if quantity > available:
                self.add_error(None, f"Jumlah lot {source['run_number']} melebihi sisa {available} baglog.")
                continue
            self.selected_sources.append({"source_run_id": int(source_id), "baglog_count": quantity})
        if len(self.selected_sources) != len(selected_ids):
            self.selected_sources = []

        self.allocations = []
        total = 0
        for variety in self.varieties:
            suffix = str(variety.pk)
            count = cleaned.get(f"variety_count_{suffix}") or 0
            reject = cleaned.get(f"variety_reject_{suffix}") or 0
            seed_id = cleaned.get(f"seed_material_{suffix}") or ""
            raw_seed_qty = self.data.get(f"seed_qty_{suffix}", "").strip()
            if count == 0:
                raw_reject = self.data.get(f"variety_reject_{suffix}", "").strip()
                reject_has_value = bool(raw_reject and raw_reject not in {"0", "0,", "0."})
                seed_quantity_has_value = bool(raw_seed_qty and raw_seed_qty not in {"0", "0,", "0."})
                if reject_has_value or seed_quantity_has_value:
                    self.add_error(f"variety_count_{suffix}", "Isi jumlah alokasi sebelum data reject atau bibit.")
                continue
            total += count
            if reject >= count:
                self.add_error(f"variety_reject_{suffix}", "Jumlah reject harus lebih kecil dari alokasi agar ada baglog baik.")
            if not seed_id:
                self.add_error(f"seed_material_{suffix}", "Pilih bahan bibit F2 untuk jenis ini.")
                continue
            seed = self.seed_by_id.get(str(seed_id))
            if seed is None:
                continue
            if seed.seed_variety_id and seed.seed_variety_id != variety.pk:
                self.add_error(f"seed_material_{suffix}", "Bibit F2 ini dipetakan untuk jenis jamur lain.")
                continue
            if not raw_seed_qty:
                self.add_error(f"seed_qty_{suffix}", "Jumlah pemakaian bibit wajib diisi.")
                continue
            try:
                seed_quantity = AngkaDecimalField(max_digits=15, decimal_places=4, min_value=Decimal("0")).clean(raw_seed_qty)
            except forms.ValidationError as error:
                self.add_error(f"seed_qty_{suffix}", error)
                continue
            if seed_quantity <= 0:
                self.add_error(f"seed_qty_{suffix}", "Jumlah pemakaian bibit harus lebih besar dari nol.")
                continue
            self.allocations.append({
                "variety_id": variety.pk, "baglog_count": count,
                "reject_count": reject, "seed_material_id": seed.pk,
                "seed_quantity": seed_quantity,
            })
        if not self.allocations:
            self.add_error(None, "Alokasikan baglog ke minimal satu jenis jamur dan lengkapi bahan bibitnya.")
        self.total_allocation = total
        if self.selected_sources and total != sum(item["baglog_count"] for item in self.selected_sources):
            self.add_error(None, "Total alokasi semua jenis jamur harus sama dengan total baglog yang diambil dari lot sumber.")

        self.material_lines = self.clean_material_rows(
            materials_by_id=self.support_by_id,
            context="fase Inokulasi",
            item="bahan pendukung",
        )
        return cleaned
