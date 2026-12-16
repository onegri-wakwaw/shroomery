"""Formulir pencatatan run Sterilisasi dan bahan langsung."""

import json
import re
from decimal import Decimal

from django import forms
from django.utils import timezone
from ..angka import AngkaDecimalField, AngkaInput, AngkaIntegerField
from ...domain.inventory.material_filters import sterilization_materials
from ...models import ProductionMachine
from ..validation import ContextualValidationMixin, validation_message


class SterilizationRunForm(ContextualValidationMixin, forms.Form):
    process_date = forms.DateField(
        label="Tanggal Sterilisasi", initial=timezone.localdate,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )
    machine = forms.ModelChoiceField(
        label="Steamer",
        queryset=ProductionMachine.objects.none(),
        widget=forms.Select(attrs={"class": "form-field", "data-sterilization-machine": "true"}),
    )
    duration_hours = AngkaDecimalField(
        label="Durasi Sterilisasi (jam)",
        min_value=Decimal("0.01"),
        max_digits=8,
        decimal_places=2,
        required=False,
        initial=Decimal("8.00"),
        widget=AngkaInput(attrs={"class": "form-field", "placeholder": "8", "inputmode": "decimal"}, preset="takaran"),
        help_text="Default 8 jam. Durasi disimpan sebagai snapshot; mesin berenergi memakai nilai ini untuk menghitung konsumsi.",
    )
    reject_count = AngkaIntegerField(
        label="Baglog reject",
        min_value=0,
        initial=0,
        widget=AngkaInput(attrs={"class": "form-field", "placeholder": "0", "inputmode": "numeric", "data-sterilization-reject": "true"}, preset="int"),
    )

    def __init__(self, *args, tenant=None, queue=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.queue = list(queue)
        self.source_lines = []
        self.source_rows = []
        machine_queryset = ProductionMachine.objects.filter(
            tenant=tenant,
            category=ProductionMachine.Category.STEAMER,
            is_active=True,
            steamer_capacity__gt=0,
        ).order_by("name", "id") if tenant else ProductionMachine.objects.none()
        self.fields["machine"].queryset = machine_queryset
        self.machine_capacities = {
            str(machine.pk): machine.steamer_capacity for machine in machine_queryset
        }
        self.fields["machine"].widget.attrs["data-machine-capacities"] = json.dumps(self.machine_capacities)
        if not self.is_bound:
            first_machine = machine_queryset.first()
            if first_machine:
                self.initial.setdefault("machine", first_machine.pk)
        self._prepare_source_rows()
        self.materials = list(sterilization_materials(tenant).select_related("unit", "balance"))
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
                    choices=[("", "Pilih bahan Sterilisasi…"), *[(str(item.pk), item.name) for item in self.materials]],
                    error_messages={"invalid_choice": validation_message(
                        "rows.unavailable", row=f"Baris {int(index)}", item="bahan", context="fase Sterilisasi",
                    )},
                    widget=forms.Select(attrs={"class": "form-field min-w-0"}),
                )
                self.fields[f"material_qty_{index}"] = AngkaDecimalField(
                    required=False, max_digits=15, decimal_places=4, min_value=Decimal("0.0001"),
                    label="Jumlah bahan",
                    widget=AngkaInput(preset="qty", attrs={"class": "form-field min-w-0", "placeholder": "0"}),
                )

    def _prepare_source_rows(self):
        selected_machine = self.data.get("machine") if self.is_bound else self.initial.get("machine")
        suggested_capacity = self.machine_capacities.get(str(selected_machine), 0)
        remaining_capacity = suggested_capacity
        for item in self.queue:
            logging = item["logging"]
            if self.is_bound:
                selected = self.data.get(f"source_selected_{logging.pk}") in {"1", "on", "true", "yes"}
                quantity = self.data.get(f"source_quantity_{logging.pk}", "")
            else:
                selected = remaining_capacity > 0
                amount = min(item["remaining"], remaining_capacity) if selected else 0
                quantity = str(amount) if amount else ""
                remaining_capacity -= amount
            self.source_rows.append({
                "logging": logging,
                "remaining": item["remaining"],
                "selected": selected,
                "quantity": quantity,
                "source_cost_per_baglog": item.get("source_cost_per_baglog", Decimal("0")),
                "error": "",
            })

    def clean(self):
        cleaned = super().clean()
        machine = cleaned.get("machine")
        if machine and (not self.tenant or machine.tenant_id != self.tenant.pk or not machine.steamer_capacity):
            self.add_error("machine", "Pilih Steamer aktif dengan kapasitas yang sudah diatur.")
        if cleaned.get("duration_hours") is None:
            cleaned["duration_hours"] = Decimal("8.00")
        elif cleaned["duration_hours"] <= 0:
            self.add_error("duration_hours", "Durasi Sterilisasi harus lebih besar dari nol.")

        known_logging_ids = {row["logging"].pk for row in self.source_rows}
        for key in self.data:
            match = re.fullmatch(r"source_selected_(\d+)", key)
            if match and self.data.get(key) in {"1", "on", "true", "yes"} and int(match.group(1)) not in known_logging_ids:
                self.add_error(None, "Lot Logging yang dipilih tidak tersedia atau bukan milik tenant ini.")
                break
        total_loaded = 0
        selected_count = 0
        for row in self.source_rows:
            logging = row["logging"]
            selected = self.data.get(f"source_selected_{logging.pk}") in {"1", "on", "true", "yes"}
            row["selected"] = selected
            if not selected:
                continue
            selected_count += 1
            raw_quantity = self.data.get(f"source_quantity_{logging.pk}", "").strip()
            if not raw_quantity:
                row["error"] = "Isi jumlah untuk lot yang dipilih."
                self.add_error(None, f"{logging.log_number}: {row['error']}")
                continue
            try:
                quantity = AngkaIntegerField(min_value=1).clean(raw_quantity)
            except forms.ValidationError as error:
                row["error"] = " ".join(error.messages)
                self.add_error(None, f"{logging.log_number}: {row['error']}")
                continue
            if quantity > row["remaining"]:
                row["error"] = validation_message(
                    "quantity.exceeds_available", available=row["remaining"], unit="baglog",
                )
                self.add_error(None, f"{logging.log_number}: {row['error']}")
                continue
            row["quantity"] = raw_quantity
            total_loaded += quantity
            self.source_lines.append({"logging_id": logging.pk, "loaded_count": quantity})
        if not selected_count:
            self.add_error(None, "Pilih minimal satu lot Logging untuk run Sterilisasi.")
        elif machine and total_loaded > machine.steamer_capacity:
            self.add_error(None, validation_message(
                "quantity.exceeds_capacity", total=total_loaded,
                equipment="Steamer", capacity=machine.steamer_capacity, unit="baglog",
            ))

        self.material_lines = self.clean_material_rows(
            materials_by_id=self.material_by_id,
            context="fase Sterilisasi",
            item="bahan",
        )
        if self.materials and not self.material_lines:
            self.add_error(None, validation_message("rows.minimum", item="satu bahan", context="untuk pencatatan Sterilisasi"))
        return cleaned
