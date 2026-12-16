"""Validasi mesin produksi, tarif energi, dan kalkulator biayanya."""

from decimal import Decimal

from django import forms
from django.utils import timezone

from ..angka import AngkaDecimalField, AngkaInput, AngkaIntegerField
from ...models import (
    EnergyType, EnergyTypeRate, MachineEnergyRate, Material, ProductionMachine,
    ProductionMachineCategory,
)


class MachineEnergyRateForm(forms.ModelForm):
    rate_per_unit = AngkaDecimalField(
        label="Harga energi", min_value=0, max_digits=19, decimal_places=4, required=True,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )

    class Meta:
        model = MachineEnergyRate
        fields = ["energy_type", "rate_per_unit", "effective_from"]
        labels = {"energy_type": "Tenaga Penggerak", "rate_per_unit": "Harga energi", "effective_from": "Berlaku mulai"}
        widgets = {"effective_from": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.fields["rate_per_unit"].widget.attrs["data-angka"] = "rupiah"
        self.fields["rate_per_unit"].help_text = "Listrik: total tagihan ÷ total kWh. BBM: harga per liter."
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"

    def clean(self):
        cleaned = super().clean()
        if self.tenant and cleaned.get("energy_type") and cleaned.get("effective_from"):
            duplicate = MachineEnergyRate.objects.filter(
                tenant=self.tenant, energy_type=cleaned["energy_type"],
                effective_from=cleaned["effective_from"],
            )
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                self.add_error("effective_from", "Tarif untuk jenis energi ini sudah tercatat pada tanggal tersebut.")
        return cleaned


class ProductionMachineCategoryForm(forms.ModelForm):
    """Form kategori mesin dengan fungsi proses yang eksplisit dan tenant-scoped."""

    class Meta:
        model = ProductionMachineCategory
        fields = ["name", "process_function"]
        labels = {"name": "Nama kategori", "process_function": "Fungsi proses"}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant:
            self.instance.tenant = tenant
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if self.tenant and ProductionMachineCategory.objects.filter(tenant=self.tenant, name__iexact=name).exists():
            raise forms.ValidationError("Nama kategori sudah digunakan pada tenant ini.")
        return name


class EnergyTypeForm(forms.ModelForm):
    """Form jenis energi dan sumber biaya tenant."""

    class Meta:
        model = EnergyType
        fields = ["code", "name", "unit", "price_label", "cost_method", "material"]
        labels = {
            "code": "Kode jenis energi", "name": "Nama energi", "unit": "Satuan energi",
            "price_label": "Label harga", "cost_method": "Metode biaya", "material": "Material energi",
        }
        widgets = {
            "code": forms.TextInput(attrs={"placeholder": "listrik-pln"}),
            "unit": forms.TextInput(attrs={"placeholder": "kWh"}),
            "price_label": forms.TextInput(attrs={"placeholder": "Rp/kWh"}),
        }

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant:
            self.instance.tenant = tenant
        self.fields["material"].queryset = Material.objects.filter(
            tenant=tenant, is_active=True, kind=Material.Kind.ENERGY,
        ).select_related("unit") if tenant else Material.objects.none()
        self.fields["material"].required = False
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"
        self.fields["code"].help_text = "Kode unik tenant; setelah dipakai mesin atau transaksi, kode tidak dapat diubah."
        self.fields["unit"].help_text = "Harus sama dengan satuan material energi bila memakai metode stok."
        self.fields["cost_method"].help_text = "Pilih satu sumber biaya: tarif bertanggal atau biaya rata-rata material stok."
        self.fields["material"].help_text = "Wajib untuk metode material stok; hanya material energi aktif tenant ini."

    def clean_code(self):
        code = self.cleaned_data["code"].strip().lower()
        if self.tenant and EnergyType.objects.filter(tenant=self.tenant, code__iexact=code).exists():
            raise forms.ValidationError("Kode jenis energi sudah digunakan pada tenant ini.")
        return code

    def clean(self):
        cleaned = super().clean()
        method = cleaned.get("cost_method")
        material = cleaned.get("material")
        if (
            method == EnergyType.CostMethod.STOCK_MATERIAL and material is None
            and not self.data.get(self.add_prefix("material"))
        ):
            self.add_error("material", "Pilih material energi untuk metode biaya stok.")
        elif method == EnergyType.CostMethod.TARIFF and material is not None:
            self.add_error("material", "Metode tarif tidak memakai material stok.")
        if material and self.tenant and material.tenant_id != self.tenant.pk:
            self.add_error("material", "Material energi harus berasal dari tenant yang sama.")
        if material and cleaned.get("unit") and material.unit.code != cleaned["unit"].strip():
            self.add_error("material", "Satuan material energi harus sama dengan satuan jenis energi.")
        return cleaned


class EnergyTypeRateForm(forms.ModelForm):
    """Form tarif baru yang berlaku mulai tanggal tertentu; tarif lama tidak diedit."""

    rate_per_unit = AngkaDecimalField(
        label="Harga per satuan", min_value=0, max_digits=19, decimal_places=4,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )

    class Meta:
        model = EnergyTypeRate
        fields = ["energy_type", "rate_per_unit", "effective_from"]
        labels = {"energy_type": "Jenis energi", "effective_from": "Berlaku mulai"}
        widgets = {"effective_from": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant:
            self.instance.tenant = tenant
        self.fields["energy_type"].queryset = EnergyType.objects.filter(
            tenant=tenant, is_active=True, cost_method=EnergyType.CostMethod.TARIFF,
        ) if tenant else EnergyType.objects.none()
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-field"
        self.fields["rate_per_unit"].widget.attrs["data-angka"] = "rupiah"
        self.fields["rate_per_unit"].help_text = "Tarif bersatuan sesuai konfigurasi jenis energi. Tarif lama tetap menjadi histori."

    def clean(self):
        cleaned = super().clean()
        energy_type = cleaned.get("energy_type")
        effective = cleaned.get("effective_from")
        if energy_type and self.tenant and energy_type.tenant_id != self.tenant.pk:
            self.add_error("energy_type", "Jenis energi harus berasal dari tenant yang sama.")
        if energy_type and energy_type.cost_method != EnergyType.CostMethod.TARIFF:
            self.add_error("energy_type", "Tarif hanya berlaku untuk jenis energi bermetode tarif.")
        if energy_type and effective and EnergyTypeRate.objects.filter(
            tenant=self.tenant, energy_type=energy_type, effective_from=effective,
        ).exists():
            self.add_error("effective_from", "Tarif untuk jenis energi ini sudah tercatat pada tanggal tersebut.")
        return cleaned


class ProductionMachineForm(forms.ModelForm):
    motor_power_hp = AngkaDecimalField(
        label="Daya motor (HP)", min_value=Decimal("0.0001"), max_digits=12, decimal_places=4, required=False,
        widget=AngkaInput(attrs={"placeholder": "Contoh: 1"}, preset="takaran"),
    )
    motor_efficiency_percent = AngkaDecimalField(
        label="Efisiensi motor (%)", min_value=Decimal("0.01"), max_value=Decimal("100"),
        max_digits=5, decimal_places=2, required=False,
        widget=AngkaInput(attrs={"placeholder": "85"}, preset="takaran"),
    )
    throughput_baglogs_per_hour = AngkaDecimalField(
        label="Throughput (baglog/jam)", min_value=Decimal("0.0001"), max_digits=15, decimal_places=4, required=False,
        widget=AngkaInput(attrs={"placeholder": "Contoh: 500"}, preset="takaran"),
    )
    fuel_rate_liters_per_hour = AngkaDecimalField(
        label="Laju BBM (liter/jam)", min_value=Decimal("0"), max_digits=12, decimal_places=4, required=False,
        widget=AngkaInput(attrs={"placeholder": "Contoh: 1,2"}, preset="takaran"),
    )
    rate_per_unit = AngkaDecimalField(
        label="Tarif energi", min_value=Decimal("0"), max_digits=19, decimal_places=4, required=False,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )
    effective_from = forms.DateField(
        label="Tarif berlaku mulai", required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    acquisition_date = forms.DateField(
        label="Tanggal perolehan", required=True,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )
    useful_life_months = AngkaIntegerField(
        label="Umur ekonomis (bulan)", min_value=1, required=False,
        widget=AngkaInput(preset="int", attrs={"min": "1", "inputmode": "numeric"}),
    )
    steamer_capacity = AngkaIntegerField(
        label="Kapasitas Steamer (baglog)", min_value=1, required=False,
        widget=AngkaInput(attrs={"placeholder": "Contoh: 400", "inputmode": "numeric"}, preset="int"),
    )
    acquisition_cost = AngkaDecimalField(
        label="Harga perolehan", min_value=0, max_digits=19, decimal_places=4, required=False,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )
    residual_value = AngkaDecimalField(
        label="Nilai residu", min_value=0, max_digits=19, decimal_places=4, required=False,
        widget=AngkaInput(attrs={"placeholder": "0"}, preset="rupiah"),
    )
    category_config = forms.ModelChoiceField(
        label="Kategori proses tenant", queryset=ProductionMachineCategory.objects.none(), required=False,
        empty_label="Gunakan kategori legacy",
    )
    energy_type_config = forms.ModelChoiceField(
        label="Jenis energi tenant", queryset=EnergyType.objects.none(), required=False,
        empty_label="Pilih jenis energi",
    )
    energy_mode = forms.ChoiceField(
        label="Metode energi", required=False,
        choices=[("", "Pilih metode energi"), *[
            choice for choice in ProductionMachine.EnergyMode.choices
            if choice[0] != ProductionMachine.EnergyMode.NEEDS_MAPPING
        ]],
    )
    energy_consumption_per_hour = AngkaDecimalField(
        label="Konsumsi energi per jam", min_value=Decimal("0.000001"),
        max_digits=15, decimal_places=6, required=False,
        widget=AngkaInput(attrs={"placeholder": "Contoh: 2,5"}, preset="takaran"),
    )

    class Meta:
        model = ProductionMachine
        fields = [
            "name", "category", "category_config", "energy_mode", "energy_type_config",
            "energy_consumption_per_hour", "energy_type", "motor_power_hp", "motor_efficiency_percent",
            "throughput_baglogs_per_hour", "fuel_rate_liters_per_hour", "steamer_capacity",
            "acquisition_date", "payment_type", "acquisition_cost", "useful_life_months", "residual_value",
        ]
        labels = {
            "name": "Nama mesin", "category": "Kategori legacy", "energy_type": "Tenaga penggerak",
            "acquisition_date": "Tanggal perolehan", "payment_type": "Pembayaran perolehan",
            "useful_life_months": "Umur ekonomis (bulan)",
        }

    def __init__(self, *args, tenant=None, configuration_only=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        self.configuration_only = configuration_only
        if tenant:
            self.instance.tenant = tenant
        self.fields["category"].required = False
        self.fields["category"].choices = [("", "Pilih kategori legacy"), *self.fields["category"].choices]
        self.fields["category_config"].queryset = ProductionMachineCategory.objects.filter(
            tenant=tenant, is_active=True,
        ) if tenant else ProductionMachineCategory.objects.none()
        self.fields["category_config"].label_from_instance = lambda item: (
            f"{item.name} — {item.get_process_function_display()}"
        )
        if configuration_only:
            self.fields["category_config"].empty_label = "Pilih kategori proses tenant"
        self.fields["energy_type_config"].queryset = EnergyType.objects.filter(
            tenant=tenant, is_active=True,
        ) if tenant else EnergyType.objects.none()
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-field")
        self.fields["rate_per_unit"].widget.attrs["data-angka"] = "rupiah"
        self.fields["effective_from"].widget.attrs["type"] = "date"
        if not self.is_bound and not self.instance.pk:
            self.fields["motor_efficiency_percent"].initial = Decimal("85")
        self.fields["motor_power_hp"].help_text = "Daya mekanik motor. 1 HP = 0,746 kW."
        self.fields["motor_efficiency_percent"].help_text = "Dipakai untuk listrik. Default 85%; boleh diubah tenant."
        self.fields["throughput_baglogs_per_hour"].help_text = "Hasil pengamatan tenant: jumlah baglog selesai per jam."
        self.fields["fuel_rate_liters_per_hour"].help_text = "Dari manual mesin; khusus bensin/solar."
        self.fields["rate_per_unit"].help_text = "Listrik: total tagihan ÷ total kWh. BBM: harga per liter. Kosongkan bila tarif aktif sudah ada."
        self.fields["effective_from"].help_text = "Isi bila menambahkan tarif baru bersama mesin ini."
        self.fields["acquisition_date"].help_text = "Menjadi dasar awal perhitungan penyusutan mesin."
        self.fields["payment_type"].help_text = "Tunai mengurangi kas; kredit menambah utang usaha."
        if self.configuration_only:
            for field_name in (
                "name", "category", "energy_type", "motor_power_hp",
                "motor_efficiency_percent", "fuel_rate_liters_per_hour",
                "acquisition_date", "payment_type",
                "acquisition_cost", "useful_life_months", "residual_value",
                "rate_per_unit", "effective_from",
            ):
                self.fields[field_name].disabled = True
                self.fields[field_name].required = False
        for field_name in (
            "energy_type", "motor_power_hp", "motor_efficiency_percent",
            "throughput_baglogs_per_hour", "fuel_rate_liters_per_hour",
            "steamer_capacity", "acquisition_cost",
            "useful_life_months", "residual_value",
        ):
            self.fields[field_name].required = False

    def clean(self):
        cleaned = super().clean()
        if "acquisition_cost" in cleaned and cleaned["acquisition_cost"] is None:
            cleaned["acquisition_cost"] = Decimal("0")
        if "residual_value" in cleaned and cleaned["residual_value"] is None:
            cleaned["residual_value"] = Decimal("0")
        category = cleaned.get("category")
        category_config = cleaned.get("category_config")
        if self.instance.pk and category_config is None and self.instance.category_config_id:
            category_config = self.instance.category_config
            cleaned["category_config"] = category_config
        if self.configuration_only and not category_config:
            self.add_error("category_config", "Pilih kategori proses tenant untuk memetakan mesin.")
            return cleaned
        if not category_config and not category:
            self.add_error("category", "Pilih kategori mesin legacy atau kategori proses tenant.")
        if category_config:
            process_to_category = {
                ProductionMachineCategory.ProcessFunction.MIXING: ProductionMachine.Category.MIXER,
                ProductionMachineCategory.ProcessFunction.LOGGING: ProductionMachine.Category.BAGLOG_PRESS,
                ProductionMachineCategory.ProcessFunction.STERILIZATION: ProductionMachine.Category.STEAMER,
                ProductionMachineCategory.ProcessFunction.INOCULATION: ProductionMachine.Category.INOCULATION,
            }
            mapped_category = process_to_category.get(category_config.process_function)
            if category_config.tenant_id != getattr(self.tenant, "pk", None) or not category_config.is_active:
                self.add_error("category_config", "Kategori harus aktif dan berasal dari tenant yang sama.")
            elif mapped_category is None:
                self.add_error("category_config", "Fungsi Fruiting belum dapat dipetakan ke transaksi produksi baglog.")
            else:
                cleaned["category"] = category = mapped_category
            mode = cleaned.get("energy_mode")
            energy_type = cleaned.get("energy_type_config")
            consumption = cleaned.get("energy_consumption_per_hour")
            if mode == ProductionMachine.EnergyMode.WITHOUT_ENERGY:
                if energy_type:
                    self.add_error("energy_type_config", "Mesin tanpa energi tidak memakai jenis energi.")
                if consumption not in (None, Decimal("0")):
                    self.add_error("energy_consumption_per_hour", "Mesin tanpa energi tidak memiliki konsumsi per jam.")
                cleaned["energy_type_config"] = None
                cleaned["energy_consumption_per_hour"] = None
            elif mode in (ProductionMachine.EnergyMode.TARIFF, ProductionMachine.EnergyMode.STOCK_MATERIAL):
                if not energy_type:
                    self.add_error("energy_type_config", "Pilih jenis energi aktif tenant.")
                else:
                    expected_method = (
                        EnergyType.CostMethod.TARIFF if mode == ProductionMachine.EnergyMode.TARIFF
                        else EnergyType.CostMethod.STOCK_MATERIAL
                    )
                    if energy_type.cost_method != expected_method:
                        self.add_error("energy_type_config", "Metode biaya tidak sesuai dengan jenis energi.")
                    if energy_type.tenant_id != getattr(self.tenant, "pk", None) or not energy_type.is_active:
                        self.add_error("energy_type_config", "Jenis energi harus aktif dan berasal dari tenant yang sama.")
                if consumption is None or consumption <= 0:
                    self.add_error("energy_consumption_per_hour", "Konsumsi energi per jam harus lebih besar dari nol.")
                if category_config.process_function in {
                    ProductionMachineCategory.ProcessFunction.MIXING,
                    ProductionMachineCategory.ProcessFunction.LOGGING,
                    ProductionMachineCategory.ProcessFunction.INOCULATION,
                } and cleaned.get("throughput_baglogs_per_hour") is None:
                    self.add_error("throughput_baglogs_per_hour", "Throughput positif wajib untuk fase ini.")
            else:
                self.add_error("energy_mode", "Pilih mode tarif, material stok, atau tanpa energi.")
            if mode == ProductionMachine.EnergyMode.TARIFF and energy_type and not EnergyTypeRate.objects.filter(
                tenant=self.tenant, energy_type=energy_type, effective_from__lte=timezone.localdate(),
            ).exists():
                self.add_error("energy_type_config", "Tambahkan tarif berlaku untuk jenis energi ini sebelum mesin diaktifkan.")
            cleaned["configuration_status"] = ProductionMachine.ConfigurationStatus.READY
        else:
            cleaned["category_config"] = None
            cleaned["energy_type_config"] = None
            cleaned["energy_mode"] = ProductionMachine.EnergyMode.NEEDS_MAPPING
            cleaned["energy_consumption_per_hour"] = None
        is_steamer = category == ProductionMachine.Category.STEAMER
        if category_config:
            cleaned.update({
                "energy_type": None,
                "motor_power": None,
                "standard_consumption": None,
                "basis_baglogs": None,
                "motor_power_hp": None,
                "motor_efficiency_percent": None,
                "fuel_rate_liters_per_hour": None,
                "rate_per_unit": None,
                "effective_from": None,
            })
        elif is_steamer:
            cleaned.update({
                "energy_type": MachineEnergyRate.EnergyType.ELECTRICITY,
                "motor_power": Decimal("0"),
                "standard_consumption": Decimal("0"),
                "basis_baglogs": 1,
                "motor_power_hp": None,
                "motor_efficiency_percent": None,
                "throughput_baglogs_per_hour": None,
                "fuel_rate_liters_per_hour": None,
                "rate_per_unit": None,
                "effective_from": None,
            })
        elif not category_config:
            energy_type = cleaned.get("energy_type")
            if not energy_type:
                self.add_error("energy_type", "Pilih tenaga penggerak mesin.")
            throughput = cleaned.get("throughput_baglogs_per_hour")
            if energy_type == MachineEnergyRate.EnergyType.ELECTRICITY:
                if cleaned.get("motor_power_hp") is None:
                    self.add_error("motor_power_hp", "Daya motor wajib diisi untuk mesin listrik.")
                if cleaned.get("motor_efficiency_percent") is None:
                    cleaned["motor_efficiency_percent"] = Decimal("85")
                if throughput is None:
                    self.add_error("throughput_baglogs_per_hour", "Throughput wajib diisi.")
                cleaned["fuel_rate_liters_per_hour"] = None
            elif energy_type in {MachineEnergyRate.EnergyType.GASOLINE, MachineEnergyRate.EnergyType.DIESEL}:
                if throughput is None:
                    self.add_error("throughput_baglogs_per_hour", "Throughput wajib diisi.")
                if cleaned.get("fuel_rate_liters_per_hour") is None:
                    self.add_error("fuel_rate_liters_per_hour", "Laju BBM wajib diisi untuk mesin bensin/solar.")
                cleaned["motor_power_hp"] = None
                cleaned["motor_efficiency_percent"] = None
            rate_value = cleaned.get("rate_per_unit")
            effective = cleaned.get("effective_from")
            has_active = bool(self.tenant and energy_type and MachineEnergyRate.objects.filter(
                tenant=self.tenant, energy_type=energy_type, effective_from__lte=timezone.localdate(),
            ).exists())
            if rate_value is None and effective is None:
                if not has_active:
                    self.add_error("rate_per_unit", "Tambahkan tarif energi tenant yang berlaku untuk mesin ini.")
            else:
                if rate_value is None:
                    self.add_error("rate_per_unit", "Isi tarif energi atau kosongkan kedua field tarif.")
                if effective is None:
                    self.add_error("effective_from", "Isi tanggal berlaku tarif.")
                elif effective > timezone.localdate():
                    self.add_error("effective_from", "Tarif yang dipakai mesin harus berlaku hari ini atau lebih awal.")
                elif self.tenant and energy_type and MachineEnergyRate.objects.filter(
                    tenant=self.tenant, energy_type=energy_type, effective_from=effective,
                ).exists():
                    self.add_error("effective_from", "Tarif untuk jenis energi ini sudah tercatat pada tanggal tersebut.")
        if cleaned.get("name") and self.tenant:
            duplicate = ProductionMachine.objects.filter(tenant=self.tenant, name__iexact=cleaned["name"])
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                self.add_error("name", "Nama mesin sudah digunakan pada tenant ini.")
        if cleaned.get("residual_value") and cleaned.get("acquisition_cost") is not None and cleaned["residual_value"] > cleaned["acquisition_cost"]:
            self.add_error("residual_value", "Nilai residu tidak boleh melebihi harga perolehan.")
        category = cleaned.get("category")
        capacity = cleaned.get("steamer_capacity")
        if category == ProductionMachine.Category.STEAMER and not capacity:
            self.add_error("steamer_capacity", "Kapasitas Steamer wajib diisi dan harus lebih dari nol.")
        elif category != ProductionMachine.Category.STEAMER:
            cleaned["steamer_capacity"] = None
        acquisition_date = cleaned.get("acquisition_date")
        if acquisition_date and acquisition_date > timezone.localdate():
            self.add_error("acquisition_date", "Tanggal perolehan tidak boleh di masa depan.")
        if acquisition_date and acquisition_date.year < 1900:
            self.add_error("acquisition_date", "Tanggal perolehan tidak boleh sebelum tahun 1900.")
        if cleaned.get("useful_life_months") == 0:
            self.add_error("useful_life_months", "Umur ekonomis harus lebih dari nol bulan.")
        return cleaned

    def save(self, commit=True):
        machine = super().save(commit=False)
        machine.configuration_status = (
            ProductionMachine.ConfigurationStatus.READY
            if machine.category_config_id else ProductionMachine.ConfigurationStatus.NEEDS_MAPPING
        )
        if machine.category_config_id and machine.energy_mode == ProductionMachine.EnergyMode.WITHOUT_ENERGY:
            machine.energy_type_config = None
            machine.energy_consumption_per_hour = None
        # Form baru menyimpan umur manfaat dalam bulan; jangan biarkan nilai
        # tahun legacy menimpa input bulan saat model menyelaraskan field lama.
        machine.useful_life_years = None
        if machine.category_config_id:
            machine.energy_type = None
            machine.energy_unit = ""
        if machine.category == ProductionMachine.Category.STEAMER:
            machine.motor_power = Decimal("0")
            machine.standard_consumption = Decimal("0")
            machine.basis_baglogs = 1
            machine.motor_power_hp = None
            machine.motor_efficiency_percent = None
            machine.throughput_baglogs_per_hour = None
            machine.fuel_rate_liters_per_hour = None
        if commit:
            machine.save()
        return machine


class MachineCostCalculatorForm(forms.Form):
    machine = forms.ModelChoiceField(label="Mesin", queryset=ProductionMachine.objects.none())
    baglog_quantity = AngkaIntegerField(
        label="Jumlah baglog estimasi", min_value=1, initial=100,
        widget=AngkaInput(preset="int", attrs={"min": "1", "step": "1", "inputmode": "numeric"}),
    )

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["machine"].queryset = (
            ProductionMachine.objects.filter(tenant=tenant, is_active=True).exclude(category=ProductionMachine.Category.STEAMER)
            if tenant else ProductionMachine.objects.none()
        )
        self.fields["baglog_quantity"].widget.attrs.update({"class": "form-field", "min": "1", "step": "1"})
        self.fields["machine"].widget.attrs["class"] = "form-field"
