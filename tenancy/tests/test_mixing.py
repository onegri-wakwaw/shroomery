"""Resep dan batch mixing."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class MixingTests(_TenantApplicationTestCase):

    def test_shared_dynamic_row_validation_adds_context_and_reports_duplicate_material(self):
        from ..forms.production.mixing import MixingBatchForm, MixingRecipeForm

        _, material = self._make_mixing_recipe()
        recipe_form = MixingRecipeForm(data={
            "name": "Resep Uji", "standard_baglog_count": "35",
            "reference_material_id": str(material.pk),
            "material_id_1": str(material.pk), "material_qty_1": "2",
            "material_id_2": "", "material_qty_2": "1",
        }, tenant=self.tenant)
        self.assertFalse(recipe_form.is_valid())
        self.assertIn("Baris 2: Pilih bahan untuk baris ini.", recipe_form.errors["material_id_2"])

        batch_form = MixingBatchForm(data={
            "process_date": timezone.localdate().isoformat(),
            "estimated_baglog_count": "35",
            "material_id_1": str(material.pk), "material_qty_1": "2",
            "material_id_2": str(material.pk), "material_qty_2": "3",
        }, tenant=self.tenant)
        self.assertFalse(batch_form.is_valid())
        self.assertIn(
            f"{material.name}: bahan tidak boleh dipilih lebih dari satu kali.",
            batch_form.non_field_errors(),
        )
        self.assertEqual(len(batch_form.material_lines), 1)

    def test_mixing_material_filter_matches_all_requested_criteria_and_tenant(self):
        from ..domain.inventory.material_filters import mixing_recipe_materials

        baglog = self.tenant.material_uses.create(code="baglog", name="Baglog")
        both = self.tenant.material_uses.create(code="both", name="Keduanya")
        mixing = self.tenant.material_phases.create(code="mixing", name="Mixing")
        logging = self.tenant.material_phases.create(code="logging", name="Logging")
        accepted = [
            create_material(tenant=self.tenant, name="Serbuk Baglog", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog, phases=[mixing]),
            create_material(tenant=self.tenant, name="Dedak Keduanya", kind=Material.Kind.RAW, unit=self.unit, material_use=both, phases=[mixing]),
        ]
        create_material(tenant=self.tenant, name="Kemasan Mixing", kind=Material.Kind.PACKAGING, unit=self.unit, material_use=baglog, phases=[mixing])
        create_material(tenant=self.tenant, name="Serbuk Bibit", kind=Material.Kind.RAW, unit=self.unit, material_use=self.tenant.material_uses.create(code="seed", name="Bibit"), phases=[mixing])
        create_material(tenant=self.tenant, name="Serbuk Logging", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog, phases=[logging])
        create_material(tenant=self.tenant, name="Serbuk Tanpa Fase", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog)
        inactive = create_material(tenant=self.tenant, name="Serbuk Nonaktif", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog, phases=[mixing], is_active=False)
        other_unit = self.other_tenant.units.create(code="kg", name="Kilogram")
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="mixing", name="Mixing")
        create_material(tenant=self.other_tenant, name="Bahan tenant lain", kind=Material.Kind.RAW, unit=other_unit, material_use=other_use, phases=[other_phase])

        results = list(mixing_recipe_materials(self.tenant))
        self.assertEqual(set(results), set(accepted))
        self.assertNotIn(inactive, results)
        self.assertEqual(list(mixing_recipe_materials(None)), [])

        self.client.force_login(self.owner)
        response = self.client.get("/production/baglog/mixing/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {item["id"] for item in response.context["material_picker_options"]},
            {material.pk for material in accepted},
        )
        self.assertContains(response, "Nama Bahan")
        self.assertContains(response, "Jumlah")
        self.assertContains(response, "Satuan")
        self.assertContains(response, "Biaya")
        response_html = response.content.decode()
        self.assertLess(response_html.index("/static/tenancy/app.js"), response_html.index("alpinejs-3.17.6.min.js"))
        self.assertContains(response, 'x-data="materialPicker()"', html=False)
        self.assertNotContains(response, "Pemilih bahan reusable untuk baris resep")
        self.assertNotContains(response, "material_picker_script_id")
        self.assertContains(response, "Pengaturan Resep Mixing")
        self.assertContains(response, 'id="mixing-recipe-modal"', html=False)
        self.assertNotContains(response, "data-validation-failed", html=False)
        self.assertNotContains(response, "recipe_modal_open", html=False)
        self.assertNotContains(response, "data-validation-failed", html=False)
        self.assertContains(response, 'data-angka="int"', html=False)
        self.assertContains(response, 'name="standard_baglog_count"', html=False)
        self.assertContains(response, 'data-angka="int"', html=False)
        self.assertContains(response, "Simpan resep")
        self.assertContains(response, 'role="tablist" aria-label="Data Mixing"', html=False)
        self.assertContains(response, 'id="mixing-recipes-panel"', html=False)
        self.assertContains(response, 'id="mixing-history-panel"', html=False)

    def test_mixing_recipe_post_saves_tenant_scoped_version_and_lines(self):
        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="mixing", name="Mixing")
        material = create_material(
            tenant=self.tenant, name="Dedak Resep", kind=Material.Kind.RAW,
            unit=self.unit, material_use=use, phases=[phase],
        )
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "name": "Resep Standar", "standard_baglog_count": "35",
            "reference_material_id": str(material.pk),
            "material_id_1": str(material.pk), "material_qty_1": "3,5",
        })
        self.assertRedirects(response, "/production/baglog/mixing/")
        recipe = MixingRecipe.objects.get(tenant=self.tenant, name="Resep Standar")
        version = MixingRecipeVersion.objects.get(recipe=recipe, version=1)
        line = MixingRecipeLine.objects.get(version=version)
        self.assertEqual(version.standard_baglog_count, 35)
        self.assertEqual(version.reference_material, material)
        self.assertEqual(line.quantity, Decimal("3.5"))
        self.assertContains(self.client.get("/production/baglog/mixing/"), "Resep Standar")

    def test_mixing_recipe_post_rejects_cross_tenant_material_and_operator(self):
        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="mixing", name="Mixing")
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="mixing", name="Mixing")
        other_unit = self.other_tenant.units.create(code="kg", name="Kilogram")
        other_material = create_material(
            tenant=self.other_tenant, name="Rahasia tenant lain", kind=Material.Kind.RAW,
            unit=other_unit, material_use=other_use, phases=[other_phase],
        )
        own_material = create_material(
            tenant=self.tenant, name="Dedak Lokal", kind=Material.Kind.RAW,
            unit=self.unit, material_use=use, phases=[phase],
        )
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "name": "Resep Tak Valid", "standard_baglog_count": "35",
            "reference_material_id": str(other_material.pk),
            "material_id_1": str(other_material.pk), "material_qty_1": "2",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["recipe_modal_open"])
        self.assertFalse(MixingRecipe.objects.filter(tenant=self.tenant).exists())
        self.assertContains(response, "Bahan tidak tersedia")
        self.assertContains(response, 'id="mixing-recipe-modal"', html=False)

        operator = self.User.objects.create_user("mixing-operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)
        denied = self.client.post("/production/baglog/mixing/", {
            "name": "Resep Operator", "standard_baglog_count": "35",
            "reference_material_id": str(own_material.pk),
            "material_id_1": str(own_material.pk), "material_qty_1": "2",
        })
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(MixingRecipe.objects.filter(tenant=self.tenant).exists())

    def test_mixing_batch_post_generates_number_and_snapshots_costs(self):
        from ..models import MachineEnergyRate

        version, material = self._make_mixing_recipe()
        MaterialBalance.objects.create(
            material=material, on_hand=Decimal("10"),
            average_unit_cost=Decimal("3000"), inventory_value=Decimal("30000"),
        )
        MachineEnergyRate.objects.create(
            tenant=self.tenant, energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            rate_per_unit=Decimal("10"), effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer Uji", category=ProductionMachine.Category.MIXER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power=Decimal("1"),
            standard_consumption=Decimal("10"), basis_baglogs=100,
        )
        ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer Tidak Dipakai", category=ProductionMachine.Category.MIXER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power=Decimal("1"),
            standard_consumption=Decimal("30"), basis_baglogs=100,
        )
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "recipe_version_id": str(version.pk), "material_id_1": str(material.pk),
            "material_qty_1": "5", "machine_ids": [str(machine.pk)],
        })
        self.assertEqual(response.status_code, 302, response.context["batch_form"].errors.as_json() if response.context else response.content[:2000])
        batch = MixingBatch.objects.get(tenant=self.tenant)
        self.assertEqual(batch.batch_number, f"MX-{timezone.localdate():%d%m%y}-01")
        self.assertEqual(batch.estimated_baglog_count, 50)
        self.assertEqual(batch.material_cost, Decimal("15000.0000"))
        self.assertEqual(batch.machine_overhead, Decimal("50.0000"))
        self.assertEqual(batch.total_cost, Decimal("15050.0000"))
        self.assertEqual(batch.estimated_cost_per_baglog, Decimal("301.0000"))
        self.assertNotContains(self.client.get("/production/baglog/mixing/"), "data-batch-error", html=False)
        self.assertNotContains(self.client.get("/production/baglog/mixing/"), "data-validation-failed", html=False)
        self.assertEqual(batch.materials.get().unit_cost, Decimal("3000.00000000"))
        self.assertEqual(MaterialMovement.objects.filter(material=material, kind=MaterialMovement.Kind.CONSUMPTION).count(), 1)

        response = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "recipe_version_id": str(version.pk), "material_id_1": str(material.pk),
            "material_qty_1": "1",
        })
        self.assertEqual(response.status_code, 302)
        without_machine = MixingBatch.objects.exclude(pk=batch.pk).get()
        self.assertEqual(without_machine.machine_overhead, Decimal("0.0000"))

    def test_ready_mixing_machines_create_energy_snapshots_and_consume_stock_atomically(self):
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        version, material = self._make_mixing_recipe()
        MaterialBalance.objects.create(
            material=material, on_hand=Decimal("10"),
            average_unit_cost=Decimal("3000"), inventory_value=Decimal("30000"),
        )
        energy_unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kWh", name="Kilowatt jam")
        stock_material = create_material(
            tenant=self.tenant, name="Energi mixer", kind=Material.Kind.ENERGY, unit=energy_unit,
        )
        MaterialBalance.objects.create(
            material=stock_material, on_hand=Decimal("10"),
            average_unit_cost=Decimal("40"), inventory_value=Decimal("400"),
        )
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Mixer terpetakan", process_function=ProductionMachineCategory.ProcessFunction.MIXING,
        )
        tariff_energy = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-mixer", name="Listrik mixer", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=tariff_energy, rate_per_unit=Decimal("200"),
            effective_from=timezone.localdate(),
        )
        stock_energy = EnergyType.objects.create(
            tenant=self.tenant, code="energi-stok-mixer", name="Energi stok mixer", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=stock_material,
        )
        tariff_machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer tarif siap", category=ProductionMachine.Category.MIXER,
            category_config=category, configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_mode=ProductionMachine.EnergyMode.TARIFF, energy_type_config=tariff_energy,
            energy_consumption_per_hour=Decimal("1.25"), throughput_baglogs_per_hour=Decimal("500"),
        )
        stock_machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer stok siap", category=ProductionMachine.Category.MIXER,
            category_config=category, configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_mode=ProductionMachine.EnergyMode.STOCK_MATERIAL, energy_type_config=stock_energy,
            energy_consumption_per_hour=Decimal("0.5"), throughput_baglogs_per_hour=Decimal("500"),
        )

        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "recipe_version_id": str(version.pk), "material_id_1": str(material.pk),
            "material_qty_1": "5", "machine_ids": [str(tariff_machine.pk), str(stock_machine.pk)],
        })
        self.assertEqual(response.status_code, 302, response.context["batch_form"].errors.as_json() if response.context else response.content[:2000])
        batch = MixingBatch.objects.get(tenant=self.tenant)
        self.assertEqual(batch.machine_overhead, Decimal("27.0000"))
        self.assertEqual(batch.total_cost, Decimal("15027.0000"))
        usages = {usage.machine_id: usage for usage in batch.machine_usages.all()}
        self.assertEqual(set(usages), {tariff_machine.pk, stock_machine.pk})
        self.assertEqual(usages[tariff_machine.pk].energy_quantity, Decimal("0.1250"))
        self.assertEqual(usages[tariff_machine.pk].total_cost, Decimal("25.0000"))
        self.assertEqual(usages[stock_machine.pk].energy_quantity, Decimal("0.0500"))
        self.assertEqual(usages[stock_machine.pk].total_cost, Decimal("2.0000"))
        self.assertEqual(MaterialBalance.objects.get(material=stock_material).on_hand, Decimal("9.9500"))
        movement = MaterialMovement.objects.get(material=stock_material, kind=MaterialMovement.Kind.CONSUMPTION)
        self.assertEqual(movement.quantity_delta, Decimal("-0.0500"))
        self.assertEqual(usages[stock_machine.pk].material_movement_id, movement.pk)

    def test_mixing_rejects_partially_mapped_machine_without_writes(self):
        from ..models import ProductionMachineCategory

        version, material = self._make_mixing_recipe()
        MaterialBalance.objects.create(
            material=material, on_hand=Decimal("10"),
            average_unit_cost=Decimal("3000"), inventory_value=Decimal("30000"),
        )
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Kategori mixer belum siap",
            process_function=ProductionMachineCategory.ProcessFunction.MIXING,
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer belum siap", category=ProductionMachine.Category.MIXER,
            category_config=category,
        )
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "recipe_version_id": str(version.pk), "material_id_1": str(material.pk),
            "material_qty_1": "5", "machine_ids": [str(machine.pk)],
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mesin belum dipetakan dan tidak dapat dipakai", html=False)
        self.assertFalse(MixingBatch.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(machine.usages.exists())

    def test_mixing_batch_manual_mode_requires_estimate_and_saves_without_recipe(self):
        _, material = self._make_mixing_recipe()
        MaterialBalance.objects.create(
            material=material, on_hand=Decimal("10"),
            average_unit_cost=Decimal("3000"), inventory_value=Decimal("30000"),
        )
        self.client.force_login(self.owner)
        rejected = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "material_id_1": str(material.pk), "material_qty_1": "2",
        })
        self.assertEqual(rejected.status_code, 200)
        self.assertContains(rejected, "Isi estimasi jumlah baglog untuk mode manual.", html=False)
        self.assertFalse(MixingBatch.objects.filter(tenant=self.tenant).exists())

        saved = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "estimated_baglog_count": "40",
            "material_id_1": str(material.pk), "material_qty_1": "2",
        })
        self.assertEqual(saved.status_code, 302)
        batch = MixingBatch.objects.get(tenant=self.tenant)
        self.assertIsNone(batch.recipe_version)
        self.assertEqual(batch.estimated_baglog_count, 40)
        self.assertEqual(batch.material_cost, Decimal("6000.0000"))
        self.assertEqual(batch.machine_overhead, Decimal("0.0000"))
        self.assertEqual(batch.estimated_cost_per_baglog, Decimal("150.0000"))
        page = self.client.get("/production/baglog/mixing/")
        self.assertContains(page, "Manual (tanpa resep)")
        self.assertContains(page, 'name="estimated_baglog_count"', html=False)
        self.assertContains(page, ':readonly="quantityLocked(row)"', html=False)
        self.assertContains(page, "quantityLocked(row) ? 'true' : 'false'", html=False)

    def test_daily_process_numbers_are_sequential_and_tenant_scoped(self):
        process_date = timezone.localdate()
        version, _ = self._make_mixing_recipe()
        first_batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version,
            estimated_baglog_count=10, process_date=process_date,
        )
        second_batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version,
            estimated_baglog_count=10, process_date=process_date,
        )
        other_version, _ = self._make_mixing_recipe(tenant=self.other_tenant)
        other_batch = MixingBatch.objects.create(
            tenant=self.other_tenant, recipe_version=other_version,
            estimated_baglog_count=10, process_date=process_date,
        )
        date_suffix = process_date.strftime("%d%m%y")
        self.assertEqual(first_batch.batch_number, f"MX-{date_suffix}-01")
        self.assertEqual(second_batch.batch_number, f"MX-{date_suffix}-02")
        self.assertEqual(other_batch.batch_number, f"MX-{date_suffix}-01")

        first_logging = BaglogLogging.objects.create(
            tenant=self.tenant, mixing_batch=first_batch, process_date=process_date, baglog_count=10,
        )
        second_logging = BaglogLogging.objects.create(
            tenant=self.tenant, mixing_batch=second_batch, process_date=process_date, baglog_count=10,
        )
        self.assertEqual(first_logging.log_number, f"LG-{date_suffix}-01")
        self.assertEqual(second_logging.log_number, f"LG-{date_suffix}-02")

        steamer = self._make_steamer(capacity=10)
        from ..domain.production.sterilization import create_sterilization_run
        first_run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=process_date,
            machine_id=steamer.pk, reject_count=0,
        )
        second_run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=process_date,
            machine_id=steamer.pk, reject_count=0,
        )
        self.assertEqual(first_run.run_number, f"ST-{date_suffix}-01")
        self.assertEqual(second_run.run_number, f"ST-{date_suffix}-02")

    def test_mixing_batch_rejects_insufficient_stock_without_partial_writes(self):
        version, material = self._make_mixing_recipe()
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "recipe_version_id": str(version.pk), "material_id_1": str(material.pk),
            "material_qty_1": "50",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["batch_modal_open"])
        self.assertFalse(MixingBatch.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(MaterialMovement.objects.filter(material=material, kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.assertContains(response, "Stok")

    def test_mixing_batch_cannot_use_another_tenants_recipe(self):
        version, _ = self._make_mixing_recipe(tenant=self.other_tenant)
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/mixing/", {
            "action": "save_batch", "process_date": timezone.localdate().isoformat(),
            "recipe_version_id": str(version.pk), "material_id_1": str(self.material.pk),
            "material_qty_1": "1",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MixingBatch.objects.filter(tenant=self.tenant).exists())
