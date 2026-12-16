"""Form pencatatan panen jamur segar dari rak kumbung."""

from decimal import Decimal

from django import forms
from django.utils import timezone

from ..angka import AngkaDecimalField, AngkaInput, AngkaIntegerField
from ...domain.production.harvest import kumbung_lot_options


class HarvestForm(forms.Form):
    """Panen per (lot, rak Kumbung); afkir baglog dan harga bersifat opsional."""

    pair = forms.CharField(
        label="Lot dan rak Kumbung",
        error_messages={"required": "Pilih lot dan rak Kumbung."},
        widget=forms.Select(),
    )
    harvest_date = forms.DateField(
        label="Tanggal panen",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    quantity_kg = AngkaDecimalField(
        label="Kg panen",
        min_value=Decimal("0.0001"),
        max_digits=15,
        decimal_places=4,
        required=True,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="qty"),
    )
    baglogs_retired = AngkaIntegerField(
        label="Baglog diafkir",
        min_value=0,
        required=False,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="int"),
    )
    price_per_kg = AngkaDecimalField(
        label="Harga jual per kg (opsional)",
        min_value=Decimal("0"),
        max_digits=15,
        decimal_places=2,
        required=False,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="uang"),
    )
    note = forms.CharField(
        label="Catatan",
        max_length=240,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Contoh: panen pertama flush 1"}),
    )

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        options = kumbung_lot_options(tenant) if tenant is not None else []
        self.pair_choices = [
            (
                f"{option['rack_id']}:{option['allocation_id']}",
                f"{option['rack_label']} · {option['lot_label']} (saldo {option['balance']})",
            )
            for option in options
        ]
        self.fields["pair"].widget.choices = [
            ("", "— Pilih lot dan rak Kumbung —"),
            *self.pair_choices,
        ]
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")
        if not self.is_bound:
            self.fields["harvest_date"].initial = timezone.localdate()
        self.fields["harvest_date"].widget.attrs["max"] = timezone.localdate().isoformat()
        self.fields["pair"].help_text = "Hanya rak Kumbung dengan saldo baglog yang tampil."
        self.fields["baglogs_retired"].help_text = "Isi 0 bila baglog masih produktif dan belum diafkir."
        self.fields["price_per_kg"].help_text = "Snapshot harga untuk laporan margin; boleh kosong."

    def clean_harvest_date(self):
        value = self.cleaned_data["harvest_date"]
        if value > timezone.localdate():
            raise forms.ValidationError("Tanggal panen tidak boleh masa depan.")
        return value

    def clean_baglogs_retired(self):
        return self.cleaned_data.get("baglogs_retired") or 0

    def clean_pair(self):
        if not self.pair_choices:
            raise forms.ValidationError(
                "Belum ada stok baglog di rak Kumbung. Pindahkan baglog ke Kumbung terlebih dahulu."
            )
        pair = self.cleaned_data["pair"]
        valid = {value for value, _ in self.pair_choices}
        if pair not in valid:
            raise forms.ValidationError("Pilih lot dan rak Kumbung yang tersedia.")
        rack_id, allocation_id = pair.split(":", 1)
        return {"rack_id": int(rack_id), "allocation_id": int(allocation_id)}
