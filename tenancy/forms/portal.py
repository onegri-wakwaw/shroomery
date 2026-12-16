"""Form Portal Pelanggan: pendaftaran, login, permintaan akses, dan pembelian."""

from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from core.angka import format_angka

from ..domain.portal.accounts import is_staff_user, portal_account_for_user
from ..domain.portal.catalog import MIN_ORDER_KG
from ..domain.portal.payments import validate_payment_proof_file
from ..models import MushroomInvoice
from ..security import LoginThrottleMixin
from .angka import AngkaDecimalField, AngkaInput
from .base import style_fields


def kg_field_name(variety):
    """Nama field kg untuk satu jenis jamur pada form pembelian portal."""
    return f"kg_{variety.pk}"


class PortalRegistrationForm(forms.Form):
    """Pendaftaran akun pelanggan portal (publik)."""

    name = forms.CharField(
        max_length=160, label="Nama pelanggan",
        widget=forms.TextInput(attrs={"autocomplete": "name"}),
    )
    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autocomplete": "email"}),
    )
    phone = forms.CharField(
        max_length=30, required=False, label="Nomor WhatsApp / telepon",
        widget=forms.TextInput(attrs={"autocomplete": "tel"}),
    )
    password1 = forms.CharField(
        label="Kata sandi", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label="Ulangi kata sandi",
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if get_user_model().objects.filter(username__iexact=email).exists():
            raise forms.ValidationError(
                "Email ini sudah terdaftar. Silakan masuk atau gunakan email lain."
            )
        return email

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise forms.ValidationError("Kata sandi dan ulangannya tidak sama.")
        return password2

    def clean_password1(self):
        password = self.cleaned_data.get("password1")
        if password:
            try:
                validate_password(password)
            except ValidationError as error:
                raise forms.ValidationError("; ".join(error.messages)) from error
        return password


class PortalLoginForm(LoginThrottleMixin, AuthenticationForm):
    """Login khusus Portal Pelanggan.

    Akun staf tenant tidak boleh masuk lewat portal, dan akun portal tidak
    boleh masuk ke workspace staf.
    """

    throttle_scope = "portal-login"

    def clean(self):
        cleaned = super().clean()
        user = getattr(self, "user_cache", None)
        if user and is_staff_user(user):
            raise forms.ValidationError(
                "Akun ini adalah akun pengelola Miselium. Gunakan halaman masuk staf."
            )
        if user and portal_account_for_user(user) is None:
            raise forms.ValidationError(
                "Akun ini bukan akun Portal Pelanggan. Gunakan halaman masuk staf."
            )
        return cleaned


class PortalAccessRequestForm(forms.Form):
    """Permintaan akses portal pada satu tenant."""

    tenant = forms.CharField(
        max_length=120, label="Nama atau alamat tenant",
        help_text="Contoh: miselium-farm atau Toko Jamur Sejahtera.",
    )
    note = forms.CharField(
        max_length=240, required=False, label="Catatan untuk tenant",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class PortalPurchaseForm(forms.Form):
    """Pembelian jamur di portal: kg per jenis + cara bayar.

    Field kg dibuat mengikuti katalog stok yang tampil, sehingga pelanggan
    hanya dapat memesan jenis yang memang tersedia. Validasi stok tetap
    diulang di domain saat tagihan terbit.
    """

    def __init__(self, *args, stock_rows=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.stock_rows = list(stock_rows or [])
        self.fields["payment_method"] = forms.ChoiceField(
            label="Cara bayar",
            choices=[
                (
                    MushroomInvoice.PaymentMethod.TRANSFER,
                    "Transfer — unggah bukti setelah tagihan terbit",
                ),
                (MushroomInvoice.PaymentMethod.COD, "Bayar di tempat (COD)"),
            ],
            initial=MushroomInvoice.PaymentMethod.TRANSFER,
            widget=forms.RadioSelect,
        )
        self.fields["note"] = forms.CharField(
            required=False, max_length=240, label="Catatan untuk tenant",
            widget=forms.Textarea(attrs={"rows": 2}),
        )
        for row in self.stock_rows:
            key = kg_field_name(row["variety"])
            self.fields[key] = AngkaDecimalField(
                required=False,
                label=f"Kg {row['variety'].name}",
                max_digits=15,
                decimal_places=4,
                widget=AngkaInput(preset="qty", attrs={"placeholder": "0"}),
            )
        style_fields(self)
        self.fields["payment_method"].widget.attrs["class"] = "accent-brand-600"

    def clean(self):
        cleaned = super().clean()
        quantities = {}
        for row in self.stock_rows:
            key = kg_field_name(row["variety"])
            value = cleaned.get(key)
            if value in (None, ""):
                continue
            value = Decimal(value)
            if value < MIN_ORDER_KG:
                self.add_error(
                    key,
                    f"Pembelian minimum {row['variety'].name} adalah "
                    f"{format_angka(MIN_ORDER_KG)} kg.",
                )
                continue
            if value > Decimal(row["available_kg"]):
                self.add_error(
                    key,
                    f"Stok {row['variety'].name} hanya "
                    f"{format_angka(row['available_kg'])} kg.",
                )
                continue
            if not row["can_order"]:
                self.add_error(key, f"Harga {row['variety'].name} belum diatur tenant.")
                continue
            quantities[row["variety"].pk] = value
        if not quantities and not self.errors:
            raise forms.ValidationError("Pilih minimal satu jenis jamur untuk dibeli.")
        cleaned["quantities"] = quantities
        return cleaned


class PortalPaymentProofForm(forms.Form):
    """Unggah bukti transfer untuk satu tagihan portal.

    Berkas hanya boleh JPG/PNG/PDF maksimal 5 MB; nominal tidak boleh melebihi
    sisa tagihan (diperiksa lagi di domain saat bukti disimpan).
    """

    amount = AngkaDecimalField(
        min_value=Decimal("0.01"), max_digits=19, decimal_places=2,
        label="Nominal transfer (Rp)",
        widget=AngkaInput(preset="uang", attrs={"placeholder": "Contoh: 300.000"}),
    )
    file = forms.FileField(
        label="Berkas bukti transfer",
        help_text="Format JPG, PNG, atau PDF. Maksimal 5 MB.",
    )
    note = forms.CharField(
        required=False, max_length=240, label="Catatan untuk tenant",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        self.fields["file"].widget.attrs["accept"] = ".jpg,.jpeg,.png,.pdf"

    def clean_file(self):
        uploaded = self.cleaned_data["file"]
        error = validate_payment_proof_file(uploaded)
        if error:
            raise forms.ValidationError(error)
        return uploaded


class PortalProofReviewForm(forms.Form):
    """Catatan tenant saat memverifikasi atau menolak bukti transfer."""

    note = forms.CharField(
        required=False, max_length=240, label="Catatan",
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
