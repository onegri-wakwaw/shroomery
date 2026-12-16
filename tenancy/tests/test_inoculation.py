"""Run inokulasi dan alokasi biaya."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class InoculationTests(_TenantApplicationTestCase):

    def test_inoculation_foundation_page_is_tenant_scoped_and_read_only(self):
        own_variety = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih", incubation_days=35)
        Variety.objects.create(tenant=self.other_tenant, name="Jamur Tenant Lain", code="tenant-lain")
        seed_use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        inoculation_phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        inoculation_material = create_material(
            tenant=self.tenant, name="Bibit F2 Valid", unit=self.unit,
            material_use=seed_use, phases=[inoculation_phase],
        )
        support_material = create_material(
            tenant=self.tenant, name="Alkohol Inokulasi", kind=Material.Kind.SUPPORT,
            unit=self.unit, material_use=seed_use, phases=[inoculation_phase],
        )
        preset = InoculationPreset.objects.create(tenant=self.tenant, name="Alkohol 100")
        preset_version = InoculationPresetVersion.objects.create(preset=preset, version=1, standard_baglog_count=100)
        InoculationPresetLine.objects.create(version=preset_version, material=support_material, quantity=Decimal("0.25"))
        create_material(tenant=self.other_tenant, name="Bibit Tenant Lain", unit=self.other_tenant.units.get_or_create(code="kg", defaults={"name": "Kilogram"})[0])
        own_batch = self._make_logging_lot(
            number="LG-INOC-OWN", baglog_count=20, mixing_cost="10000", logging_cost="0",
        )
        other_batch = self._make_logging_lot(
            number="LG-INOC-OTHER", baglog_count=30, mixing_cost="15000", logging_cost="0",
            tenant=self.other_tenant,
        )
        machine = self._make_steamer(capacity=20)
        from ..domain.production.sterilization import create_sterilization_run
        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=machine.pk, reject_count=2,
        )
        other_machine = self._make_steamer(tenant=self.other_tenant, capacity=30)
        other_run = create_sterilization_run(
            tenant=self.other_tenant, user=self.other_owner, process_date=timezone.localdate(),
            machine_id=other_machine.pk, reject_count=1,
        )
        self.client.force_login(self.owner)
        response = self.client.get("/production/baglog/inoculation/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["sterilized_run_count"], 1)
        self.assertEqual(response.context["total_baglogs_ready"], 18)
        self.assertContains(response, run.run_number)
        self.assertNotContains(response, "LG-INOC-OWN")
        self.assertNotContains(response, "LG-INOC-OTHER")
        self.assertContains(response, 'role="tablist" aria-label="Data Inokulasi"', html=False)
        self.assertContains(response, 'role="tabpanel" aria-labelledby="inoculation-ready-tab"', html=False)
        self.assertContains(response, 'role="tabpanel" aria-labelledby="inoculation-history-tab"', html=False)
        self.assertContains(response, "Simpan Inokulasi")
        self.assertContains(response, "Catat Inokulasi")
        self.assertContains(response, 'id="id_source_run"', html=False)
        self.assertContains(response, f'name="source_qty_{run.pk}" value="18"', html=False)
        self.assertContains(response, 'id="inoculation-preset-select"', html=False)
        self.assertContains(response, 'applyInoculationPreset($event.target.value)', html=False)
        self.assertContains(response, f'app.js?v={settings.STATIC_VERSION}', html=False)
        self.assertContains(response, 'data-inoculation-quantity', html=False)
        self.assertContains(response, f'name="variety_count_{own_variety.pk}"', html=False)
        material_options = {item["id"]: item for item in response.context["material_picker_options"]}
        self.assertIn(inoculation_material.pk, material_options)
        self.assertIn(support_material.pk, material_options)
        self.assertNotIn("Bibit Tenant Lain", [item["name"] for item in material_options.values()])
        self.assertEqual(response.context["preset_picker_data"][0]["lines"], [{"material_id": support_material.pk, "quantity": "0.2500"}])
        self.assertContains(response, f'"material_id": {support_material.pk}', html=False)
        self.assertContains(response, "Bahan Pendukung Inokulasi")
        self.assertContains(response, 'data-modal-open="inoculation-preset-modal"', html=False)
        self.assertContains(response, "Buat Preset")
        self.assertEqual(response.content.count(b"Aksi Inokulasi"), 1)
        self.assertContains(response, "Ringkasan Biaya Tahap Inokulasi")
        self.assertContains(response, "Bibit F2 Valid")
        self.assertNotContains(response, "Jamur Tenant Lain")
        self.assertContains(response, "Simpan Inokulasi")
        nav = response.context["nav_features"]
        baglog_menu = next(item for item in nav if item["feature"].code == "production-baglog")
        self.assertEqual([child["feature"].code for child in baglog_menu["children"]], ["mixing", "logging", "sterilization", "inoculation", "production-overhead", "hpp-report"])
        before = SterilizationRun.objects.count()
        self.assertEqual(self.client.post("/production/baglog/inoculation/", {}).status_code, 403)
        self.assertEqual(SterilizationRun.objects.count(), before)
        self.client.force_login(self.other_owner)
        session = self.client.session
        session["tenant_id"] = self.other_tenant.pk
        session.save()
        other_page = self.client.get("/production/baglog/inoculation/")
        self.assertEqual(other_page.status_code, 200)
        self.assertEqual(other_page.context["sterilized_run_count"], 1)
        self.assertContains(other_page, other_run.run_number)
        self.assertContains(other_page, other_run.run_number)
        self.assertNotContains(other_page, own_variety.name)

    def test_inoculation_action_is_hidden_when_no_sterilized_stock_is_available(self):
        Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        self.client.force_login(self.owner)

        response = self.client.get("/production/baglog/inoculation/")

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'data-modal-open="inoculation-modal"', html=False)
        self.assertContains(response, "Catat run Sterilisasi terlebih dahulu")
        self.assertNotContains(response, 'id="inoculation-modal"', html=False)

    def test_inoculation_material_helper_filters_category_use_phase_and_tenant(self):
        from ..domain.inventory.material_filters import inoculation_materials

        seed = self.tenant.material_uses.create(code="seed", name="Bibit")
        both = self.tenant.material_uses.create(code="both", name="Keduanya")
        baglog = self.tenant.material_uses.create(code="baglog", name="Baglog")
        inoculation = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        sterilization = self.tenant.material_phases.create(code="sterilization", name="Sterilisasi")
        seed_a = create_material(tenant=self.tenant, name="Bibit Inokulasi", unit=self.unit, material_use=baglog, phases=[inoculation])
        seed_b = create_material(tenant=self.tenant, name="Bahan Keduanya Inokulasi", unit=self.unit, material_use=both, phases=[inoculation])
        support = create_material(tenant=self.tenant, name="Disinfektan Pendukung", kind=Material.Kind.SUPPORT, unit=self.unit, material_use=baglog, phases=[inoculation])
        accepted = {seed_a, seed_b, support}
        create_material(tenant=self.tenant, name="Penggunaan Bibit saja", unit=self.unit, material_use=seed, phases=[inoculation])
        create_material(tenant=self.tenant, name="Kategori Kemasan", kind=Material.Kind.PACKAGING, unit=self.unit, material_use=baglog, phases=[inoculation])
        create_material(tenant=self.tenant, name="Fase Sterilisasi", unit=self.unit, material_use=baglog, phases=[sterilization])
        create_material(tenant=self.tenant, name="Nonaktif", unit=self.unit, material_use=seed, phases=[inoculation], is_active=False)
        other_unit = self.other_tenant.units.get_or_create(code="kg", defaults={"name": "Kilogram"})[0]
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="inoculation", name="Inokulasi")
        create_material(tenant=self.other_tenant, name="Tenant Lain", unit=other_unit, material_use=other_use, phases=[other_phase])

        self.assertEqual(set(inoculation_materials(self.tenant)), accepted)
        from ..domain.inventory.material_filters import inoculation_preset_materials
        self.assertEqual(set(inoculation_preset_materials(self.tenant)), {support})

    def test_inoculation_preset_form_saves_tenant_scoped_basis_and_material_lines(self):
        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed = create_material(tenant=self.tenant, name="Bibit F2", unit=self.unit, material_use=use, phases=[phase])
        support = create_material(tenant=self.tenant, name="Disinfektan", kind=Material.Kind.SUPPORT, unit=self.unit, material_use=use, phases=[phase])
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation_preset", "name": "Standar 100", "standard_baglog_count": "100",
            "material_id_1": str(support.pk), "material_qty_1": "0,5",
        })
        self.assertRedirects(response, "/production/baglog/inoculation/")
        preset = InoculationPreset.objects.get(tenant=self.tenant, name="Standar 100")
        version = preset.versions.get()
        self.assertEqual(version.standard_baglog_count, 100)
        self.assertEqual(set(version.lines.values_list("material_id", flat=True)), {support.pk})
        self.assertEqual(version.lines.get(material=support).quantity, Decimal("0.5"))
        self.assertFalse(version.lines.filter(material=seed).exists())
        with self.assertRaisesMessage(ValueError, "Preset Inokulasi hanya boleh memakai bahan pendukung."):
            InoculationPresetLine.objects.create(version=version, material=seed, quantity=Decimal("1"))
        self.assertFalse(InoculationPreset.objects.filter(tenant=self.other_tenant).exists())
        self.assertFalse(MaterialMovement.objects.filter(kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/inoculation/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.context["preset_picker_data"]), 1)
        picker_preset = page.context["preset_picker_data"][0]
        self.assertEqual(picker_preset["id"], version.pk)
        self.assertEqual(picker_preset["standard_baglog_count"], 100)
        self.assertEqual(picker_preset["lines"], [{"material_id": support.pk, "quantity": "0.5000"}])

    def test_inoculation_run_consumes_seed_and_support_and_snapshots_cost_per_variety(self):
        from ..domain.production.inoculation import create_inoculation_run

        seed_use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        inoculation_phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed_white = create_material(tenant=self.tenant, name="Bibit Putih", unit=self.unit, material_use=seed_use, phases=[inoculation_phase])
        seed_brown = create_material(tenant=self.tenant, name="Bibit Coklat", unit=self.unit, material_use=seed_use, phases=[inoculation_phase])
        support = create_material(tenant=self.tenant, name="Alkohol", kind=Material.Kind.SUPPORT, unit=self.unit, material_use=seed_use, phases=[inoculation_phase])
        MaterialBalance.objects.create(material=seed_white, on_hand=Decimal("100"), average_unit_cost=Decimal("8000"), inventory_value=Decimal("800000"))
        MaterialBalance.objects.create(material=seed_brown, on_hand=Decimal("100"), average_unit_cost=Decimal("8000"), inventory_value=Decimal("800000"))
        MaterialBalance.objects.create(material=support, on_hand=Decimal("100"), average_unit_cost=Decimal("1000"), inventory_value=Decimal("100000"))
        white = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        brown = Variety.objects.create(tenant=self.tenant, name="Tiram Coklat", code="tiram-coklat")
        self._make_logging_lot(number="LG-INOC-SERVICE", baglog_count=1000, mixing_cost="850000", logging_cost="0")
        machine = self._make_steamer(capacity=1000)
        from ..domain.production.sterilization import create_sterilization_run
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        run = create_inoculation_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), source_run_id=sterilized.pk,
            allocations=[
                {"variety_id": white.pk, "baglog_count": 600, "reject_count": 6, "seed_material_id": seed_white.pk, "seed_quantity": Decimal("12")},
                {"variety_id": brown.pk, "baglog_count": 400, "reject_count": 0, "seed_material_id": seed_brown.pk, "seed_quantity": Decimal("8")},
            ],
            material_lines=[(support, Decimal("40"))],
        )
        allocations = {row.variety_id: row for row in run.allocations.all()}
        self.assertEqual(run.run_number, f"IN-{timezone.localdate():%d%m%y}-01")
        self.assertEqual(run.baglog_count, 1000)
        self.assertEqual(run.good_count, 994)
        self.assertEqual(allocations[white.pk].source_cost, Decimal("510000.0000"))
        self.assertEqual(allocations[white.pk].seed_cost, Decimal("96000.0000"))
        self.assertEqual(allocations[white.pk].shared_material_cost, Decimal("23903.4205"))
        self.assertEqual(allocations[white.pk].cost_per_baglog, Decimal("1060.4435"))
        self.assertEqual(allocations[brown.pk].cost_per_baglog, Decimal("1050.2414"))
        self.assertEqual(sum(row.shared_material_cost for row in allocations.values()), Decimal("40000.0000"))
        self.assertEqual(MaterialBalance.objects.get(material=seed_white).on_hand, Decimal("88.0000"))
        self.assertEqual(MaterialBalance.objects.get(material=seed_brown).on_hand, Decimal("92.0000"))
        self.assertEqual(MaterialBalance.objects.get(material=support).on_hand, Decimal("60.0000"))
        self.assertEqual(MaterialMovement.objects.filter(note__contains=run.run_number, kind=MaterialMovement.Kind.CONSUMPTION).count(), 3)

    def test_ready_inoculation_machine_creates_energy_usage_snapshot(self):
        from ..domain.production.inoculation import create_inoculation_run
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed = create_material(tenant=self.tenant, name="Bibit Siap", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(
            material=seed, on_hand=Decimal("10"), average_unit_cost=Decimal("100"),
            inventory_value=Decimal("1000"),
        )
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Mesin", code="tiram-mesin")
        self._make_logging_lot(number="LG-INOC-MACHINE", baglog_count=10, mixing_cost="1000", logging_cost="0")
        steamer = self._make_steamer(capacity=10)
        source = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=steamer.pk, reject_count=0,
        )
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Inokulasi terpetakan",
            process_function=ProductionMachineCategory.ProcessFunction.INOCULATION,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-inokulasi", name="Listrik inokulasi", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("50"),
            effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Inokulator siap", category=ProductionMachine.Category.INOCULATION,
            category_config=category, configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_mode=ProductionMachine.EnergyMode.TARIFF, energy_type_config=energy,
            energy_consumption_per_hour=Decimal("2"), throughput_baglogs_per_hour=Decimal("100"),
        )

        run = create_inoculation_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            source_run_id=source.pk, machine_id=machine.pk,
            allocations=[{
                "variety_id": variety.pk, "baglog_count": 10, "reject_count": 0,
                "seed_material_id": seed.pk, "seed_quantity": Decimal("1"),
            }],
        )
        usage = run.machine_usages.get(machine=machine)
        self.assertEqual(run.machine_id, machine.pk)
        self.assertEqual(run.machine_overhead, Decimal("10.0000"))
        self.assertEqual(usage.process_function, ProductionMachineCategory.ProcessFunction.INOCULATION)
        self.assertEqual(usage.process_quantity, 10)
        self.assertEqual(usage.duration_hours, Decimal("0.10"))
        self.assertEqual(usage.energy_quantity, Decimal("0.2000"))
        self.assertEqual(usage.total_cost, Decimal("10.0000"))

    def test_inoculation_lot_stock_uses_variety_agnostic_racks_and_separate_transfers(self):
        from ..domain.inventory.baglog import move_baglog_to_rack, transfer_baglog_to_kumbung
        from ..domain.production.inoculation import create_inoculation_run
        from ..domain.production.sterilization import create_sterilization_run

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        seed = create_material(tenant=self.tenant, name="Bibit Putih", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=seed, on_hand=Decimal("10"), average_unit_cost=Decimal("100"), inventory_value=Decimal("1000"))
        self._make_logging_lot(number="LG-RACK-STOCK", baglog_count=10, mixing_cost="10000", logging_cost="0")
        machine = self._make_steamer(capacity=10)
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        run = create_inoculation_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), source_run_id=sterilized.pk,
            allocations=[{"variety_id": variety.pk, "baglog_count": 10, "reject_count": 0, "seed_material_id": seed.pk, "seed_quantity": Decimal("1")}],
        )
        allocation = run.allocations.get()
        self.assertEqual(allocation.lot_number, f"BG{self.tenant.pk}-{timezone.localdate():%d%m%y}-{allocation.pk}")
        unplaced = BaglogLocation.objects.get(tenant=self.tenant, name="Inkubasi — belum ditempatkan")
        incubation = BaglogLocation.objects.create(tenant=self.tenant, name="Ruang Inkubasi A", kind=BaglogLocation.Kind.INCUBATION)
        rack_a = BaglogRack.objects.create(tenant=self.tenant, location=incubation, name="Rak A")
        rack_b = BaglogRack.objects.create(tenant=self.tenant, location=incubation, name="Rak B", capacity=4)

        move_baglog_to_rack(tenant=self.tenant, user=self.owner, allocation_id=allocation.pk, target_rack_id=rack_a.pk, quantity=4)
        move_baglog_to_rack(
            tenant=self.tenant, user=self.owner, allocation_id=allocation.pk, source_rack_id=rack_a.pk,
            target_rack_id=rack_b.pk, quantity=3,
        )
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(allocation=allocation, location=incubation, rack=rack_a).values_list("quantity_delta", flat=True)), 1)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(allocation=allocation, location=incubation, rack=rack_b).values_list("quantity_delta", flat=True)), 3)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(allocation=allocation, location=unplaced, rack__isnull=True).values_list("quantity_delta", flat=True)), 6)
        with self.assertRaisesMessage(ValueError, "Stok lot"):
            move_baglog_to_rack(
                tenant=self.tenant, user=self.owner, allocation_id=allocation.pk, source_rack_id=rack_a.pk,
                target_rack_id=rack_b.pk, quantity=2,
            )
        foreign_location = BaglogLocation.objects.create(tenant=self.other_tenant, name="Ruang asing", kind=BaglogLocation.Kind.INCUBATION)
        foreign_rack = BaglogRack.objects.create(tenant=self.other_tenant, location=foreign_location, name="Rak asing")
        with self.assertRaisesMessage(ValueError, "Rak tidak aktif atau bukan milik tenant ini."):
            move_baglog_to_rack(tenant=self.tenant, user=self.owner, allocation_id=allocation.pk, target_rack_id=foreign_rack.pk, quantity=1)

        self.client.force_login(self.owner)
        rack_page = self.client.get(f"/production/baglog/racks/{rack_b.qr_token}/")
        self.assertEqual(rack_page.status_code, 200)
        self.assertContains(rack_page, allocation.lot_number)
        self.assertContains(rack_page, "Tiram Putih")
        self.assertEqual(self.client.get(f"/production/baglog/racks/{foreign_rack.qr_token}/").status_code, 404)
        stock_page = self.client.get("/production/baglog/stock/")
        self.assertEqual(stock_page.status_code, 200)
        self.assertContains(stock_page, allocation.lot_number)
        self.assertContains(stock_page, "Aksi Inkubasi")
        self.assertContains(stock_page, "Cari lot, varietas, ruang, atau rak")
        self.assertNotContains(stock_page, 'aria-label="Submodul Manajemen Baglog"')
        self.assertContains(stock_page, 'href="/production/baglog/incubation/"', html=False)
        self.assertContains(stock_page, 'href="/production/baglog/kumbung/"', html=False)
        self.assertContains(stock_page, 'href="/production/baglog/sales/"', html=False)
        filtered_page = self.client.get("/production/baglog/stock/?q=tidak-ada-lot-ini")
        self.assertEqual(filtered_page.status_code, 200)
        self.assertEqual(filtered_page.context["stock_rows"], [])
        self.assertContains(stock_page, 'id="baglog-incubation-modal"', html=False)
        self.assertContains(stock_page, 'data-transfer-field="process_date"', html=False)
        self.assertContains(stock_page, 'data-transfer-field="allocation"', html=False)
        self.assertContains(stock_page, 'data-transfer-field="quantity"', html=False)
        self.assertContains(stock_page, 'data-transfer-field="reject_count"', html=False)
        self.assertContains(stock_page, 'data-transfer-field="target_rack"', html=False)
        self.assertContains(stock_page, "Baglog rusak")
        self.assertNotContains(stock_page, "Rak asal")
        self.assertContains(stock_page, 'id="location-modal"', html=False)
        self.assertContains(stock_page, 'class="tab-button"', html=False)
        self.assertContains(stock_page, 'id="incubation-lots-tab"', html=False)
        self.assertContains(stock_page, 'id="incubation-racks-tab"', html=False)
        self.assertContains(stock_page, 'id="incubation-rooms-tab"', html=False)
        self.assertContains(stock_page, "Ruang Inkubasi")
        self.assertContains(stock_page, "Rak Inkubasi")
        self.assertContains(stock_page, f'/production/baglog/racks/{rack_b.qr_token}/')
        self.assertEqual(stock_page.context["location_form"]["kind"].value(), BaglogLocation.Kind.INCUBATION)
        incubation_location_response = self.client.post("/production/baglog/incubation/", {
            "action": "create_location_and_racks", "name": "Inkubasi Baru", "kind": BaglogLocation.Kind.INCUBATION,
            "racks-TOTAL_FORMS": "1", "racks-INITIAL_FORMS": "0",
            "racks-MIN_NUM_FORMS": "0", "racks-MAX_NUM_FORMS": "30",
            "racks-0-capacity": "20", "racks-0-DELETE": "",
        })
        self.assertRedirects(incubation_location_response, "/production/baglog/incubation/")
        self.assertTrue(BaglogLocation.objects.filter(tenant=self.tenant, name="Inkubasi Baru", kind=BaglogLocation.Kind.INCUBATION).exists())
        self.assertContains(self.client.get("/production/baglog/incubation/"), "Inkubasi Baru")
        kumbung_page = self.client.get("/production/baglog/kumbung/")
        self.assertContains(kumbung_page, 'id="location-modal"', html=False)
        self.assertEqual(
            [field for field in kumbung_page.context["rack_formset"].forms[0].fields if field != "DELETE"],
            ["capacity"], "Rak Kumbung baru tidak mengikat satu varietas.",
        )
        self.assertContains(kumbung_page, 'id="location-modal-title"', html=False)
        self.assertNotContains(stock_page, foreign_rack.name)

        location_response = self.client.post("/production/baglog/kumbung/", {
            "action": "create_location_and_racks", "name": "Saya", "kind": BaglogLocation.Kind.KUMBUNG,
            "racks-TOTAL_FORMS": "1", "racks-INITIAL_FORMS": "0",
            "racks-MIN_NUM_FORMS": "0", "racks-MAX_NUM_FORMS": "30",
            "racks-0-capacity": "5",
            "racks-0-DELETE": "",
        })
        self.assertRedirects(location_response, "/production/baglog/kumbung/")
        kumbung = BaglogLocation.objects.get(tenant=self.tenant, name="Saya")
        kumbung_rack = BaglogRack.objects.get(tenant=self.tenant, location=kumbung)
        self.assertEqual(kumbung.name, "Saya")
        self.assertEqual(kumbung_rack.code, "KU-SA001")
        self.assertContains(self.client.get("/production/baglog/kumbung/"), "Saya")
        self.assertEqual(kumbung_rack.capacity, 5)
        with self.assertRaisesMessage(ValueError, "Kode rak yang sudah diterbitkan tidak dapat diubah."):
            kumbung_rack.code = "KU-KA002"
            kumbung_rack.save()
        move_response = self.client.post(f"/production/baglog/racks/{rack_b.qr_token}/", {
            "allocation": str(allocation.pk), "target_rack": str(kumbung_rack.pk),
            "good_count": "1", "reject_count": "0",
        })
        self.assertRedirects(move_response, f"/production/baglog/racks/{rack_b.qr_token}/")
        with self.assertRaisesMessage(ValueError, "Kapasitas rak KU-SA001 tidak mencukupi."):
            move_baglog_to_rack(
                tenant=self.tenant, user=self.owner, allocation_id=allocation.pk,
                source_location_id=unplaced.pk, target_rack_id=kumbung_rack.pk, quantity=5,
            )
        rack_page = self.client.get(f"/production/baglog/racks/{kumbung_rack.qr_token}/")
        self.assertContains(rack_page, "KU-SA001")
        self.assertContains(rack_page, "1")
        self.assertNotContains(rack_page, "Transfer ke Kumbung")
        incubation_rack_page = self.client.get(f"/production/baglog/racks/{rack_b.qr_token}/")
        self.assertContains(incubation_rack_page, "Transfer ke Kumbung")
        self.assertContains(incubation_rack_page, "data:image/png;base64,")
        self.assertContains(incubation_rack_page, 'data-rack-qr-panel hidden', html=False)
        self.assertContains(incubation_rack_page, "Tampilkan QR-Code")
        to_kumbung_rack = BaglogRack.objects.create(
            tenant=self.tenant, location=BaglogLocation.objects.create(
                tenant=self.tenant, name="Kumbung Transfer", kind=BaglogLocation.Kind.KUMBUNG,
            ), name="KU-KU001", code="KU-KU001", capacity=5,
        )
        transfer_response = self.client.post(f"/production/baglog/racks/{rack_b.qr_token}/", {
            "allocation": str(allocation.pk), "target_rack": str(to_kumbung_rack.pk),
            "good_count": "1", "reject_count": "1",
        })
        self.assertEqual(transfer_response.status_code, 302, transfer_response.context["move_form"].errors if transfer_response.context else transfer_response.content[:500])
        rack_page = self.client.get(f"/production/baglog/racks/{rack_b.qr_token}/")
        self.assertContains(rack_page, "Rak kosong")
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(rack=rack_b).values_list("quantity_delta", flat=True)), 0)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(rack=to_kumbung_rack).values_list("quantity_delta", flat=True)), 1)
        self.assertEqual(
            sum(BaglogRackStockMovement.objects.filter(rack=rack_b, note="Reject saat transfer ke Kumbung").values_list("quantity_delta", flat=True)),
            -1,
        )
        move_to_incubation = self.client.post("/production/baglog/stock/", {
            "action": "move_to_incubation", "process_date": timezone.localdate().isoformat(),
            "allocation": str(allocation.pk), "target_rack": str(rack_b.pk),
            "quantity": "2", "reject_count": "1",
        })
        self.assertRedirects(move_to_incubation, "/production/baglog/incubation/")
        updated_incubation_page = self.client.get("/production/baglog/incubation/")
        self.assertContains(updated_incubation_page, 'data-available="4"', html=False)
        self.assertNotContains(updated_incubation_page, 'data-available="6"', html=False)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(
            allocation=allocation, location=unplaced, rack__isnull=True,
            note__contains="Reject saat transfer ke Inkubasi",
        ).values_list("quantity_delta", flat=True)), -1)
        rack_page = self.client.get(f"/production/baglog/racks/{rack_b.qr_token}/")
        self.assertContains(rack_page, allocation.lot_number)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(rack=rack_b).values_list("quantity_delta", flat=True)), 1)
        self.assertNotIn("variety", rack_page.context["move_form"].fields)
        self.assertEqual(
            rack_page.context["move_form"].fields["allocation"].label_from_instance(allocation),
            f"{allocation.lot_number} · {variety.name}",
        )
        self.assertContains(rack_page, "varietas mengikuti lot yang dipilih", html=False)

        brown = Variety.objects.create(tenant=self.tenant, name="Tiram Coklat", code="tiram-coklat")
        self._make_logging_lot(number="LG-RACK-BROWN", baglog_count=5, mixing_cost="5000", logging_cost="0")
        brown_sterilization = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=machine.pk, reject_count=0,
        )
        brown_run = create_inoculation_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            source_run_id=brown_sterilization.pk,
            allocations=[{"variety_id": brown.pk, "baglog_count": 5, "reject_count": 0,
                          "seed_material_id": seed.pk, "seed_quantity": Decimal("1")}],
        )
        brown_allocation = brown_run.allocations.get()
        rack_balance = sum(BaglogRackStockMovement.objects.filter(rack=rack_b).values_list("quantity_delta", flat=True))
        empty_rack_response = self.client.post(f"/production/baglog/racks/{rack_b.qr_token}/", {
            "allocation": str(allocation.pk), "target_rack": str(to_kumbung_rack.pk),
            "good_count": str(rack_balance), "reject_count": "0",
        })
        self.assertEqual(empty_rack_response.status_code, 302, empty_rack_response.context["move_form"].errors if empty_rack_response.context else empty_rack_response.content[:300])
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(rack=rack_b).values_list("quantity_delta", flat=True)), 0)
        self.assertEqual(BaglogRack.objects.get(pk=rack_b.pk).qr_token, rack_b.qr_token)
        move_baglog_to_rack(
            tenant=self.tenant, user=self.owner, allocation_id=brown_allocation.pk,
            target_rack_id=rack_b.pk, quantity=2,
        )
        rack_page = self.client.get(f"/production/baglog/racks/{rack_b.qr_token}/")
        self.assertContains(rack_page, "Tiram Coklat")
        with self.assertRaisesMessage(ValueError, f"Kapasitas rak {rack_b.code} tidak mencukupi."):
            move_baglog_to_rack(
                tenant=self.tenant, user=self.owner, allocation_id=brown_allocation.pk,
                target_rack_id=rack_b.pk, quantity=3,
            )
        transfer_baglog_to_kumbung(
            tenant=self.tenant, user=self.owner, allocation_id=brown_allocation.pk,
            source_rack_id=rack_b.pk, target_rack_id=to_kumbung_rack.pk, good_count=1,
        )
        kumbung_balances = {
            allocation_id: sum(BaglogRackStockMovement.objects.filter(
                allocation_id=allocation_id, rack=to_kumbung_rack,
            ).values_list("quantity_delta", flat=True))
            for allocation_id in (allocation.pk, brown_allocation.pk)
        }
        self.assertEqual(kumbung_balances, {allocation.pk: 2, brown_allocation.pk: 1})
        kumbung_page = self.client.get("/production/baglog/kumbung/")
        kumbung_rack_row = next(
            item for item in kumbung_page.context["kumbung_rack_rows"]
            if item.pk == to_kumbung_rack.pk
        )
        self.assertEqual(kumbung_rack_row.varieties_present, ["Tiram Coklat", "Tiram Putih"])
        self.assertContains(kumbung_page, "Tiram Coklat")
        self.assertContains(kumbung_page, "Tiram Putih")

    def test_inoculation_post_records_run_and_redirects_to_history(self):
        from pathlib import Path

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        variety_unused = Variety.objects.create(tenant=self.tenant, name="Tiram Coklat", code="tiram-coklat")
        seed = create_material(tenant=self.tenant, name="Bibit F2 Tiram Putih", unit=self.unit, material_use=use, phases=[phase], seed_variety=variety)
        unused_seed = create_material(tenant=self.tenant, name="Bibit F2 Tiram Coklat", unit=self.unit, material_use=use, phases=[phase], seed_variety=variety_unused)
        MaterialBalance.objects.create(material=seed, on_hand=Decimal("5"), average_unit_cost=Decimal("8000"), inventory_value=Decimal("40000"))
        MaterialBalance.objects.create(material=unused_seed, on_hand=Decimal("5"), average_unit_cost=Decimal("8000"), inventory_value=Decimal("40000"))
        self._make_logging_lot(number="LG-INOC-POST", baglog_count=10, mixing_cost="1000", logging_cost="0")
        machine = self._make_steamer(capacity=10)
        from ..domain.production.sterilization import create_sterilization_run
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/inoculation/")
        seed_field = page.context["form"][f"seed_material_{variety.pk}"]
        self.assertEqual(seed_field.value(), str(seed.pk))
        self.assertEqual(seed_field.field.widget.attrs["data-seed-locked"], "true")
        self.assertContains(page, f'name="seed_material_{variety.pk}" value="{seed.pk}"', html=False)
        self.assertContains(page, f'<select name="seed_material_{variety.pk}"', html=False)
        self.assertContains(page, 'data-inoculation-variety-cost=', html=False)
        self.assertContains(page, "Ringkasan Biaya Tahap Inokulasi")
        self.assertContains(page, "Biaya Tahap Sebelumnya")
        self.assertContains(page, "Belum diketahui")
        self.assertContains(page, "Rumus HPP: total biaya kumulatif sampai Inokulasi ÷ jumlah baglog baik.")
        self.assertContains(page, 'data-inoculation-seed-cost=', html=False)
        self.assertContains(page, 'data-inoculation-cost-per-baglog', html=False)
        self.assertContains(page, 'name="machine"', html=False)
        self.assertContains(page, "Biaya Overhead Bahan Pendukung")
        self.assertNotContains(page, "Overhead mesin tidak dibebankan")
        app_js = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        self.assertIn("const allocationCost=item.sourceCost+item.seedCost+shared+item.machineCost", app_js)
        self.assertIn("support:sharedMaterialCostScaled,machine:totalMachineCost", app_js)
        self.assertIn("totalSeedCost+=item.seedCost", app_js)
        self.assertIn("(totalCost+totalGood/2n)/totalGood", app_js)
        self.assertIn("`${this.formatRupiah(window.Angka.roundScaled(perGood,4))} / baglog baik`", app_js)
        self.assertNotIn(" / ${this.formatRupiah(window.Angka.roundScaled(allocationCost,4))} total", app_js)
        self.assertIn("maximumFractionDigits:0", app_js)
        self.assertContains(page, "Aksi Inokulasi")
        self.assertNotContains(page, "Pencatatan Inokulasi</h2>", html=False)
        response = self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation", "process_date": timezone.localdate().isoformat(),
            "source_run": sterilized.pk, f"variety_count_{variety.pk}": "10",
            f"variety_reject_{variety.pk}": "0", f"seed_material_{variety.pk}": seed.pk,
            f"seed_qty_{variety.pk}": "1,5",
            f"variety_count_{variety_unused.pk}": "0", f"variety_reject_{variety_unused.pk}": "0",
            f"seed_material_{variety_unused.pk}": unused_seed.pk, f"seed_qty_{variety_unused.pk}": "0",
        })
        self.assertRedirects(response, "/production/baglog/inoculation/")
        run = InoculationRun.objects.get(tenant=self.tenant)
        self.assertEqual(run.good_count, 10)
        self.assertEqual(run.allocations.get().seed_quantity, Decimal("1.5000"))
        allocation = run.allocations.get()
        self.assertEqual(allocation.lot_number, f"BG{self.tenant.pk}-{timezone.localdate():%d%m%y}-{allocation.pk}")
        self.assertContains(self.client.get("/production/baglog/inoculation/"), run.allocations.get().lot_number)

    def test_inoculation_run_accepts_multiple_sources_with_weighted_cost_and_tracks_each_lot(self):
        from ..domain.production.inoculation import create_inoculation_run
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import InoculationRunSource

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        seed = create_material(tenant=self.tenant, name="Bibit", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=seed, on_hand=Decimal("10"), average_unit_cost=Decimal("0"), inventory_value=Decimal("0"))
        self._make_logging_lot(number="LG-SOURCE-A", baglog_count=10, mixing_cost="10000", logging_cost="0")
        self._make_logging_lot(number="LG-SOURCE-B", baglog_count=10, mixing_cost="20000", logging_cost="0")
        machine = self._make_steamer(capacity=10)
        first = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        second = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        run = create_inoculation_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            source_runs=[
                {"source_run_id": first.pk, "baglog_count": 5},
                {"source_run_id": second.pk, "baglog_count": 5},
            ],
            allocations=[{"variety_id": variety.pk, "baglog_count": 10, "reject_count": 0, "seed_material_id": seed.pk, "seed_quantity": Decimal("1")}],
        )
        snapshots = list(InoculationRunSource.objects.filter(run=run).order_by("sterilization_run_id"))
        self.assertEqual(len(snapshots), 2)
        self.assertEqual([item.baglog_count for item in snapshots], [5, 5])
        self.assertEqual(run.allocations.get().source_cost, Decimal("15000.0000"))
        self.assertEqual(run.allocations.get().cost_per_baglog, Decimal("1500.0000"))
        with self.assertRaisesMessage(ValueError, "melebihi sisa 5"):
            create_inoculation_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                source_runs=[{"source_run_id": first.pk, "baglog_count": 6}, {"source_run_id": second.pk, "baglog_count": 4}],
                allocations=[{"variety_id": variety.pk, "baglog_count": 10, "reject_count": 0, "seed_material_id": seed.pk, "seed_quantity": Decimal("1")}],
            )

        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation", "process_date": timezone.localdate().isoformat(),
            "source_run": [str(first.pk), str(second.pk)],
            f"source_qty_{first.pk}": "4", f"source_qty_{second.pk}": "4",
            f"variety_count_{variety.pk}": "8", f"variety_reject_{variety.pk}": "0",
            f"seed_material_{variety.pk}": str(seed.pk), f"seed_qty_{variety.pk}": "1",
        })
        self.assertRedirects(response, "/production/baglog/inoculation/")
        self.assertEqual(InoculationRun.objects.filter(tenant=self.tenant).count(), 2)
        self.assertEqual(InoculationRunSource.objects.filter(run__tenant=self.tenant).count(), 4)

    def test_inoculation_run_stock_failure_rolls_back_run_allocations_and_source_use(self):
        from ..domain.production.inoculation import create_inoculation_run

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed = create_material(tenant=self.tenant, name="Bibit Stok Kurang", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=seed, on_hand=Decimal("1"), average_unit_cost=Decimal("100"), inventory_value=Decimal("100"))
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        self._make_logging_lot(number="LG-INOC-ROLLBACK", baglog_count=10, mixing_cost="1000", logging_cost="0")
        machine = self._make_steamer(capacity=10)
        from ..domain.production.sterilization import create_sterilization_run
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        with self.assertRaisesMessage(ValueError, "Stok bibit"):
            create_inoculation_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), source_run_id=sterilized.pk,
                allocations=[{"variety_id": variety.pk, "baglog_count": 10, "reject_count": 0, "seed_material_id": seed.pk, "seed_quantity": Decimal("2")}],
            )
        self.assertFalse(InoculationRun.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(MaterialBalance.objects.get(material=seed).on_hand, Decimal("1"))
        self.assertEqual(MaterialMovement.objects.filter(material=seed, kind=MaterialMovement.Kind.CONSUMPTION).count(), 0)
        self.client.force_login(self.owner)
        response = self.client.get("/production/baglog/inoculation/")
        self.assertEqual(response.context["available_by_run"][sterilized.pk], 10)

    def test_inoculation_rejects_cross_tenant_source_or_variety(self):
        from ..domain.production.inoculation import create_inoculation_run

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed = create_material(tenant=self.tenant, name="Bibit Lokal", unit=self.unit, material_use=use, phases=[phase])
        other_variety = Variety.objects.create(tenant=self.other_tenant, name="Jamur Lain", code="jamur-lain")
        self._make_logging_lot(number="LG-INOC-TENANT", baglog_count=10, mixing_cost="1000", logging_cost="0")
        machine = self._make_steamer(capacity=10)
        from ..domain.production.sterilization import create_sterilization_run
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=machine.pk, reject_count=0)
        with self.assertRaisesMessage(ValueError, "Jenis jamur tidak aktif atau bukan milik tenant ini"):
            create_inoculation_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), source_run_id=sterilized.pk,
                allocations=[{"variety_id": other_variety.pk, "baglog_count": 10, "reject_count": 0, "seed_material_id": seed.pk, "seed_quantity": Decimal("1")}],
            )

    def test_inoculation_rejects_foreign_or_wrong_category_machine(self):
        from ..domain.production.inoculation import create_inoculation_run

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed = create_material(tenant=self.tenant, name="Bibit Mesin Asing", unit=self.unit, material_use=use, phases=[phase])
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Mesin Asing", code="tiram-mesin-asing")
        self._make_logging_lot(number="LG-INOC-MACHINE-ASING", baglog_count=10, mixing_cost="1000", logging_cost="0")
        steamer = self._make_steamer(capacity=10)
        from ..domain.production.sterilization import create_sterilization_run
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=steamer.pk, reject_count=0)
        allocation = [{
            "variety_id": variety.pk, "baglog_count": 10, "reject_count": 0,
            "seed_material_id": seed.pk, "seed_quantity": Decimal("1"),
        }]
        foreign = ProductionMachine.objects.create(
            tenant=self.other_tenant, name="Laminar Asing", category=ProductionMachine.Category.INOCULATION,
        )
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/inoculation/")
        self.assertNotContains(page, foreign.name)
        with self.assertRaisesMessage(ValueError, "Mesin Inokulasi tidak aktif atau bukan milik tenant ini"):
            create_inoculation_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                source_run_id=sterilized.pk, allocations=allocation, machine_id=foreign.pk,
            )
        mixer = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer Bukan Inokulasi", category=ProductionMachine.Category.MIXER,
        )
        with self.assertRaisesMessage(ValueError, "Mesin Inokulasi tidak aktif atau bukan milik tenant ini"):
            create_inoculation_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                source_run_id=sterilized.pk, allocations=allocation, machine_id=mixer.pk,
            )

    def test_inoculation_preset_rejects_cross_tenant_material_and_operator_cannot_manage(self):
        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        local = create_material(tenant=self.tenant, name="Disinfektan Lokal", kind=Material.Kind.SUPPORT, unit=self.unit, material_use=use, phases=[phase])
        other_unit = self.other_tenant.units.get_or_create(code="kg", defaults={"name": "Kilogram"})[0]
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="inoculation", name="Inokulasi")
        foreign = create_material(tenant=self.other_tenant, name="Bibit Asing", unit=other_unit, material_use=other_use, phases=[other_phase])
        self.client.force_login(self.owner)
        denied = self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation_preset", "name": "Preset Silang", "standard_baglog_count": "100",
            "material_id_1": str(foreign.pk), "material_qty_1": "1",
        })
        self.assertEqual(denied.status_code, 200)
        self.assertTrue(denied.context["preset_modal_open"])
        self.assertFalse(InoculationPreset.objects.filter(tenant=self.tenant).exists())
        seed = create_material(tenant=self.tenant, name="Bibit F2", unit=self.unit, material_use=use, phases=[phase])
        raw_denied = self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation_preset", "name": "Preset Bibit", "standard_baglog_count": "100",
            "material_id_1": str(seed.pk), "material_qty_1": "1",
        })
        self.assertEqual(raw_denied.status_code, 200)
        self.assertTrue(raw_denied.context["preset_modal_open"])
        self.assertFalse(InoculationPreset.objects.filter(tenant=self.tenant).exists())
        valid = self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation_preset", "name": "Preset Operator", "standard_baglog_count": "50",
            "material_id_1": str(local.pk), "material_qty_1": "1",
        })
        self.assertRedirects(valid, "/production/baglog/inoculation/")
        operator = self.User.objects.create_user("inoculation-operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)
        self.assertEqual(self.client.post("/production/baglog/inoculation/", {
            "action": "save_inoculation_preset", "name": "Tak Sah", "standard_baglog_count": "1",
        }).status_code, 403)
