"""Form Portal Pelanggan: pendaftaran, login, dan permintaan akses tenant."""

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from ..domain.portal.accounts import is_staff_user, portal_account_for_user
from ..security import LoginThrottleMixin
from .base import style_fields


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
