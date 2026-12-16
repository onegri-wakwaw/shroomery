"""Validasi pesanan, pemenuhan, tagihan, dan harga jual baglog."""
from django import forms
from django.forms import BaseFormSet, formset_factory

from ..angka import AngkaInput, AngkaIntegerField
from ...models import BaglogInvoice, BaglogOrder, BaglogOrderLine, BaglogSalePrice, TenantCustomer, Variety
from ..validation import clean_complete_row, clean_unique_formset


class BaglogOrderForm(forms.Form):
    customer = forms.ModelChoiceField(queryset=TenantCustomer.objects.none(), label="Pelanggan")
    order_date = forms.DateField(label="Tanggal pesanan", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}))
    note = forms.CharField(label="Catatan", required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 2, "class": "form-field"}))

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].queryset = TenantCustomer.objects.filter(tenant=tenant, is_active=True, is_buyer=True).select_related("customer")
        self.fields["customer"].label_from_instance = lambda link: link.customer.name
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class BaglogOrderLineForm(forms.Form):
    variety = forms.ModelChoiceField(queryset=Variety.objects.none(), label="Jenis jamur", required=False)
    quantity = AngkaIntegerField(min_value=1, label="Jumlah baglog", required=False, widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "Contoh: 100"}))

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variety"].queryset = Variety.objects.filter(tenant=tenant, is_active=True).order_by("name")
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"

    def clean(self):
        cleaned = super().clean()
        clean_complete_row(
            self, ("variety", "quantity"), fields_label="jenis jamur dan jumlah",
        )
        return cleaned


class BaseBaglogOrderLineFormSet(BaseFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        clean_unique_formset(
            self, field_name="variety", item_label="Jenis jamur", context="dalam pesanan",
            minimum_item="satu jenis jamur dan jumlah baglog", minimum_context="dalam pesanan",
        )


BaglogOrderLineFormSet = formset_factory(
    BaglogOrderLineForm, formset=BaseBaglogOrderLineFormSet,
    extra=3, max_num=10, validate_max=True, absolute_max=11,
)


class BaglogPriceForm(forms.Form):
    variety = forms.ModelChoiceField(queryset=Variety.objects.none(), label="Jenis jamur")
    customer = forms.ModelChoiceField(queryset=TenantCustomer.objects.none(), required=False, label="Pelanggan khusus", empty_label="Harga dasar tenant")
    price_per_baglog = AngkaIntegerField(min_value=0, label="Harga per baglog (Rp)", widget=AngkaInput(preset="rupiah", attrs={"placeholder": "Contoh: 2.500"}))
    effective_from = forms.DateField(label="Berlaku mulai", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}))

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variety"].queryset = Variety.objects.filter(tenant=tenant, is_active=True).order_by("name")
        self.fields["customer"].queryset = TenantCustomer.objects.filter(tenant=tenant, is_active=True, is_buyer=True).select_related("customer")
        self.fields["customer"].label_from_instance = lambda link: link.customer.name
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class BaglogPaymentForm(forms.Form):
    payment_date = forms.DateField(label="Tanggal pembayaran", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-field"}))
    amount = AngkaIntegerField(min_value=1, label="Jumlah pembayaran (Rp)", widget=AngkaInput(preset="rupiah", attrs={"placeholder": "Contoh: 100.000"}))
    reference = forms.CharField(label="Referensi", required=False, max_length=100)
    note = forms.CharField(label="Catatan", required=False, max_length=240)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")


class BaglogFulfillmentForm(forms.Form):
    def __init__(self, *args, order, **kwargs):
        super().__init__(*args, **kwargs)
        for line in order.lines.select_related("variety").order_by("id"):
            fulfilled = sum(line.invoice_lines.values_list("quantity", flat=True))
            remaining = max(line.quantity - fulfilled, 0)
            self.fields[f"quantity_{line.pk}"] = AngkaIntegerField(
                min_value=0, required=False, initial=0,
                label=f"{line.variety.name} · sisa pesanan {remaining}",
                widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "0"}),
            )
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"


class BaglogOrderDecisionForm(forms.Form):
    order_id = forms.IntegerField(widget=forms.HiddenInput)


class BaglogInvoiceChoiceForm(forms.Form):
    invoice = forms.ModelChoiceField(queryset=BaglogInvoice.objects.none(), label="Tagihan")

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["invoice"].queryset = BaglogInvoice.objects.filter(tenant=tenant).select_related("order__customer__customer").order_by("-invoice_date", "-id")
        self.fields["invoice"].label_from_instance = lambda invoice: f"{invoice.invoice_number} · {invoice.order.customer.customer.name}"
        self.fields["invoice"].widget.attrs["class"] = "form-field"
