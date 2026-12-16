"""Form akun, tenant, katalog, material, dan konfigurasi produksi."""

from decimal import Decimal

from django import forms
from django.db import transaction
from django.forms import BaseFormSet, formset_factory
from django.utils.text import slugify
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, PasswordResetForm, SetPasswordForm, UserCreationForm
from django.utils.text import slugify
from ..models import Customer, Feature, Material, MaterialMovement, MaterialPhase, MaterialUse, Membership, Plan, Tenant, TenantCustomer, UnitOfMeasure, Variety
from ..security import LoginThrottleMixin, has_pending_email_verification
from .angka import AngkaDecimalField, AngkaInput, AngkaIntegerField


def style_fields(form):
    for field in form.fields.values():
        input_type = getattr(field.widget, "input_type", "")
        field.widget.attrs["class"] = "h-4 w-4 accent-brand-600" if input_type == "checkbox" else "form-field"


class TenantForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ["name", "slug", "email", "phone", "address"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class TenantLoginForm(LoginThrottleMixin, AuthenticationForm):
    throttle_scope = "login"

    def clean(self):
        cleaned = super().clean()
        user = getattr(self, "user_cache", None)
        if user and has_pending_email_verification(user):
            raise forms.ValidationError("Verifikasi email pemilik terlebih dahulu sebelum masuk ke workspace.")
        if user and self._is_portal_only_account(user):
            raise forms.ValidationError(
                "Akun ini adalah akun Portal Pelanggan. Masuk melalui portal pelanggan."
            )
        return cleaned

    @staticmethod
    def _is_portal_only_account(user):
        """Akun portal tanpa keanggotaan tenant tidak boleh masuk ke workspace."""
        from ..domain.portal.accounts import is_staff_user, portal_account_for_user

        if is_staff_user(user):
            return False
        return portal_account_for_user(user) is not None


class TenantPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class TenantSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class TenantPasswordResetForm(PasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class RegistrationForm(UserCreationForm):
    tenant_name = forms.CharField(max_length=120, label="Nama usaha / tenant")
    tenant_slug = forms.SlugField(max_length=50, required=False, label="Alamat tenant", help_text="Boleh dikosongkan; akan dibuat dari nama usaha.")
    email = forms.EmailField(label="Email pemilik")
    phone = forms.CharField(max_length=30, required=False, label="Nomor telepon")
    address = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False, label="Alamat usaha")

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Email ini sudah terdaftar. Silakan masuk atau gunakan email lain.")
        return email

    def clean_tenant_slug(self):
        slug = self.cleaned_data.get("tenant_slug") or slugify(self.cleaned_data.get("tenant_name", ""))
        if not slug:
            raise forms.ValidationError("Nama tenant tidak dapat digunakan sebagai alamat tenant.")
        if Tenant.objects.filter(slug=slug).exists():
            raise forms.ValidationError("Alamat tenant sudah digunakan. Pilih nama/alamat lain.")
        return slug


class TenantReviewForm(forms.Form):
    status = forms.ChoiceField(choices=[(Tenant.Status.ACTIVE, "Setujui dan aktifkan"), (Tenant.Status.SUSPENDED, "Tangguhkan"), (Tenant.Status.REJECTED, "Tolak registrasi"), (Tenant.Status.ARCHIVED, "Arsipkan")], label="Keputusan")
    plan = forms.ModelChoiceField(queryset=Plan.objects.none(), required=False, label="Paket langganan")
    review_note = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False, label="Catatan untuk registrant")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        self.fields["plan"].queryset = Plan.objects.filter(is_active=True)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("status") == Tenant.Status.ACTIVE and not cleaned.get("plan"):
            self.add_error("plan", "Pilih paket saat menyetujui tenant.")
        return cleaned


class TenantPurgeForm(forms.Form):
    confirm_name = forms.CharField(
        label="Ketik nama tenant untuk konfirmasi",
        max_length=120,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args, tenant=None, **kwargs):
        self.tenant = tenant
        super().__init__(*args, **kwargs)
        style_fields(self)

    def clean_confirm_name(self):
        value = self.cleaned_data["confirm_name"].strip()
        if self.tenant is None or value != self.tenant.name:
            raise forms.ValidationError("Nama tenant tidak cocok. Ketik persis seperti yang tertera.")
        return value


class MemberCreateForm(UserCreationForm):
    email = forms.EmailField(label="Email")
    role = forms.ChoiceField(choices=Membership.Role.choices, label="Hak akses")

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)


class FeatureForm(forms.ModelForm):
    sort_order = AngkaIntegerField(
        label="Urutan", min_value=0, initial=0,
        widget=AngkaInput(preset="int"),
    )

    class Meta:
        model = Feature
        fields = ["code", "name", "description", "parent", "is_core", "is_addon", "is_active", "sort_order"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        if self.instance.pk:
            self.fields["parent"].queryset = Feature.objects.exclude(pk=self.instance.pk)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("is_core") and cleaned.get("is_addon"):
            raise forms.ValidationError("Fitur inti tidak dapat sekaligus dijual sebagai add-on.")
        parent = cleaned.get("parent")
        ancestor = parent
        while ancestor:
            if self.instance.pk and ancestor.pk == self.instance.pk:
                self.add_error("parent", "Relasi induk tidak boleh membentuk siklus.")
                break
            ancestor = ancestor.parent
        return cleaned


class PlanForm(forms.ModelForm):
    max_users = AngkaIntegerField(
        label="Batas pengguna", min_value=0, initial=5,
        widget=AngkaInput(preset="int"),
    )
    sort_order = AngkaIntegerField(
        label="Urutan", min_value=0, initial=0,
        widget=AngkaInput(preset="int"),
    )
    monthly_price = AngkaDecimalField(
        label="Harga bulanan", min_value=0, max_digits=15, decimal_places=2, initial=0,
        widget=AngkaInput(preset="rupiah"),
    )
    yearly_price = AngkaDecimalField(
        label="Harga tahunan", min_value=0, max_digits=15, decimal_places=2, initial=0,
        widget=AngkaInput(preset="rupiah"),
    )
    features = forms.ModelMultipleChoiceField(queryset=Feature.objects.none(), required=False, label="Modul dan subfitur", widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Plan
        fields = ["code", "name", "description", "monthly_price", "yearly_price", "max_users", "is_active", "sort_order"]
        widgets = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        self.fields["features"].queryset = Feature.objects.filter(is_active=True)
        if self.instance.pk:
            self.fields["features"].initial = self.instance.features.all()

    def grouped_features(self):
        """Kelompokkan pilihan fitur per modul induk untuk modal paket."""
        widgets = {str(widget.data["value"]): widget for widget in self["features"]}
        features = list(self.fields["features"].queryset.select_related("parent").order_by("sort_order", "name"))
        by_id = {str(feature.pk): feature for feature in features}
        children = {}
        modules = []
        for feature in features:
            if feature.parent_id and str(feature.parent_id) in by_id:
                children.setdefault(str(feature.parent_id), []).append(feature)
            else:
                modules.append(feature)
        return [
            {
                "module": module,
                "features": [
                    {"feature": item, "widget": widgets[str(item.pk)]}
                    for item in [module, *children.get(str(module.pk), [])]
                ],
            }
            for module in modules
        ]

    def save(self, commit=True):
        plan = super().save(commit=commit)
        if commit:
            self.save_features(plan)
        return plan

    def save_features(self, plan):
        selected = self.cleaned_data["features"]
        plan.planfeature_set.exclude(feature__in=selected).delete()
        from ..models import PlanFeature
        for feature in selected:
            PlanFeature.objects.get_or_create(plan=plan, feature=feature)


class SeedProductionSettingsForm(forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ["seed_sourcing"]
        labels = {"seed_sourcing": "Cara memperoleh bibit"}
        help_texts = {
            "seed_sourcing": "Pilihan ini mengatur alur usaha, bukan mengaktifkan atau menonaktifkan modul paket.",
        }
        widgets = {"seed_sourcing": forms.RadioSelect}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        self.tenant = tenant
        from ..services import feature_enabled
        self.seed_module_available = bool(tenant and feature_enabled(tenant, "seed-production"))
        if not self.seed_module_available:
            self.fields["seed_sourcing"].choices = [
                (Tenant.SeedSourcing.PURCHASED, Tenant.SeedSourcing.PURCHASED.label),
            ]

    def clean_seed_sourcing(self):
        sourcing = self.cleaned_data["seed_sourcing"]
        if sourcing in [Tenant.SeedSourcing.OWN, Tenant.SeedSourcing.BOTH] and not self.seed_module_available:
            raise forms.ValidationError(
                "Produksi bibit sendiri belum tersedia dalam paket tenant. Pilih paket yang mencakup Produksi Bibit untuk menggunakan alur tersebut."
            )
        return sourcing


class ProductionSetupForm(forms.Form):
    seed_sourcing = forms.ChoiceField(
        label="Cara memperoleh bibit",
        choices=Tenant.SeedSourcing.choices,
        widget=forms.RadioSelect,
    )

    def __init__(self, *args, seed_module_available, **kwargs):
        super().__init__(*args, **kwargs)
        self.seed_module_available = seed_module_available
        if not seed_module_available:
            self.fields["seed_sourcing"].choices = [
                (Tenant.SeedSourcing.PURCHASED, Tenant.SeedSourcing.PURCHASED.label),
            ]
        for field in self.fields.values():
            if isinstance(field.widget, forms.RadioSelect):
                field.widget.attrs["class"] = "accent-brand-600"
            else:
                field.widget.attrs["class"] = "form-field"

    def clean_seed_sourcing(self):
        sourcing = self.cleaned_data["seed_sourcing"]
        if sourcing in [Tenant.SeedSourcing.OWN, Tenant.SeedSourcing.BOTH] and not self.seed_module_available:
            raise forms.ValidationError(
                "Produksi bibit sendiri belum tersedia dalam paket tenant. Pilih paket yang mencakup Produksi Bibit untuk menggunakan alur tersebut."
            )
        return sourcing


class VarietyForm(forms.Form):
    variety_id = forms.CharField(required=False, widget=forms.HiddenInput)
    suggestion = forms.CharField(required=False, widget=forms.HiddenInput)
    selected = forms.BooleanField(label="Dibudidayakan tenant ini", required=False)
    name = forms.CharField(max_length=120, label="Nama jenis jamur", required=False, widget=forms.TextInput(attrs={"data-variety-name": "true"}))
    code = forms.SlugField(max_length=40, label="Kode", required=False, help_text="Disarankan otomatis dari nama; harus unik dalam tenant.", widget=forms.TextInput(attrs={"data-variety-code": "true"}))
    incubation_days = AngkaIntegerField(
        label="Lama inkubasi (hari)", required=False, min_value=1, max_value=365,
        widget=AngkaInput(preset="int", attrs={"inputmode": "numeric", "placeholder": "Opsional, 1–365 hari"}),
    )

    def __init__(self, *args, tenant, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.existing_variety = None
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")
        self.fields["selected"].widget.attrs["class"] = "h-4 w-4 accent-brand-600"
        existing_id = self.initial.get("variety_id")
        if existing_id:
            self.existing_variety = Variety.objects.filter(pk=existing_id, tenant=tenant).first()

    def clean(self):
        cleaned = super().clean()
        variety_id = cleaned.get("variety_id") or ""
        existing = None
        expected_id = str(self.existing_variety.pk) if self.existing_variety else ""
        if variety_id != expected_id:
            self.add_error("variety_id", "Identitas jenis jamur tidak sesuai dengan data awal.")
        if variety_id and expected_id:
            existing = self.existing_variety
        elif variety_id:
            try:
                existing = Variety.objects.get(pk=variety_id, tenant=self.tenant)
            except (Variety.DoesNotExist, ValueError, TypeError):
                self.add_error("variety_id", "Jenis jamur tidak ditemukan pada tenant ini.")
        cleaned["existing_variety"] = existing or self.existing_variety
        if not cleaned.get("selected"):
            return cleaned
        if cleaned.get("suggestion") == "1" and not variety_id:
            name = (self.initial.get("name") or "").strip()
            code = (self.initial.get("code") or "").strip().lower()
            if name and code:
                cleaned["name"] = name
                cleaned["code"] = code
                return cleaned
        name = (cleaned.get("name") or "").strip()
        code = (cleaned.get("code") or "").strip().lower()
        if not name:
            self.add_error("name", "Isi nama jenis jamur yang dipilih.")
        if not code:
            self.add_error("code", "Isi kode untuk jenis jamur yang dipilih.")
        else:
            cleaned["code"] = code
            duplicates = Variety.objects.filter(tenant=self.tenant, code__iexact=code)
            if existing:
                duplicates = duplicates.exclude(pk=existing.pk)
            if duplicates.exists():
                self.add_error("code", "Kode jenis jamur ini sudah digunakan di tenant.")
        if name:
            duplicates = Variety.objects.filter(tenant=self.tenant, name__iexact=name)
            if existing:
                duplicates = duplicates.exclude(pk=existing.pk)
            if duplicates.exists():
                self.add_error("name", "Nama jenis jamur ini sudah terdaftar di tenant.")
        return cleaned


class BaseProductionSetupVarietyFormSet(BaseFormSet):
    def __init__(self, *args, tenant, **kwargs):
        self.tenant = tenant
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs["tenant"] = self.tenant
        return kwargs

    def clean(self):
        super().clean()
        selected = [form for form in self.forms if form.cleaned_data.get("selected")]
        entries = [
            (form.cleaned_data.get("name", "").casefold(), form.cleaned_data.get("code", "").casefold())
            for form in selected
        ]
        if len({name for name, _ in entries}) != len(entries):
            raise forms.ValidationError("Nama jenis jamur tidak boleh duplikat.")
        if len({code for _, code in entries}) != len(entries):
            raise forms.ValidationError("Kode jenis jamur tidak boleh duplikat.")
        if not selected:
            raise forms.ValidationError("Pilih setidaknya satu jenis jamur yang dibudidayakan.")


ProductionSetupVarietyFormSet = formset_factory(
    VarietyForm, formset=BaseProductionSetupVarietyFormSet,
    extra=0, can_delete=False, max_num=100, validate_max=True, absolute_max=101,
)


class MaterialForm(forms.ModelForm):
    minimum_stock = AngkaDecimalField(
        label="Stok minimum", required=False, min_value=0,
        max_digits=15, decimal_places=4,
        widget=AngkaInput(preset="qty"),
    )
    unit_price = AngkaDecimalField(
        label="Harga per unit", required=False, min_value=0,
        max_digits=19, decimal_places=4,
        widget=AngkaInput(preset="rupiah"),
    )
    quantity_per_baglog = AngkaDecimalField(
        label="Jumlah per baglog", required=False, min_value=0,
        max_digits=15, decimal_places=4,
        widget=AngkaInput(preset="qty"),
    )
    opening_stock = AngkaDecimalField(
        label="Jumlah Stock Awal", required=False, min_value=0,
        max_digits=15, decimal_places=4,
        widget=AngkaInput(preset="qty", attrs={"placeholder": "0"}),
        help_text="Stok awal otomatis membuat jurnal persediaan dan ekuitas saldo awal bila modul keuangan aktif.",
    )

    class Meta:
        model = Material
        fields = ["name", "kind", "unit", "material_use", "production_phases", "seed_variety", "follows_baglog_count", "quantity_per_baglog", "opening_stock", "minimum_stock", "unit_price"]
        widgets = {
            "minimum_stock": AngkaInput(preset="qty"),
            "unit_price": AngkaInput(preset="rupiah"),
        }

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        self.tenant = tenant
        if self.instance.pk:
            self.fields.pop("opening_stock")
        self.fields["material_use"].required = False
        self.fields["material_use"].label = "Penggunaan produksi"
        self.fields["material_use"].help_text = "Opsional. Pilih jika bahan ini digunakan untuk produksi Baglog, Bibit, atau keduanya."
        self.fields["production_phases"].label = "Fase produksi"
        self.fields["production_phases"].required = False
        self.fields["production_phases"].help_text = "Boleh pilih lebih dari satu fase. Contoh: Majun dipakai di Inokulasi dan Logging."
        self.fields["production_phases"].widget = forms.CheckboxSelectMultiple(attrs={"class": "h-4 w-4 accent-brand-600"})
        self.fields["seed_variety"].label = "Jenis jamur untuk bibit F2"
        self.fields["seed_variety"].required = False
        self.fields["seed_variety"].help_text = "Opsional. Jika dipilih, bibit akan terkunci pada alokasi jenis jamur tersebut di form Inokulasi."
        self.fields["follows_baglog_count"].label = "Jumlah mengikuti baglog aktual"
        self.fields["follows_baglog_count"].help_text = "Centang jika pemakaian bahan Logging ini dihitung otomatis dari Jumlah Baglog Aktual."
        self.fields["quantity_per_baglog"].label = "Jumlah per baglog"
        self.fields["quantity_per_baglog"].help_text = "Contoh: 1 untuk cincin, 0,005 kg untuk majun, atau 0,25 meter untuk tali."
        if tenant:
            self.fields["unit"].queryset = UnitOfMeasure.objects.filter(tenant=tenant, is_active=True)
            self.fields["material_use"].queryset = MaterialUse.objects.filter(tenant=tenant)
            self.fields["production_phases"].queryset = MaterialPhase.objects.filter(tenant=tenant)
            self.fields["seed_variety"].queryset = Variety.objects.filter(tenant=tenant, is_active=True).order_by("name", "id")

    def clean_material_use(self):
        material_use = self.cleaned_data.get("material_use")
        if material_use and self.tenant and material_use.tenant_id != self.tenant.id:
            raise forms.ValidationError("Klasifikasi penggunaan tidak dimiliki tenant aktif.")
        return material_use

    def clean_production_phases(self):
        phases = self.cleaned_data.get("production_phases")
        if phases and self.tenant and any(phase.tenant_id != self.tenant.id for phase in phases):
            raise forms.ValidationError("Fase produksi tidak dimiliki tenant aktif.")
        return phases

    def clean_seed_variety(self):
        variety = self.cleaned_data.get("seed_variety")
        if variety and self.tenant and variety.tenant_id != self.tenant.id:
            raise forms.ValidationError("Jenis jamur bibit tidak dimiliki tenant aktif.")
        return variety

    def clean(self):
        cleaned = super().clean()
        phases = cleaned.get("production_phases") or []
        codes = {phase.code for phase in phases}
        if cleaned.get("material_use") and not phases:
            self.add_error("production_phases", "Pilih minimal satu fase untuk bahan yang digunakan dalam produksi.")
        if phases and not cleaned.get("material_use"):
            self.add_error("material_use", "Pilih pemakaian produksi untuk bahan yang memiliki fase.")
        follows_baglog_count = cleaned.get("follows_baglog_count")
        quantity_per_baglog = cleaned.get("quantity_per_baglog")
        if follows_baglog_count:
            if (
                cleaned.get("kind") != Material.Kind.RAW
                or not cleaned.get("material_use")
                or cleaned["material_use"].code not in (MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH)
                or MaterialPhase.Code.LOGGING not in codes
            ):
                self.add_error(
                    "follows_baglog_count",
                    "Aturan jumlah per baglog hanya berlaku untuk bahan baku Baglog/Keduanya pada fase Logging.",
                )
            if quantity_per_baglog is None or quantity_per_baglog <= 0:
                self.add_error("quantity_per_baglog", "Isi jumlah per baglog lebih besar dari nol.")
        elif quantity_per_baglog is None or quantity_per_baglog <= 0:
            cleaned["quantity_per_baglog"] = Decimal("1")
        variety = cleaned.get("seed_variety")
        if variety and (
            cleaned.get("kind") != Material.Kind.RAW
            or not cleaned.get("material_use")
            or cleaned["material_use"].code not in (MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH)
            or MaterialPhase.Code.INOCULATION not in codes
        ):
            self.add_error("seed_variety", "Pemetaan jenis hanya berlaku untuk bahan baku bibit fase Inokulasi.")
        return cleaned

    def save(self, commit=True):
        material = super().save(commit=False)
        if self.tenant:
            material.tenant = self.tenant
        if commit:
            with transaction.atomic():
                material.save()
                self.save_m2m()
        return material


class CustomerForm(forms.ModelForm):
    role = forms.ChoiceField(
        label="Peran",
        choices=[
            ("buyer", "Pembeli"),
            ("supplier", "Pemasok"),
            ("both", "Pembeli dan Pemasok"),
        ],
    )

    class Meta:
        model = Customer
        fields = ["name", "email", "phone"]
        labels = {"name": "Nama customer", "email": "Email", "phone": "Nomor WhatsApp / telepon"}
        widgets = {"email": forms.EmailInput(attrs={"autocomplete": "email"}), "phone": forms.TextInput(attrs={"autocomplete": "tel"})}

    def __init__(self, *args, tenant=None, link=None, **kwargs):
        self.tenant = tenant
        self.link = link
        instance = kwargs.get("instance")
        if instance is None and link:
            kwargs["instance"] = link.customer
        super().__init__(*args, **kwargs)
        style_fields(self)
        if link:
            if link.is_buyer and link.is_supplier:
                self.fields["role"].initial = "both"
            elif link.is_supplier:
                self.fields["role"].initial = "supplier"
            else:
                self.fields["role"].initial = "buyer"
        self.order_fields(["name", "role", "email", "phone"])

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        cleaned["is_buyer"] = role in {"buyer", "both"}
        cleaned["is_supplier"] = role in {"supplier", "both"}
        email = cleaned.get("email", "").strip()
        if not self.instance.pk and email:
            existing = Customer.objects.filter(email__iexact=email).first()
            if existing and (
                existing.name.casefold() != cleaned.get("name", "").strip().casefold()
                or existing.phone.strip() != cleaned.get("phone", "").strip()
            ):
                raise forms.ValidationError(
                    "Email sudah terhubung dengan profil Customer lain. Periksa nama dan nomor telepon, atau gunakan email yang benar."
                )
        if self.instance.pk and self.tenant:
            other_links = TenantCustomer.objects.filter(customer=self.instance).exclude(tenant=self.tenant)
            if other_links.exists() and any(
                cleaned.get(field) != getattr(self.instance, field)
                for field in ("name", "email", "phone")
            ):
                raise forms.ValidationError(
                    "Profil ini dipakai tenant lain. Perubahan identitas global belum diizinkan; hubungi customer untuk memperbarui profilnya."
                )
        return cleaned


class StockMovementForm(forms.ModelForm):
    quantity_delta = AngkaDecimalField(
        label="Perubahan jumlah", max_digits=15, decimal_places=4,
        widget=AngkaInput(preset="selisih"),
    )
    unit_cost = AngkaDecimalField(
        label="Biaya aktual per unit (stok masuk)", required=False,
        min_value=0, max_digits=27, decimal_places=8,
        widget=AngkaInput(preset="rupiah"),
    )

    class Meta:
        model = MaterialMovement
        fields = ["material", "kind", "quantity_delta", "unit_cost", "note"]
        widgets = {}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        style_fields(self)
        self.tenant = tenant
        self.fields["material"].queryset = (
            Material.objects.filter(tenant=tenant, is_active=True)
            if tenant else Material.objects.none()
        )
        self.fields["unit_cost"].label = "Biaya aktual per unit (stok masuk)"
        self.fields["unit_cost"].required = False
        self.fields["unit_cost"].help_text = "Harga aktual untuk saldo awal/pembelian; pada penyesuaian masuk boleh kosong. Untuk stok keluar, biaya rata-rata berjalan ditentukan otomatis."

    def clean(self):
        cleaned = super().clean()
        kind = cleaned.get("kind")
        if kind in {MaterialMovement.Kind.OPENING, MaterialMovement.Kind.PURCHASE} and cleaned.get("unit_cost") is None:
            self.add_error("unit_cost", "Harga aktual wajib diisi untuk saldo awal atau pembelian.")
        if kind in {MaterialMovement.Kind.CONSUMPTION, MaterialMovement.Kind.ADJUSTMENT_OUT}:
            cleaned["unit_cost"] = Decimal("0")
        return cleaned
