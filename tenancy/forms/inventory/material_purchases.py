"""Validasi draft, penerimaan, dan pembayaran pembelian bahan."""

from decimal import Decimal

from django import forms
from django.utils import timezone

from ..angka import AngkaDecimalField, AngkaInput
from ...models import Material, MaterialPurchase, TenantCustomer
from ..validation import clean_complete_row


MAX_PURCHASE_LINES = 20


class MaterialPurchaseForm(forms.Form):
    purchase_date = forms.DateField(
        label="Tanggal pembelian", initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    supplier = forms.ModelChoiceField(label="Pemasok", queryset=TenantCustomer.objects.none(), required=False)
    payment_type = forms.ChoiceField(
        label="Pembayaran",
        choices=(("", "Pilih tunai/kredit"), *MaterialPurchase.PaymentType.choices),
        help_text="Tunai mengurangi kas; kredit dicatat sebagai utang usaha.",
        error_messages={"required": "Pilih tunai atau kredit."},
    )
    extra_cost = AngkaDecimalField(
        label="Biaya tambahan pembelian", min_value=0, required=False,
        max_digits=19, decimal_places=4,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
        help_text="Dialokasikan ke baris bahan menurut proporsi nilai pembelian.",
    )
    note = forms.CharField(label="Catatan", required=False, max_length=240)

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"
        self.tenant = tenant
        self.fields["supplier"].queryset = TenantCustomer.objects.filter(
            tenant=tenant, is_supplier=True, is_active=True,
        ).select_related("customer") if tenant else TenantCustomer.objects.none()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("extra_cost") is not None and cleaned["extra_cost"] < 0:
            self.add_error("extra_cost", "Biaya tambahan tidak boleh negatif.")
        cleaned["extra_cost"] = cleaned.get("extra_cost") or Decimal("0")
        return cleaned


class MaterialPurchaseLineForm(forms.Form):
    material = forms.ModelChoiceField(label="Material", queryset=Material.objects.none(), required=False)
    quantity = AngkaDecimalField(
        label="Jumlah diterima", required=False, min_value=Decimal("0.0001"), max_digits=15,
        decimal_places=4,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="qty"),
    )
    unit_cost = AngkaDecimalField(
        label="Harga aktual / satuan", required=False, min_value=0, max_digits=19, decimal_places=4,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"
        self.fields["material"].queryset = Material.objects.filter(
            tenant=tenant, is_active=True,
        ).select_related("unit") if tenant else Material.objects.none()

    def clean(self):
        cleaned = super().clean()
        for field_name in ("quantity", "unit_cost"):
            value = cleaned.get(field_name)
            if value is not None and ((field_name == "quantity" and value <= 0) or (field_name == "unit_cost" and value < 0)):
                self.add_error(field_name, "Nilai harus sesuai batas yang ditentukan.")
        clean_complete_row(
            self, ("material", "quantity", "unit_cost"),
            fields_label="material, jumlah, dan harga",
        )
        return cleaned

class MaterialPurchasePaymentForm(forms.Form):
    purchase = forms.ModelChoiceField(
        label="Pembelian kredit", queryset=MaterialPurchase.objects.none(),
        error_messages={"required": "Pilih pembelian kredit yang akan dibayar."},
    )
    payment_date = forms.DateField(
        label="Tanggal bayar", initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    amount = AngkaDecimalField(
        label="Jumlah dibayar", min_value=Decimal("0.01"), max_digits=19,
        decimal_places=2,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )
    reference = forms.CharField(
        label="Referensi pembayaran", required=False, max_length=80,
        widget=forms.TextInput(attrs={"placeholder": "Nomor bukti / transfer"}),
    )
    note = forms.CharField(label="Catatan", required=False, max_length=240)

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"
        self.tenant = tenant
        self.fields["purchase"].queryset = MaterialPurchase.objects.filter(
            tenant=tenant,
            status=MaterialPurchase.Status.RECEIVED,
            payment_type=MaterialPurchase.PaymentType.CREDIT,
        ).select_related("supplier__customer") if tenant else MaterialPurchase.objects.none()

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("Jumlah pembayaran harus lebih dari nol.")
        return amount
