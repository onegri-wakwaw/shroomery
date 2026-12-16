"""Mesin produksi dan tarif energi."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class MachineTests(_TenantApplicationTestCase):

    def test_machine_rate_form_and_estimator_are_tenant_scoped_and_use_power_and_throughput(self):
        from core.machine_costing import estimate_electric_machine_cost
        from ..forms.production.machines import ProductionMachineForm

        rate = MachineEnergyRate.objects.create(
            tenant=self.tenant, energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            rate_per_unit=Decimal("1500"), effective_from=timezone.localdate(),
        )
        self.assertEqual(MachineEnergyRate.objects.filter(tenant=self.other_tenant).count(), 0)
        form = ProductionMachineForm(data={
            "name": "Mixer Uji", "category": ProductionMachine.Category.MIXER,
            "energy_type": MachineEnergyRate.EnergyType.ELECTRICITY, "motor_power_hp": "1,5",
            "motor_efficiency_percent": "85", "throughput_baglogs_per_hour": "500",
            "steamer_capacity": "", "acquisition_date": "2024-01-15", "payment_type": "cash", "acquisition_cost": "12.000.000",
            "useful_life_months": "96", "residual_value": "1.000.000",
        }, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        machine = form.save(commit=False)
        machine.tenant = self.tenant
        machine.save()
        self.assertEqual(machine.energy_unit, "kWh")
        self.assertEqual(machine.acquisition_date.isoformat(), "2024-01-15")
        self.assertEqual(machine.useful_life_months, 96)
        self.assertIsNone(machine.useful_life_years)
        self.assertIsNone(machine.steamer_capacity)
        result = estimate_electric_machine_cost(
            motor_power_hp=machine.motor_power_hp,
            efficiency_percent=machine.motor_efficiency_percent,
            throughput_baglogs_per_hour=machine.throughput_baglogs_per_hour,
            baglog_quantity=1000, rate_per_unit=rate.rate_per_unit,
        )
        self.assertEqual(result["energy_quantity"], Decimal("2.632941"))
        self.assertEqual(result["total_cost"], Decimal("3949.4118"))
        self.assertEqual(result["cost_per_baglog"], Decimal("3.9494"))
        self.client.force_login(self.owner)
        response = self.client.post("/settings/machines/", {
            "action": "save_rate", "energy_type": MachineEnergyRate.EnergyType.GASOLINE,
            "rate_per_unit": "1.500", "effective_from": timezone.localdate().isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(MachineEnergyRate.objects.filter(tenant=self.tenant).count(), 2)

    def test_tenant_machine_category_energy_type_and_tariff_masters_are_available(self):
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        energy_unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kWh", name="Kilowatt jam")
        energy_material = create_material(
            tenant=self.tenant, name="Listrik Stok", kind=Material.Kind.ENERGY, unit=energy_unit,
        )
        self.client.force_login(self.owner)
        page = self.client.get("/settings/machines/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Kategori mesin")
        self.assertContains(page, "Jenis energi")
        self.assertContains(page, "Tarif jenis energi")
        self.assertContains(page, 'id="categories-panel"', html=False)
        page_html = page.content.decode()
        toolbar_start = page_html.index('Aksi Mesin')
        filter_control = page_html.index('name="configuration"')
        machines_panel_start = page_html.index('id="machines-panel"')
        self.assertLess(toolbar_start, filter_control)
        self.assertLess(filter_control, machines_panel_start)
        self.assertContains(page, 'name="q"', html=False)
        self.assertNotContains(page, 'id="machine-status-filter"', html=False)

        response = self.client.post("/settings/machines/", {
            "action": "save_machine_category", "name": "Mixer Tenant", "process_function": "mixing",
        })
        self.assertEqual(response.status_code, 302)
        category = ProductionMachineCategory.objects.get(tenant=self.tenant, name="Mixer Tenant")
        self.assertEqual(category.process_function, "mixing")

        response = self.client.post("/settings/machines/", {
            "action": "save_energy_type", "code": "listrik-pln", "name": "Listrik PLN",
            "unit": "kWh", "price_label": "Rp/kWh", "cost_method": EnergyType.CostMethod.TARIFF,
            "material": "",
        })
        self.assertEqual(response.status_code, 302)
        tariff_type = EnergyType.objects.get(tenant=self.tenant, code="listrik-pln")

        response = self.client.post("/settings/machines/", {
            "action": "save_energy_type_rate", "energy_type": tariff_type.pk,
            "rate_per_unit": "1.500", "effective_from": timezone.localdate().isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(EnergyTypeRate.objects.get(tenant=self.tenant).rate_per_unit, Decimal("1500"))

        response = self.client.post("/settings/machines/", {
            "action": "save_energy_type", "code": "kayu-bakar", "name": "Kayu Bakar",
            "unit": "kWh", "price_label": "Biaya rata-rata/Rp per kWh",
            "cost_method": EnergyType.CostMethod.STOCK_MATERIAL, "material": energy_material.pk,
        })
        self.assertEqual(response.status_code, 302)
        stock_type = EnergyType.objects.get(tenant=self.tenant, code="kayu-bakar")
        self.assertEqual(stock_type.material_id, energy_material.pk)

        page = self.client.get("/settings/machines/")
        self.assertContains(page, "Mixer Tenant")
        self.assertContains(page, "Listrik PLN")
        self.assertContains(page, "Kayu Bakar")
        self.assertEqual(ProductionMachineCategory.objects.filter(tenant=self.other_tenant).count(), 0)
        self.assertEqual(EnergyType.objects.filter(tenant=self.other_tenant).count(), 0)

    def test_ready_machine_form_maps_tenant_category_and_energy_configuration(self):
        from ..forms.production.machines import ProductionMachineForm
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Mixer Terpetakan", process_function=ProductionMachineCategory.ProcessFunction.MIXING,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-terpetakan", name="Listrik terpetakan", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("1500"),
            effective_from=timezone.localdate(),
        )
        form = ProductionMachineForm(data={
            "name": "Mixer Siap", "category": "", "category_config": category.pk,
            "energy_mode": ProductionMachine.EnergyMode.TARIFF, "energy_type_config": energy.pk,
            "energy_consumption_per_hour": "1,25", "throughput_baglogs_per_hour": "500",
            "steamer_capacity": "", "energy_type": "", "motor_power_hp": "",
            "motor_efficiency_percent": "", "fuel_rate_liters_per_hour": "",
            "rate_per_unit": "", "effective_from": "", "acquisition_date": "2024-01-15",
            "payment_type": "cash", "acquisition_cost": "0", "useful_life_months": "",
            "residual_value": "0",
        }, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        machine = form.save(commit=False)
        machine.tenant = self.tenant
        machine.save()
        self.assertEqual(machine.category, ProductionMachine.Category.MIXER)
        self.assertEqual(machine.configuration_status, ProductionMachine.ConfigurationStatus.READY)
        self.assertEqual(machine.energy_mode, ProductionMachine.EnergyMode.TARIFF)
        self.assertEqual(machine.energy_type_config_id, energy.pk)
        self.assertEqual(machine.energy_consumption_per_hour, Decimal("1.25"))
        self.assertEqual(machine.throughput_baglogs_per_hour, Decimal("500"))
        self.assertIsNone(machine.energy_type)

        from ..domain.production.machines import machine_cost_preview

        preview = machine_cost_preview(
            tenant=self.tenant, machine=machine, process_date=timezone.localdate(), baglog_quantity=500,
        )
        self.assertEqual(preview["basis"], "configured")
        self.assertEqual(preview["energy_quantity"], Decimal("1.2500"))
        self.assertEqual(preview["total_cost"], Decimal("1875.0000"))

    def test_manager_can_map_legacy_machine_without_reposting_acquisition_or_crossing_tenant(self):
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Mixer hasil pemetaan",
            process_function=ProductionMachineCategory.ProcessFunction.MIXING,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-pemetaan", name="Listrik pemetaan", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("1600"),
            effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer lama untuk pemetaan",
            category=ProductionMachine.Category.MIXER,
        )
        foreign_machine = ProductionMachine.objects.create(
            tenant=self.other_tenant, name="Mesin tenant lain",
            category=ProductionMachine.Category.MIXER,
        )
        self.client.force_login(self.owner)
        page = self.client.get(f"/settings/machines/?configure_machine={machine.pk}")
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.context["machine_configuration_only"])
        self.assertContains(page, 'data-configuration-only="true"', html=False)
        self.assertContains(page, "Pemetaan mesin")
        invalid_get = self.client.get("/settings/machines/?configure_machine=bukan-id")
        self.assertEqual(invalid_get.status_code, 200)
        self.assertFalse(invalid_get.context["machine_configuration_only"])
        foreign_get = self.client.get(f"/settings/machines/?configure_machine={foreign_machine.pk}")
        self.assertEqual(foreign_get.status_code, 200)
        self.assertFalse(foreign_get.context["machine_configuration_only"])
        self.assertNotContains(foreign_get, foreign_machine.name)

        response = self.client.post("/settings/machines/", {
            "action": "save_machine", "machine_id": machine.pk,
            "category_config": category.pk, "energy_mode": ProductionMachine.EnergyMode.TARIFF,
            "energy_type_config": energy.pk, "energy_consumption_per_hour": "1,5",
            "throughput_baglogs_per_hour": "450", "steamer_capacity": "",
        })
        self.assertEqual(response.status_code, 302)
        machine.refresh_from_db()
        self.assertEqual(machine.configuration_status, ProductionMachine.ConfigurationStatus.READY)
        self.assertEqual(machine.category_config_id, category.pk)
        self.assertEqual(machine.energy_type_config_id, energy.pk)
        self.assertEqual(machine.energy_consumption_per_hour, Decimal("1.5"))
        self.assertEqual(machine.throughput_baglogs_per_hour, Decimal("450"))
        self.assertEqual(ProductionMachine.objects.filter(tenant=self.tenant).count(), 1)

        response = self.client.post("/settings/machines/", {
            "action": "save_machine", "machine_id": foreign_machine.pk,
            "category_config": category.pk, "energy_mode": ProductionMachine.EnergyMode.TARIFF,
            "energy_type_config": energy.pk, "energy_consumption_per_hour": "1,5",
            "throughput_baglogs_per_hour": "450",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mesin tidak tersedia untuk tenant aktif.")
        foreign_machine.refresh_from_db()
        self.assertIsNone(foreign_machine.category_config_id)
        self.assertEqual(foreign_machine.configuration_status, ProductionMachine.ConfigurationStatus.NEEDS_MAPPING)

        invalid_id_response = self.client.post("/settings/machines/", {
            "action": "save_machine", "machine_id": "bukan-id",
        })
        self.assertEqual(invalid_id_response.status_code, 200)
        self.assertContains(invalid_id_response, "Mesin tidak tersedia untuk tenant aktif.")

    def test_tenant_machine_settings_create_ready_sterilizer_with_configured_tariff(self):
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Autoclave tenant", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="uap-mesin", name="Uap mesin", unit="kg",
            price_label="Rp/kg", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("2500"),
            effective_from=timezone.localdate(),
        )
        self.client.force_login(self.owner)
        invalid_response = self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Steamer Kapasitas Kosong", "category": "",
            "category_config": category.pk, "energy_mode": ProductionMachine.EnergyMode.TARIFF,
            "energy_type_config": energy.pk, "energy_consumption_per_hour": "2",
            "throughput_baglogs_per_hour": "", "steamer_capacity": "",
            "acquisition_date": "2020-01-15", "payment_type": "cash", "acquisition_cost": "0",
            "useful_life_months": "", "residual_value": "0",
        })
        self.assertEqual(invalid_response.status_code, 200)
        self.assertTrue(invalid_response.context["steamer_capacity_visible"])
        self.assertIn("steamer_capacity", invalid_response.context["machine_form"].errors)

        response = self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Steamer Siap UI", "category": "",
            "category_config": category.pk, "energy_mode": ProductionMachine.EnergyMode.TARIFF,
            "energy_type_config": energy.pk, "energy_consumption_per_hour": "2",
            "throughput_baglogs_per_hour": "", "steamer_capacity": "400",
            "energy_type": "", "motor_power_hp": "", "motor_efficiency_percent": "",
            "fuel_rate_liters_per_hour": "", "rate_per_unit": "", "effective_from": "",
            "acquisition_date": "2020-01-15", "payment_type": "cash", "acquisition_cost": "0",
            "useful_life_months": "", "residual_value": "0",
        })
        self.assertEqual(response.status_code, 302)
        machine = ProductionMachine.objects.get(tenant=self.tenant, name="Steamer Siap UI")
        self.assertEqual(machine.configuration_status, ProductionMachine.ConfigurationStatus.READY)
        self.assertEqual(machine.category, ProductionMachine.Category.STEAMER)
        self.assertEqual(machine.category_config_id, category.pk)
        self.assertEqual(machine.energy_type_config_id, energy.pk)
        self.assertEqual(machine.energy_mode, ProductionMachine.EnergyMode.TARIFF)
        self.assertEqual(machine.energy_consumption_per_hour, Decimal("2"))
        self.assertEqual(machine.steamer_capacity, 400)

    def test_machine_edit_cannot_change_acquisition_data(self):
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Kategori Kunci", process_function=ProductionMachineCategory.ProcessFunction.MIXING,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-kunci", name="Listrik kunci", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("1500"),
            effective_from=timezone.localdate(),
        )
        self.client.force_login(self.owner)
        created = self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Mixer Kunci", "category": "",
            "category_config": category.pk, "energy_mode": ProductionMachine.EnergyMode.TARIFF,
            "energy_type_config": energy.pk, "energy_consumption_per_hour": "1",
            "throughput_baglogs_per_hour": "500", "steamer_capacity": "",
            "acquisition_date": timezone.localdate().isoformat(),
            "payment_type": "cash", "acquisition_cost": "10.000.000",
            "useful_life_months": "96", "residual_value": "1.000.000",
        })
        self.assertEqual(created.status_code, 302)
        machine = ProductionMachine.objects.get(tenant=self.tenant, name="Mixer Kunci")
        acquisition_snapshot = (
            machine.acquisition_date, machine.acquisition_cost, machine.payment_type,
            machine.useful_life_months, machine.residual_value,
        )

        # Field perolehan disabled pada mode konfigurasi; nilai submitted
        # harus diabaikan agar jurnal perolehan tidak pernah menyimpang.
        edited = self.client.post("/settings/machines/", {
            "action": "save_machine", "machine_id": machine.pk,
            "category_config": category.pk, "energy_mode": ProductionMachine.EnergyMode.TARIFF,
            "energy_type_config": energy.pk, "energy_consumption_per_hour": "2",
            "throughput_baglogs_per_hour": "450", "steamer_capacity": "",
            "acquisition_date": "2020-01-01", "payment_type": "credit",
            "acquisition_cost": "99.000.000", "useful_life_months": "12", "residual_value": "0",
        })
        self.assertEqual(edited.status_code, 302)
        machine.refresh_from_db()
        self.assertEqual(
            (
                machine.acquisition_date, machine.acquisition_cost, machine.payment_type,
                machine.useful_life_months, machine.residual_value,
            ),
            acquisition_snapshot,
        )
        self.assertEqual(machine.throughput_baglogs_per_hour, Decimal("450"))

    def test_machine_master_forms_reject_cross_tenant_energy_material_and_operator_writes(self):
        from ..forms.production.machines import EnergyTypeForm
        from ..models import EnergyType

        other_unit = UnitOfMeasure.objects.create(tenant=self.other_tenant, code="kg", name="Kilogram")
        other_material = create_material(
            tenant=self.other_tenant, name="Bahan energi asing", kind=Material.Kind.ENERGY, unit=other_unit,
        )
        form = EnergyTypeForm(data={
            "code": "energi-asing", "name": "Energi Asing", "unit": "kg",
            "price_label": "Rp/kg", "cost_method": EnergyType.CostMethod.STOCK_MATERIAL,
            "material": other_material.pk,
        }, tenant=self.tenant)
        self.assertFalse(form.is_valid())
        self.assertIn("material", form.errors)

        operator = self.User.objects.create_user("machine-master-operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)
        response = self.client.post("/settings/machines/", {
            "action": "save_machine_category", "name": "Kategori operator", "process_function": "mixing",
        })
        self.assertEqual(response.status_code, 403)

    def test_machine_acquisition_date_is_required_not_future_and_not_before_1900(self):
        from datetime import timedelta
        from ..forms.production.machines import ProductionMachineForm

        base = {
            "name": "Mixer Tanggal", "category": ProductionMachine.Category.MIXER,
            "energy_type": MachineEnergyRate.EnergyType.ELECTRICITY,
            "motor_power_hp": "1", "motor_efficiency_percent": "85",
            "throughput_baglogs_per_hour": "500", "steamer_capacity": "",
            "payment_type": "cash", "acquisition_cost": "12.000.000", "useful_life_months": "96",
            "residual_value": "1.000.000",
        }
        form = ProductionMachineForm(data=base, tenant=self.tenant)
        self.assertFalse(form.is_valid())
        self.assertIn("acquisition_date", form.errors)

        base["acquisition_date"] = (timezone.localdate() + timedelta(days=1)).isoformat()
        form = ProductionMachineForm(data=base, tenant=self.tenant)
        self.assertFalse(form.is_valid())
        self.assertIn("masa depan", " ".join(form.errors["acquisition_date"]))

        base["acquisition_date"] = "1899-12-31"
        form = ProductionMachineForm(data=base, tenant=self.tenant)
        self.assertFalse(form.is_valid())
        self.assertIn("1900", " ".join(form.errors["acquisition_date"]))

    def test_machine_form_creates_inline_electric_rate_and_calculates_new_formula(self):
        self.client.force_login(self.owner)
        response = self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Mixer Inline",
            "category": ProductionMachine.Category.MIXER,
            "energy_type": MachineEnergyRate.EnergyType.ELECTRICITY,
            "motor_power_hp": "1", "throughput_baglogs_per_hour": "500",
            "steamer_capacity": "", "acquisition_date": "2024-01-15",
            "payment_type": "cash", "acquisition_cost": "12.000.000", "useful_life_months": "96",
            "residual_value": "1.000.000", "rate_per_unit": "1.500",
            "effective_from": timezone.localdate().isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        machine = ProductionMachine.objects.get(tenant=self.tenant, name="Mixer Inline")
        self.assertEqual(machine.acquisition_date.isoformat(), "2024-01-15")
        self.assertEqual(machine.motor_efficiency_percent, Decimal("85"))
        self.assertIsNone(machine.fuel_rate_liters_per_hour)
        self.assertEqual(MachineEnergyRate.objects.filter(tenant=self.tenant).count(), 1)
        rate = MachineEnergyRate.objects.get(tenant=self.tenant)
        self.assertEqual(rate.rate_per_unit, Decimal("1500"))


    def test_machine_form_creates_inline_fuel_rate_and_rejects_duplicate_date(self):
        self.client.force_login(self.owner)
        response = self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Genset Solar",
            "category": ProductionMachine.Category.MIXER,
            "energy_type": MachineEnergyRate.EnergyType.DIESEL,
            "motor_power_hp": "", "motor_efficiency_percent": "",
            "throughput_baglogs_per_hour": "500", "fuel_rate_liters_per_hour": "1,2",
            "steamer_capacity": "", "acquisition_date": "2024-01-15",
            "payment_type": "cash", "acquisition_cost": "8.000.000", "useful_life_months": "96",
            "residual_value": "500.000", "rate_per_unit": "6.800",
            "effective_from": timezone.localdate().isoformat(),
        })
        self.assertEqual(response.status_code, 302)
        machine = ProductionMachine.objects.get(tenant=self.tenant, name="Genset Solar")
        self.assertEqual(machine.fuel_rate_liters_per_hour, Decimal("1.2"))
        self.assertIsNone(machine.motor_power_hp)
        self.assertIsNone(machine.motor_efficiency_percent)
        self.assertEqual(machine.energy_unit, "liter")

        response = self.client.post("/settings/machines/", {
            "action": "save_rate", "energy_type": MachineEnergyRate.EnergyType.DIESEL,
            "rate_per_unit": "7.000", "effective_from": timezone.localdate().isoformat(),
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "sudah tercatat")
        self.assertEqual(MachineEnergyRate.objects.filter(tenant=self.tenant).count(), 1)

    def test_machine_model_rejects_residual_above_acquisition_cost(self):
        from django.core.exceptions import ValidationError

        machine = ProductionMachine(
            tenant=self.tenant, name="Mesin Invalid", category=ProductionMachine.Category.MIXER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power=Decimal("1"),
            standard_consumption=Decimal("1"), basis_baglogs=100,
            acquisition_cost=Decimal("100"), residual_value=Decimal("101"),
        )
        with self.assertRaises(ValidationError):
            machine.clean()

    def test_machine_list_is_tenant_scoped_and_get_filters_replace_page_calculator(self):
        self.tenant.subscriptions.update(plan=Plan.objects.get(code=Plan.Code.PRO))
        rate = MachineEnergyRate.objects.create(
            tenant=self.tenant, energy_type=MachineEnergyRate.EnergyType.DIESEL,
            rate_per_unit=Decimal("6800"), effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer tenant A", category=ProductionMachine.Category.MIXER,
            energy_type=MachineEnergyRate.EnergyType.DIESEL, motor_power=Decimal("10"),
            standard_consumption=Decimal("2"), basis_baglogs=500,
        )
        self.client.force_login(self.owner)
        page = self.client.get("/settings/machines/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Mixer tenant A")
        self.assertContains(page, 'role="tablist" aria-label="Data mesin dan energi"', html=False)
        self.assertContains(page, 'id="machines-panel"', html=False)
        self.assertContains(page, 'id="energy-rates-panel"', html=False)
        self.assertContains(page, 'id="steamer-capacity-field" hidden', html=False)
        self.assertContains(page, "updateMachineFields", html=False)
        self.assertContains(page, "Aksi Mesin")
        self.assertContains(page, 'name="q"', html=False)
        self.assertContains(page, 'name="configuration"', html=False)
        self.assertNotContains(page, "Hitung biaya")
        self.assertNotContains(page, 'id="calculator-modal"', html=False)
        self.assertEqual(page.context["active_machine_count"], 1)

        filtered_page = self.client.get("/settings/machines/?configuration=ready")
        self.assertEqual(filtered_page.status_code, 200)
        self.assertEqual(filtered_page.context["active_machine_count"], 1)
        self.assertEqual(filtered_page.context["machines"], [])

        unmapped_page = self.client.get("/settings/machines/?configuration=needs_mapping")
        self.assertEqual(unmapped_page.status_code, 200)
        self.assertEqual([item.name for item in unmapped_page.context["machines"]], ["Mixer tenant A"])

        search_page = self.client.get("/settings/machines/?q=tenant+A")
        self.assertEqual(search_page.status_code, 200)
        self.assertEqual([item.name for item in search_page.context["machines"]], ["Mixer tenant A"])

        self.client.force_login(self.other_owner)
        page = self.client.get("/settings/machines/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Mixer tenant A")
        self.assertEqual(page.context["active_machine_count"], 0)
        operator = self.User.objects.create_user("machine-operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)
        self.assertEqual(self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Mesin Tidak Sah",
        }).status_code, 403)

    def test_machine_capacity_is_required_only_for_steamer_and_hidden_field_is_cleared(self):
        from ..forms.production.machines import ProductionMachineForm

        MachineEnergyRate.objects.create(
            tenant=self.tenant, energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            rate_per_unit=Decimal("20"), effective_from=timezone.localdate(),
        )
        base = {
            "name": "Steamer Form", "category": ProductionMachine.Category.STEAMER,
            "steamer_capacity": "", "acquisition_date": "2020-01-15",
            "payment_type": "cash", "acquisition_cost": "12.000.000", "useful_life_months": "120", "residual_value": "1.000.000",
        }
        form = ProductionMachineForm(data=base, tenant=self.tenant)
        self.assertFalse(form.is_valid())
        self.assertIn("steamer_capacity", form.errors)
        base.update(name="Steamer Form", steamer_capacity="400")
        form = ProductionMachineForm(data=base, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        machine = form.save(commit=False)
        machine.tenant = self.tenant
        machine.save()
        self.assertEqual(machine.steamer_capacity, 400)
        self.assertEqual(machine.energy_type, MachineEnergyRate.EnergyType.ELECTRICITY)
        self.assertEqual(machine.motor_power, Decimal("0"))
        self.assertEqual(machine.standard_consumption, Decimal("0"))
        self.assertIsNone(machine.useful_life_years)
        self.assertEqual(machine.useful_life_months, 120)
        self.assertEqual(machine.acquisition_cost, Decimal("12000000"))
        self.assertEqual(machine.residual_value, Decimal("1000000"))
        base.update(
            name="Mixer Form", category=ProductionMachine.Category.MIXER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power_hp="1",
            motor_efficiency_percent="85", throughput_baglogs_per_hour="500",
            steamer_capacity="400",
        )
        form = ProductionMachineForm(data=base, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        machine = form.save(commit=False)
        machine.tenant = self.tenant
        machine.save()
        self.assertIsNone(machine.steamer_capacity)
        self.assertEqual(machine.motor_power_hp, Decimal("1"))
        self.assertEqual(machine.motor_efficiency_percent, Decimal("85"))
        self.assertEqual(machine.throughput_baglogs_per_hour, Decimal("500"))

        self.client.force_login(self.owner)
        response = self.client.post("/settings/machines/", {
            "action": "save_machine", "name": "Steamer UI", "category": ProductionMachine.Category.STEAMER,
            "steamer_capacity": "400", "acquisition_date": "2020-01-15",
            "payment_type": "cash", "acquisition_cost": "12.000.000", "useful_life_months": "120", "residual_value": "1.000.000",
        })
        self.assertEqual(response.status_code, 302)
        page = self.client.get("/settings/machines/")
        self.assertContains(page, "Kapasitas Steamer")
        self.assertContains(page, "Data penyusutan mesin")
        self.assertContains(page, "Umur ekonomis (bulan)")
        self.assertContains(page, "15 Jan 2020")
        self.assertContains(page, "120 bln")
        self.assertContains(page, 'id="machine-energy-fields"')
