"""Form tenant-scoped pengelolaan lokasi/rak dan perpindahan baglog."""
from django import forms
from django.forms import BaseFormSet, formset_factory

from ..angka import AngkaInput, AngkaIntegerField
from ...models import BaglogLocation, BaglogRack, InoculationAllocation
from ..validation import ContextualValidationMixin, validation_message


class BaglogLocationForm(forms.Form):
    name = forms.CharField(max_length=100, label="Nama ruang")
    kind = forms.ChoiceField(choices=BaglogLocation.Kind.choices, label="Jenis ruang")

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"
        self.fields["kind"].widget.attrs["data-rack-kind"] = "true"
        self.fields["name"].widget.attrs["data-rack-location-name"] = "true"

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if BaglogLocation.objects.filter(tenant=self.tenant, name__iexact=name).exists():
            raise forms.ValidationError("Nama ruang sudah digunakan pada tenant ini.")
        return name


class BaglogRackEntryForm(forms.Form):
    capacity = AngkaIntegerField(
        min_value=1, label="Kapasitas baglog",
        widget=AngkaInput(preset="int", attrs={"min": "1", "inputmode": "numeric", "placeholder": "Contoh: 500"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"


class BaseBaglogRackEntryFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        self.entries = []
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            capacity = form.cleaned_data.get("capacity")
            if capacity is None:
                form.add_error("capacity", "Kapasitas wajib diisi untuk rak baru.")
                continue
            self.entries.append(form.cleaned_data)
        if self.location_kind == BaglogLocation.Kind.KUMBUNG and not self.entries:
            raise forms.ValidationError("Kumbung harus memiliki setidaknya satu rak dengan kapasitas.")

    def __init__(self, *args, location_kind=None, **kwargs):
        self.location_kind = location_kind
        self.entries = []
        super().__init__(*args, **kwargs)


BaglogRackEntryFormSet = formset_factory(
    BaglogRackEntryForm, formset=BaseBaglogRackEntryFormSet,
    extra=1, can_delete=True, max_num=30, validate_max=True, absolute_max=31,
)


class BaglogAllocationSelect(forms.Select):
    def __init__(self, *args, available_by_allocation=None, **kwargs):
        self.available_by_allocation = available_by_allocation or {}
        super().__init__(*args, **kwargs)

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        allocation_id = str(option["value"])
        if allocation_id.isdigit():
            option["attrs"]["data-available"] = str(self.available_by_allocation.get(int(allocation_id), 0))
        return option


class BaglogMoveForm(ContextualValidationMixin, forms.Form):
    process_date = forms.DateField(
        label="Tanggal", required=True,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )
    allocation = forms.ModelChoiceField(
        queryset=InoculationAllocation.objects.none(), label="Lot baglog",
        widget=BaglogAllocationSelect(attrs={"class": "form-field", "data-incubation-allocation": "true"}),
    )
    quantity = AngkaIntegerField(
        min_value=1, label="Jumlah baglog",
        widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "0", "readonly": True, "data-transfer-quantity": "true"}),
    )
    reject_count = AngkaIntegerField(
        min_value=0, initial=0, label="Baglog rusak",
        widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "0"}),
    )
    target_rack = forms.ModelChoiceField(queryset=BaglogRack.objects.none(), label="Rak tujuan")

    def __init__(self, *args, tenant, allocations=None, available_by_allocation=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.available_by_allocation = available_by_allocation or {}
        allocation_queryset = InoculationAllocation.objects.filter(run__tenant=tenant).select_related("variety", "run")
        if allocations is not None:
            allocation_queryset = allocation_queryset.filter(pk__in=[row.pk for row in allocations])
        self.fields["allocation"].queryset = allocation_queryset.order_by("-run__process_date", "-id")
        self.fields["allocation"].widget.available_by_allocation = self.available_by_allocation
        self.fields["allocation"].label_from_instance = lambda row: (
            f"{row.lot_number} · {row.variety.name} · "
            f"{self.available_by_allocation.get(row.pk, 0)} belum ditempatkan"
        )
        self.fields["target_rack"].queryset = BaglogRack.objects.filter(
            tenant=tenant, is_active=True, location__kind=BaglogLocation.Kind.INCUBATION,
            location__is_active=True,
        ).select_related("location")
        from ...domain.inventory.baglog import baglog_stock_rows
        rack_summary = {}
        for row in baglog_stock_rows(tenant):
            if row["rack"]:
                rack_summary.setdefault(row["rack"].pk, {"quantity": 0, "varieties": set()})
                rack_summary[row["rack"].pk]["quantity"] += row["quantity"]
                rack_summary[row["rack"].pk]["varieties"].add(row["allocation"].variety.name)
        self.fields["target_rack"].label_from_instance = lambda rack: (
            f"{rack.code or rack.name} - {rack.location.name} - "
            f"{rack_summary.get(rack.pk, {}).get('quantity', 0)} baglog - "
            f"{', '.join(sorted(rack_summary.get(rack.pk, {}).get('varieties', set()))) or 'Kosong'}"
        )
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"

    def clean(self):
        cleaned = super().clean()
        allocation = cleaned.get("allocation")
        quantity = cleaned.get("quantity")
        reject_count = cleaned.get("reject_count")
        if allocation and quantity is not None:
            available = self.available_by_allocation.get(allocation.pk, 0)
            if quantity > available:
                self.add_error("quantity", validation_message(
                    "quantity.exceeds_available", available=available, unit="baglog yang belum ditempatkan",
                ))
        if quantity is not None and reject_count is not None and reject_count >= quantity:
            self.add_error("reject_count", "Jumlah reject harus lebih kecil dari jumlah baglog yang diperiksa.")
        return cleaned


class BaglogMoveToKumbungForm(forms.Form):
    allocation = forms.ModelChoiceField(queryset=InoculationAllocation.objects.none(), label="Lot baglog")
    target_rack = forms.ModelChoiceField(queryset=BaglogRack.objects.none(), label="Rak tujuan di kumbung")
    good_count = AngkaIntegerField(
        min_value=1, label="Baglog baik yang dipindahkan",
        widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "Contoh: 500"}),
    )
    reject_count = AngkaIntegerField(
        min_value=0, initial=0, label="Baglog reject saat transfer",
        widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "0"}),
    )

    def __init__(self, *args, tenant, source_rack, allocations, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.source_rack = source_rack
        self.fields["allocation"].queryset = InoculationAllocation.objects.filter(
            pk__in=[row["allocation"].pk for row in allocations], run__tenant=tenant,
        ).select_related("variety", "run")
        self.fields["allocation"].label_from_instance = lambda row: f"{row.lot_number} · {row.variety.name}"
        self.fields["target_rack"].queryset = BaglogRack.objects.filter(
            tenant=tenant, is_active=True, location__kind=BaglogLocation.Kind.KUMBUNG,
            location__is_active=True,
        ).select_related("location")
        self.fields["target_rack"].label_from_instance = lambda row: f"{row.code or row.name} · {row.location.name}"
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"

    def clean(self):
        cleaned = super().clean()
        target_rack = cleaned.get("target_rack")
        if target_rack and target_rack.location_id == self.source_rack.location_id:
            self.add_error("target_rack", "Pilih rak tujuan di Kumbung.")
        return cleaned
