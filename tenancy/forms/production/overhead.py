"""Form input overhead produksi bulanan (pool baglog dan fruiting)."""

from decimal import Decimal

from django import forms

from ..angka import AngkaDecimalField, AngkaInput
from ...models import ProductionOverheadItem, ProductionOverheadPeriod

Scope = ProductionOverheadPeriod.Scope

# Isi pool per scope mengikuti DESAIN-BIAYA-PRODUKSI §11 (baglog) dan §12.1
# (fruiting): fruiting_material/rent/utilities/labor/other.
BAGLOG_CATEGORY_CODES = ("rent", "utilities", "depreciation", "labor", "admin", "other")
FRUITING_CATEGORY_CODES = ("fruiting_material", "rent", "utilities", "labor", "other")


class ProductionOverheadItemForm(forms.ModelForm):
    period = forms.DateField(
        label="Bulan",
        input_formats=["%Y-%m"],
        widget=forms.DateInput(format="%Y-%m", attrs={"type": "month"}),
    )
    amount = AngkaDecimalField(
        label="Jumlah (Rp)",
        min_value=Decimal("0.01"),
        max_digits=19,
        decimal_places=4,
        required=True,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )

    class Meta:
        model = ProductionOverheadItem
        fields = ["category", "description", "amount"]
        labels = {
            "category": "Kategori",
            "description": "Keterangan",
        }
        widgets = {
            "description": forms.TextInput(attrs={"placeholder": "Contoh: sewa kumbung Desember"}),
        }

    def __init__(self, *args, tenant=None, scope=Scope.BAGLOG, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.scope = scope
        if self.instance and self.instance.pk and not self.is_bound:
            self.initial["period"] = self.instance.period.period
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")
        self.fields["amount"].widget.attrs["data-angka"] = "rupiah"
        allowed = FRUITING_CATEGORY_CODES if scope == Scope.FRUITING else BAGLOG_CATEGORY_CODES
        self.fields["category"].choices = [
            choice for choice in self.fields["category"].choices
            if str(choice[0]) in allowed
        ]
        self.fields["period"].help_text = "Pilih bulan biaya; data disimpan sebagai periode bulanan."
        if scope == Scope.FRUITING:
            self.fields["category"].help_text = "Pool fruiting: bahan fruiting, sewa kumbung, energi pompa/sprayer, dan tenaga kerja fruiting."
        else:
            self.fields["category"].help_text = "Jangan masukkan listrik mesin karena sudah dihitung pada run produksi."
        self.fields["description"].help_text = "Tuliskan dasar biaya agar mudah diaudit."

    def clean_period(self):
        period = self.cleaned_data["period"]
        return period.replace(day=1)

    def clean_description(self):
        description = self.cleaned_data["description"].strip()
        if not description:
            raise forms.ValidationError("Keterangan wajib diisi.")
        return description

    def clean(self):
        cleaned = super().clean()
        period = cleaned.get("period")
        if period and self.tenant:
            existing = ProductionOverheadPeriod.objects.filter(
                tenant=self.tenant, period=period, scope=self.scope,
            ).first()
            if existing and existing.status == ProductionOverheadPeriod.Status.FINAL:
                self.add_error("period", "Periode ini sudah final dan tidak dapat diubah.")
        return cleaned
