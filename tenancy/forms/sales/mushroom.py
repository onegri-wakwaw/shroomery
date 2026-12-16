"""Validasi harga jual, tagihan, pembayaran, dan write-off jamur segar."""
from decimal import Decimal

from django import forms
from django.forms import BaseFormSet, formset_factory

from ..angka import AngkaDecimalField, AngkaInput, AngkaIntegerField
from ..validation import require_rows, validation_message
from ...domain.sales.mushroom_sales import mushroom_stock_rows
from ...models import InoculationAllocation, MushroomInvoice, TenantCustomer, Variety


def _lot_label(allocation, stock_rows):
    """Label dropdown lot: jenis, nomor lot, dan saldo jamur tersedia."""
    for row in stock_rows:
        if row["allocation"].pk == allocation.pk:
            return (
                f"{allocation.variety.name} · lot {allocation.lot_number or allocation.pk} "
                f"(tersedia {row['available_kg']} kg)"
            )
    return f"{allocation.variety.name} · lot {allocation.lot_number or allocation.pk}"


class MushroomPriceForm(forms.Form):
    variety = forms.ModelChoiceField(queryset=Variety.objects.none(), label="Jenis jamur")
    customer = forms.ModelChoiceField(
        queryset=TenantCustomer.objects.none(), required=False,
        label="Pelanggan khusus", empty_label="Harga dasar tenant",
    )
    price_per_kg = AngkaDecimalField(
        min_value=Decimal("0"), max_digits=15, decimal_places=2,
        label="Harga per kg (Rp)",
        widget=AngkaInput(preset="uang", attrs={"placeholder": "Contoh: 25.000"}),
    )
    effective_from = forms.DateField(
        label="Berlaku mulai",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variety"].queryset = Variety.objects.filter(
            tenant=tenant, is_active=True,
        ).order_by("name")
        self.fields["customer"].queryset = TenantCustomer.objects.filter(
            tenant=tenant, is_active=True, is_buyer=True,
        ).select_related("customer")
        self.fields["customer"].label_from_instance = lambda link: link.customer.name
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class MushroomInvoiceForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=TenantCustomer.objects.none(), label="Pelanggan")
    invoice_date = forms.DateField(
        label="Tanggal tagihan",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )
    note = forms.CharField(
        label="Catatan", required=False, max_length=240,
        widget=forms.TextInput(attrs={"class": "form-field", "placeholder": "Contoh: pengiriman pagi"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = TenantCustomer.objects.filter(
            tenant=tenant, is_active=True, is_buyer=True,
        ).select_related("customer")
        self.fields["customer"].label_from_instance = lambda link: link.customer.name
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class MushroomInvoiceLineForm(forms.Form):
    allocation = forms.ModelChoiceField(
        queryset=InoculationAllocation.objects.none(), label="Lot jamur",
    )
    quantity_kg = AngkaDecimalField(
        min_value=Decimal("0.0001"), max_digits=15, decimal_places=4,
        label="Kg terjual",
        widget=AngkaInput(preset="qty", attrs={"placeholder": "Contoh: 12,5"}),
    )
    unit_price = AngkaDecimalField(
        min_value=Decimal("0"), max_digits=15, decimal_places=2, required=False,
        label="Harga per kg (Rp, opsional)",
        help_text="Kosongkan untuk memakai harga daftar yang berlaku.",
        widget=AngkaInput(preset="uang", attrs={"placeholder": "Harga daftar"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.stock_rows = mushroom_stock_rows(tenant)
        self.fields["allocation"].queryset = InoculationAllocation.objects.filter(
            run__tenant=tenant, pk__in=[row["allocation"].pk for row in self.stock_rows],
        ).select_related("variety", "run")
        self.fields["allocation"].label_from_instance = (
            lambda allocation: _lot_label(allocation, self.stock_rows)
        )
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class BaseMushroomInvoiceLineFormSet(BaseFormSet):
    """Cegah lot yang sama masuk dua kali dan pastikan ada minimal satu baris."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        allocations = []
        seen = set()
        for form in self.forms:
            if not form.cleaned_data:
                continue
            allocation = form.cleaned_data.get("allocation")
            if allocation is None:
                continue
            if allocation.pk in seen:
                raise forms.ValidationError(validation_message(
                    "rows.duplicate_in_context", item="lot",
                    name=allocation.lot_number or str(allocation.pk), context="dalam tagihan",
                ))
            seen.add(allocation.pk)
            allocations.append(allocation)
        require_rows(
            allocations, item="lot jamur dan jumlah kg",
            context="dalam tagihan",
        )


MushroomInvoiceLineFormSet = formset_factory(
    MushroomInvoiceLineForm, formset=BaseMushroomInvoiceLineFormSet,
    extra=2, max_num=10, validate_max=True, absolute_max=11,
)


class MushroomPaymentForm(forms.Form):
    payment_date = forms.DateField(
        label="Tanggal pembayaran",
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}),
    )
    amount = AngkaDecimalField(
        min_value=Decimal("0.01"), max_digits=19, decimal_places=2,
        label="Jumlah pembayaran (Rp)",
        widget=AngkaInput(preset="uang", attrs={"placeholder": "Contoh: 500.000"}),
    )
    reference = forms.CharField(label="Referensi", required=False, max_length=100)
    note = forms.CharField(label="Catatan", required=False, max_length=240)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class MushroomInvoiceChoiceForm(forms.Form):
    invoice = forms.ModelChoiceField(queryset=MushroomInvoice.objects.none(), label="Tagihan")

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["invoice"].queryset = MushroomInvoice.objects.filter(
            tenant=tenant,
        ).select_related("customer__customer").order_by("-invoice_date", "-id")
        self.fields["invoice"].label_from_instance = lambda invoice: (
            f"{invoice.invoice_number} · {invoice.customer.customer.name}"
        )
        self.fields["invoice"].widget.attrs["class"] = "form-field"


class MushroomSpoilageForm(forms.Form):
    allocation = forms.ModelChoiceField(queryset=InoculationAllocation.objects.none(), label="Lot jamur")
    quantity_kg = AngkaDecimalField(
        min_value=Decimal("0.0001"), max_digits=15, decimal_places=4,
        label="Kg busuk",
        widget=AngkaInput(preset="qty", attrs={"placeholder": "Contoh: 3"}),
    )
    note = forms.CharField(label="Catatan", required=False, max_length=240)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.stock_rows = mushroom_stock_rows(tenant)
        self.fields["allocation"].queryset = InoculationAllocation.objects.filter(
            run__tenant=tenant, pk__in=[row["allocation"].pk for row in self.stock_rows],
        ).select_related("variety", "run")
        self.fields["allocation"].label_from_instance = (
            lambda allocation: _lot_label(allocation, self.stock_rows)
        )
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class MushroomBaglogRetirementForm(forms.Form):
    allocation = forms.ModelChoiceField(queryset=InoculationAllocation.objects.none(), label="Lot baglog")
    rack = forms.ModelChoiceField(queryset=None, label="Rak Kumbung")
    quantity_baglog = AngkaIntegerField(
        min_value=1, label="Jumlah baglog diafkir",
        widget=AngkaInput(preset="int", attrs={"placeholder": "Contoh: 100"}),
    )
    note = forms.CharField(label="Catatan", required=False, max_length=240)

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        from ...models import BaglogRack

        self.fields["allocation"].queryset = InoculationAllocation.objects.filter(
            run__tenant=tenant,
        ).select_related("variety", "run").order_by("run__process_date", "id")
        self.fields["allocation"].label_from_instance = lambda allocation: (
            f"{allocation.variety.name} · lot {allocation.lot_number or allocation.pk}"
        )
        self.fields["rack"].queryset = BaglogRack.objects.filter(
            tenant=tenant, is_active=True, location__kind="kumbung",
        ).select_related("location").order_by("code", "name")
        self.fields["rack"].label_from_instance = lambda rack: (
            f"{rack.code or rack.name} · {rack.location.name}"
        )
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")
