"""Run sterilisasi dan alokasi biaya."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class SterilizationTests(_TenantApplicationTestCase):

    def test_sterilization_foundation_page_is_tenant_scoped_and_entitled(self):
        own_version, _ = self._make_mixing_recipe()
        own_batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=own_version, estimated_baglog_count=600,
        )
        other_version, _ = self._make_mixing_recipe(tenant=self.other_tenant)
        MixingBatch.objects.create(
            tenant=self.other_tenant, recipe_version=other_version, estimated_baglog_count=800,
        )

        self.client.force_login(self.owner)
        response = self.client.get("/production/baglog/sterilization/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["mixing_batch_count"], 1)
        self.assertEqual(response.context["logging_record_count"], 0)
        self.assertEqual(
            response.context["breadcrumbs"],
            ["Produksi", "Produksi Baglog", "Sterilisasi"],
        )
        self.assertContains(response, "Belum ada baglog Logging yang menunggu Sterilisasi")
        self.assertNotContains(response, 'data-modal-open="sterilization-run-modal"', html=False)
        self.assertNotContains(response, 'id="sterilization-run-modal"', html=False)
        self.assertContains(response, "Sterilisasi")
        self.assertNotContains(response, own_batch.batch_number)

        self.client.force_login(self.other_owner)
        other_response = self.client.get("/production/baglog/sterilization/")
        self.assertEqual(other_response.status_code, 200)
        self.assertEqual(other_response.context["mixing_batch_count"], 1)
        stranger = self.User.objects.create_user("sterilization-stranger", password="SecurePass123!")
        self.client.force_login(stranger)
        self.assertEqual(self.client.get("/production/baglog/sterilization/").status_code, 403)

    def test_sterilization_run_allocates_fifo_partial_lots_and_proportional_reject_with_cost_snapshot(self):
        from ..domain.production.sterilization import create_sterilization_run

        old = self._make_logging_lot(number="LG-OLD", baglog_count=200, mixing_cost="80000", logging_cost="20000")
        new = self._make_logging_lot(number="LG-NEW", baglog_count=600, mixing_cost="90000", logging_cost="27000")
        steamer = self._make_steamer(capacity=400)
        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=steamer.pk, reject_count=20,
        )

        self.assertEqual(run.run_number, f"ST-{timezone.localdate():%d%m%y}-01")
        self.assertEqual((run.steamer_capacity, run.effective_capacity, run.loaded_count), (400, 400, 400))
        self.assertEqual((run.reject_count, run.good_count), (20, 380))
        self.assertEqual(run.input_cost, Decimal("139000.0000"))
        self.assertEqual(run.direct_cost, Decimal("0.0000"))
        self.assertEqual(run.cost_per_baglog, Decimal("365.7895"))
        self.assertEqual(run.reject_memo, Decimal("6950.0000"))
        rows = list(run.inputs.all())
        self.assertEqual([(row.logging_id, row.loaded_count, row.reject_count, row.good_count) for row in rows], [
            (old.pk, 200, 10, 190), (new.pk, 200, 10, 190),
        ])
        self.assertEqual([row.source_cost_per_baglog for row in rows], [Decimal("500.0000"), Decimal("195.0000")])
        self.assertEqual(old.sterilization_inputs.get().loaded_count, 200)
        self.assertEqual(new.sterilization_inputs.get().loaded_count, 200)
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/sterilization/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual([(row["logging"].pk, row["remaining"]) for row in page.context["queue"]], [(new.pk, 400)])
        for heading in ("Tanggal", "Nomor Lot", "Sumber / Proses", "Jumlah Baglog", "Biaya Bahan", "Overhead Mesin", "HPP/baglog"):
            self.assertContains(page, f"<th>{heading}</th>", html=False)
        self.assertContains(page, run.run_number)

    def test_sterilization_run_is_partial_fifo_and_reject_validation_rolls_back(self):
        from ..domain.production.sterilization import create_sterilization_run

        old = self._make_logging_lot(number="LG-PARTIAL", baglog_count=50, mixing_cost="25000", logging_cost="0")
        steamer = self._make_steamer(capacity=400)
        with self.assertRaisesMessage(ValueError, "lebih kecil"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=steamer.pk, reject_count=50,
            )
        self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=steamer.pk, reject_count=0,
        )
        self.assertEqual((run.steamer_capacity, run.effective_capacity, run.loaded_count), (400, 50, 50))
        self.assertEqual(run.good_count, 50)
        self.assertEqual(old.sterilization_inputs.get().loaded_count, 50)
        self.client.force_login(self.owner)
        self.assertEqual(list(self.client.get("/production/baglog/sterilization/").context["queue"]), [])

    def test_sterilization_operator_can_replace_fifo_suggestion_with_a_partial_lot(self):
        from datetime import timedelta

        older_date = timezone.localdate() - timedelta(days=2)
        newer_date = timezone.localdate() - timedelta(days=1)
        old = self._make_logging_lot(
            number="LG-FIFO-SARAN", baglog_count=10, mixing_cost="1000", logging_cost="0",
            process_date=older_date,
        )
        selected = self._make_logging_lot(
            number="LG-OPERATOR-PILIH", baglog_count=12, mixing_cost="2400", logging_cost="0",
            process_date=newer_date,
        )
        machine = self._make_steamer(capacity=10)
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/sterilization/")
        suggestions = {row["logging"].pk: (row["selected"], row["quantity"]) for row in page.context["form"].source_rows}
        self.assertEqual(suggestions, {old.pk: (True, "10"), selected.pk: (False, "")})
        self.assertContains(page, "operator dapat memilih lot dan mengubah jumlah")
        self.assertContains(page, f'name="source_selected_{selected.pk}"', html=False)

        response = self.client.post("/production/baglog/sterilization/", {
            "action": "save_sterilization", "process_date": timezone.localdate().isoformat(),
            "machine": machine.pk, "reject_count": "1",
            f"source_selected_{selected.pk}": "1", f"source_quantity_{selected.pk}": "7",
        })
        self.assertRedirects(response, "/production/baglog/sterilization/")
        run = SterilizationRun.objects.get(tenant=self.tenant)
        self.assertEqual(run.loaded_count, 7)
        self.assertEqual(run.reject_count, 1)
        self.assertEqual(run.input_cost, Decimal("1400.0000"))
        self.assertEqual(run.cost_per_baglog, Decimal("233.3333"))
        self.assertEqual(list(run.inputs.values_list("logging_id", "loaded_count")), [(selected.pk, 7)])
        self.assertFalse(old.sterilization_inputs.exists())
        remaining = {row["logging"].pk: row["remaining"] for row in self.client.get("/production/baglog/sterilization/").context["queue"]}
        self.assertEqual(remaining, {old.pk: 10, selected.pk: 5})

    def test_sterilization_explicit_source_lines_reject_over_capacity_and_over_balance(self):
        from ..domain.production.sterilization import create_sterilization_run

        logging = self._make_logging_lot(number="LG-PILIH-VALIDASI", baglog_count=12, mixing_cost="1200", logging_cost="0")
        machine = self._make_steamer(capacity=10)
        with self.assertRaisesMessage(ValueError, "melebihi kapasitas Steamer 10"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=machine.pk, reject_count=0,
                source_lines=[{"logging_id": logging.pk, "loaded_count": 11}],
            )
        with self.assertRaisesMessage(ValueError, "melebihi sisa 12 baglog"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=machine.pk, reject_count=0,
                source_lines=[{"logging_id": logging.pk, "loaded_count": 13}],
            )
        self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(logging.sterilization_inputs.exists())

    def test_sterilization_rejects_cross_tenant_machine_and_source_lot(self):
        from ..domain.production.sterilization import create_sterilization_run

        local = self._make_logging_lot(number="LG-LOCAL", baglog_count=20, mixing_cost="1000", logging_cost="0")
        remote = self._make_logging_lot(number="LG-REMOTE", baglog_count=20, mixing_cost="1000", logging_cost="0", tenant=self.other_tenant)
        local_steamer = self._make_steamer(capacity=20)
        remote_steamer = self._make_steamer(tenant=self.other_tenant, capacity=20)
        with self.assertRaisesMessage(ValueError, "tidak tersedia"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=remote_steamer.pk, reject_count=0,
            )
        self.client.force_login(self.owner)
        post_response = self.client.post("/production/baglog/sterilization/", {
            "action": "save_sterilization", "process_date": timezone.localdate().isoformat(),
            "machine": local_steamer.pk, "reject_count": "0", "note": "",
            f"source_selected_{local.pk}": "1", f"source_quantity_{local.pk}": "20",
        })
        self.assertEqual(post_response.status_code, 302)
        run = SterilizationRun.objects.get(tenant=self.tenant)
        self.assertEqual([row.logging_id for row in run.inputs.all()], [local.pk])
        self.assertNotIn(remote.pk, list(run.inputs.values_list("logging_id", flat=True)))

    def test_sterilization_material_filter_is_tenant_use_and_phase_scoped(self):
        from ..domain.inventory.material_filters import sterilization_materials

        baglog = self.tenant.material_uses.create(code="baglog", name="Baglog")
        both = self.tenant.material_uses.create(code="both", name="Keduanya")
        sterilization = self.tenant.material_phases.create(code="sterilization", name="Sterilisasi")
        logging_phase = self.tenant.material_phases.create(code="logging", name="Logging")
        accepted = {
            create_material(tenant=self.tenant, name="Bahan Steril Baglog", unit=self.unit, material_use=baglog, phases=[sterilization]),
            create_material(tenant=self.tenant, name="Bahan Steril Keduanya", unit=self.unit, material_use=both, phases=[sterilization]),
        }
        create_material(tenant=self.tenant, name="Bahan Steril Kemasan", kind=Material.Kind.PACKAGING, unit=self.unit, material_use=baglog, phases=[sterilization])
        create_material(tenant=self.tenant, name="Bahan Fase Logging", unit=self.unit, material_use=baglog, phases=[logging_phase])
        create_material(tenant=self.tenant, name="Bahan Steril Tanpa Penggunaan", unit=self.unit, phases=[sterilization])
        create_material(tenant=self.tenant, name="Bahan Steril Nonaktif", unit=self.unit, material_use=baglog, phases=[sterilization], is_active=False)
        other_unit = self.other_tenant.units.get_or_create(code="kg", defaults={"name": "Kilogram"})[0]
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="sterilization", name="Sterilisasi")
        create_material(tenant=self.other_tenant, name="Bahan Tenant Lain", unit=other_unit, material_use=other_use, phases=[other_phase])

        self.assertEqual(set(sterilization_materials(self.tenant)), accepted)

    def test_sterilization_run_charges_energy_material_without_machine_overhead(self):
        from ..domain.production.sterilization import create_sterilization_run

        self._make_logging_lot(number="LG-FUEL", baglog_count=20, mixing_cost="1000", logging_cost="0")
        steamer = self._make_steamer(capacity=20)
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="sterilization", defaults={"name": "Sterilisasi"})[0]
        fuel = create_material(
            tenant=self.tenant, name="Solar Steamer", kind=Material.Kind.ENERGY,
            unit=self.unit, material_use=use, phases=[phase],
        )
        MaterialBalance.objects.create(
            material=fuel, on_hand=Decimal("10"),
            average_unit_cost=Decimal("7000"), inventory_value=Decimal("70000"),
        )
        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=steamer.pk, reject_count=0,
            material_lines=[(fuel, Decimal("2"))],
        )
        self.assertEqual(run.material_cost, Decimal("14000.0000"))
        self.assertEqual(run.direct_cost, Decimal("0.0000"))
        self.assertEqual(run.total_cost, Decimal("15000.0000"))
        self.assertEqual(run.cost_per_baglog, Decimal("750.0000"))
        self.assertEqual(run.materials.get().line_cost, Decimal("14000.0000"))

    def test_sterilization_form_consumes_phase_material_and_includes_cost_in_hpp(self):
        logging = self._make_logging_lot(number="LG-MATERIAL", baglog_count=50, mixing_cost="25000", logging_cost="0")
        machine = self._make_steamer(capacity=50)
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="sterilization", defaults={"name": "Sterilisasi"})[0]
        material = create_material(tenant=self.tenant, name="Kapur Sterilisasi", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=material, on_hand=Decimal("10"), average_unit_cost=Decimal("2000"), inventory_value=Decimal("20000"))
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/sterilization/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual({item["id"] for item in page.context["material_picker_options"]}, {material.pk})
        source_suggestion = page.context["form"].source_rows[0]
        self.assertEqual(source_suggestion["logging"].pk, logging.pk)
        self.assertTrue(source_suggestion["selected"])
        self.assertEqual(source_suggestion["quantity"], "50")
        self.assertEqual(source_suggestion["source_cost_per_baglog"], Decimal("500.0000"))
        self.assertContains(page, "Pemakaian Bahan Sterilisasi")
        self.assertContains(page, "Ringkasan Biaya Tahap Sterilisasi")
        self.assertContains(page, "Biaya energi hanya dihitung bila mesin sudah dipetakan")
        self.assertContains(page, 'role="tablist" aria-label="Data produksi Sterilisasi"', html=False)
        self.assertContains(page, 'role="tab" aria-controls="sterilization-queue-panel"', html=False)
        self.assertContains(page, 'role="tabpanel" aria-labelledby="sterilization-queue-tab"', html=False)
        self.assertContains(page, 'role="tabpanel" aria-labelledby="sterilization-history-tab"', html=False)
        self.assertContains(page, "Biaya Overhead Mesin", html=False)
        self.assertNotContains(page, "Tidak dibebankan pada tahap ini", html=False)
        self.assertContains(page, 'data-angka="qty"', html=False)
        self.assertContains(page, 'data-sterilization-reject="true"', html=False)
        self.assertNotContains(page, "name=\"note\"", html=False)
        self.assertNotContains(page, '<label for="id_note"', html=False)

        response = self.client.post("/production/baglog/sterilization/", {
            "action": "save_sterilization", "process_date": timezone.localdate().isoformat(),
            "machine": machine.pk, "reject_count": "5",
            f"source_selected_{logging.pk}": "1", f"source_quantity_{logging.pk}": "50",
            "material_id_1": str(material.pk), "material_qty_1": "2",
        })
        self.assertRedirects(response, "/production/baglog/sterilization/")
        run = SterilizationRun.objects.get(tenant=self.tenant)
        self.assertEqual(run.material_cost, Decimal("4000.0000"))
        self.assertEqual(run.direct_cost, Decimal("0.0000"))
        self.assertEqual(run.total_cost, Decimal("29000.0000"))
        self.assertEqual(run.cost_per_baglog, Decimal("644.4444"))
        self.assertEqual(run.duration_hours, Decimal("8.00"))
        snapshot = run.materials.get()
        self.assertEqual((snapshot.quantity, snapshot.unit_cost, snapshot.line_cost), (Decimal("2"), Decimal("2000"), Decimal("4000.0000")))
        movement = MaterialMovement.objects.get(material=material, kind=MaterialMovement.Kind.CONSUMPTION)
        self.assertEqual(movement.quantity_delta, Decimal("-2"))
        self.assertIn(run.run_number, movement.note)
        self.assertEqual(MaterialBalance.objects.get(material=material).on_hand, Decimal("8"))
        self.assertEqual(logging.sterilization_inputs.get().loaded_count, 50)

    def test_sterilization_material_stock_failure_rolls_back_run_and_queue(self):
        logging = self._make_logging_lot(number="LG-ROLLBACK", baglog_count=20, mixing_cost="10000", logging_cost="0")
        machine = self._make_steamer(capacity=20)
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="sterilization", defaults={"name": "Sterilisasi"})[0]
        material = create_material(tenant=self.tenant, name="Bahan Stok Kurang", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=material, on_hand=Decimal("1"), average_unit_cost=Decimal("500"), inventory_value=Decimal("500"))
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/sterilization/", {
            "action": "save_sterilization", "process_date": timezone.localdate().isoformat(),
            "machine": machine.pk, "reject_count": "0",
            f"source_selected_{logging.pk}": "1", f"source_quantity_{logging.pk}": "20",
            "material_id_1": str(material.pk), "material_qty_1": "2",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["modal_open"])
        self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(MaterialMovement.objects.filter(material=material, kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.assertEqual(logging.sterilization_inputs.count(), 0)
        self.assertContains(response, "Stok")

    def test_sterilization_rejects_material_from_wrong_phase_or_tenant(self):
        logging = self._make_logging_lot(number="LG-BAD-MATERIAL", baglog_count=20, mixing_cost="10000", logging_cost="0")
        machine = self._make_steamer(capacity=20)
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        logging_phase = self.tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        wrong_phase = create_material(tenant=self.tenant, name="Bahan Logging saja", unit=self.unit, material_use=use, phases=[logging_phase])
        other_unit = self.other_tenant.units.get_or_create(code="kg", defaults={"name": "Kilogram"})[0]
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="sterilization", name="Sterilisasi")
        remote = create_material(tenant=self.other_tenant, name="Bahan tenant lain", unit=other_unit, material_use=other_use, phases=[other_phase])
        self.client.force_login(self.owner)
        for material in (wrong_phase, remote):
            response = self.client.post("/production/baglog/sterilization/", {
                "action": "save_sterilization", "process_date": timezone.localdate().isoformat(),
                "machine": machine.pk, "reject_count": "0",
                f"source_selected_{logging.pk}": "1", f"source_quantity_{logging.pk}": "20",
                "material_id_1": material.pk, "material_qty_1": "1",
            })
            self.assertEqual(response.status_code, 200)
            self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(logging.sterilization_inputs.count(), 0)

    def test_partially_mapped_steamer_and_nonpositive_duration_are_rejected(self):
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import ProductionMachineCategory

        logging = self._make_logging_lot(number="LG-NEEDS-MAPPING", baglog_count=20, mixing_cost="1000", logging_cost="0")
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Steamer Belum Selesai", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Steamer Belum Selesai", category=ProductionMachine.Category.STEAMER,
            category_config=category, energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
            configuration_status=ProductionMachine.ConfigurationStatus.NEEDS_MAPPING, steamer_capacity=20,
        )

        with self.assertRaisesMessage(ValueError, "belum dipetakan"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=machine.pk, reject_count=0, duration_hours=Decimal("8.00"),
            )
        self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(logging.sterilization_inputs.count(), 0)

        ready_category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Steamer Siap", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        ready_machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Steamer Siap", category=ProductionMachine.Category.STEAMER,
            category_config=ready_category, energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
            configuration_status=ProductionMachine.ConfigurationStatus.READY, steamer_capacity=20,
        )
        with self.assertRaisesMessage(ValueError, "Durasi Sterilisasi harus lebih besar dari nol"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=ready_machine.pk, reject_count=0, duration_hours=Decimal("0"),
            )
        self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(logging.sterilization_inputs.count(), 0)

    def test_configured_tariff_steamer_snapshots_duration_energy_and_cost(self):
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import EnergyType, EnergyTypeRate, MachineUsage, ProductionMachineCategory

        self._make_logging_lot(number="LG-TARIFF", baglog_count=20, mixing_cost="1000", logging_cost="0")
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Autoclave", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="uap", name="Uap", unit="kg", price_label="Rp/kg uap",
            cost_method=EnergyType.CostMethod.TARIFF,
        )
        rate = EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("3000"),
            effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Autoclave Tarif", category=ProductionMachine.Category.STEAMER,
            category_config=category, energy_type_config=energy,
            energy_mode=ProductionMachine.EnergyMode.TARIFF,
            configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_consumption_per_hour=Decimal("2.000000"), steamer_capacity=20,
        )

        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=machine.pk, reject_count=0, duration_hours=Decimal("2.50"),
        )

        usage = MachineUsage.objects.get(sterilization_run=run, machine=machine)
        self.assertEqual(run.duration_hours, Decimal("2.50"))
        self.assertEqual(usage.energy_quantity, Decimal("5.0000"))
        self.assertEqual(usage.energy_rate_id, rate.pk)
        self.assertEqual(usage.rate_effective_from, rate.effective_from)
        self.assertEqual(usage.total_cost, Decimal("15000.0000"))
        self.assertEqual(run.direct_cost, Decimal("15000.0000"))
        self.assertEqual(run.material_cost, Decimal("0.0000"))
        self.assertEqual(run.total_cost, Decimal("16000.0000"))

    def test_configured_stock_steamer_consumes_energy_once_and_rolls_back_duplicates(self):
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import EnergyType, MachineUsage, ProductionMachineCategory

        self._make_logging_lot(number="LG-STOCK", baglog_count=20, mixing_cost="1000", logging_cost="0")
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Sterilisasi Stok", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        energy_material = create_material(
            tenant=self.tenant, name="Kayu Bakar", kind=Material.Kind.ENERGY, unit=self.unit,
        )
        MaterialBalance.objects.create(
            material=energy_material, on_hand=Decimal("20"),
            average_unit_cost=Decimal("12.50000000"), inventory_value=Decimal("250.00000000"),
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="kayu", name="Kayu Bakar", unit="kg",
            price_label="Biaya rata-rata (Rp/kg)", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=energy_material,
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Autoclave Stok", category=ProductionMachine.Category.STEAMER,
            category_config=category, energy_type_config=energy,
            energy_mode=ProductionMachine.EnergyMode.STOCK_MATERIAL,
            configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_consumption_per_hour=Decimal("2.250000"), steamer_capacity=20,
        )

        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=machine.pk, reject_count=0, duration_hours=Decimal("2.00"),
        )

        usage = MachineUsage.objects.get(sterilization_run=run, machine=machine)
        movement = usage.material_movement
        self.assertEqual(usage.energy_quantity, Decimal("4.5000"))
        self.assertEqual(movement.quantity_delta, Decimal("-4.5000"))
        self.assertEqual(usage.material_average_unit_cost, Decimal("12.50000000"))
        self.assertEqual(usage.total_cost, Decimal("56.2500"))
        self.assertEqual(run.material_cost, Decimal("56.2500"))
        self.assertEqual(run.direct_cost, Decimal("0.0000"))
        self.assertEqual(run.total_cost, Decimal("1056.2500"))
        self.assertEqual(MaterialBalance.objects.get(material=energy_material).on_hand, Decimal("15.5000"))

        self._make_logging_lot(number="LG-DUPLICATE", baglog_count=20, mixing_cost="1000", logging_cost="0")
        with self.assertRaisesMessage(ValueError, "tidak boleh ditambahkan lagi"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=machine.pk, reject_count=0, duration_hours=Decimal("2.00"),
                material_lines=[(energy_material, Decimal("1.0000"))],
            )
        self.assertEqual(SterilizationRun.objects.filter(tenant=self.tenant).count(), 1)
        self.assertEqual(MachineUsage.objects.filter(tenant=self.tenant).count(), 1)
        self.assertEqual(MaterialBalance.objects.get(material=energy_material).on_hand, Decimal("15.5000"))

    def test_configured_stock_steamer_shortage_rolls_back_run_and_queue(self):
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import EnergyType, ProductionMachineCategory

        logging = self._make_logging_lot(number="LG-ENERGY-LOW", baglog_count=20, mixing_cost="1000", logging_cost="0")
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Sterilisasi Stok Kurang", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        energy_material = create_material(
            tenant=self.tenant, name="Stok Kayu Kurang", kind=Material.Kind.ENERGY, unit=self.unit,
        )
        MaterialBalance.objects.create(
            material=energy_material, on_hand=Decimal("1"),
            average_unit_cost=Decimal("12.50000000"), inventory_value=Decimal("12.50000000"),
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="kayu-kurang", name="Kayu Bakar", unit="kg",
            price_label="Biaya rata-rata (Rp/kg)", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=energy_material,
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Autoclave Stok Kurang", category=ProductionMachine.Category.STEAMER,
            category_config=category, energy_type_config=energy,
            energy_mode=ProductionMachine.EnergyMode.STOCK_MATERIAL,
            configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_consumption_per_hour=Decimal("2.000000"), steamer_capacity=20,
        )

        with self.assertRaisesMessage(ValueError, "Stok Stok Kayu Kurang tidak mencukupi"):
            create_sterilization_run(
                tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                machine_id=machine.pk, reject_count=0, duration_hours=Decimal("2.00"),
            )

        self.assertFalse(SterilizationRun.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(logging.sterilization_inputs.count(), 0)
        self.assertEqual(MaterialBalance.objects.get(material=energy_material).on_hand, Decimal("1"))
        self.assertFalse(MaterialMovement.objects.filter(material=energy_material).exists())

    def test_configured_steamer_without_energy_still_snapshots_run_duration(self):
        from ..domain.production.sterilization import create_sterilization_run
        from ..models import MachineUsage, ProductionMachineCategory

        self._make_logging_lot(number="LG-NO-ENERGY", baglog_count=20, mixing_cost="1000", logging_cost="0")
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Steamer Tanpa Energi", process_function=ProductionMachineCategory.ProcessFunction.STERILIZATION,
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Steamer Tanpa Energi", category=ProductionMachine.Category.STEAMER,
            category_config=category, energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
            configuration_status=ProductionMachine.ConfigurationStatus.READY, steamer_capacity=20,
        )

        run = create_sterilization_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            machine_id=machine.pk, reject_count=0, duration_hours=Decimal("8.00"),
        )

        usage = MachineUsage.objects.get(sterilization_run=run, machine=machine)
        self.assertEqual(usage.energy_quantity, Decimal("0.0000"))
        self.assertEqual(usage.total_cost, Decimal("0.0000"))
        self.assertEqual(run.duration_hours, Decimal("8.00"))

    def test_sterilization_materials_accept_energy_and_mixing_rejects_it(self):
        from ..domain.inventory.material_filters import mixing_recipe_materials, sterilization_materials

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        sterilization_phase = self.tenant.material_phases.create(code="sterilization", name="Sterilisasi")
        mixing_phase = self.tenant.material_phases.create(code="mixing", name="Mixing")
        raw = create_material(
            tenant=self.tenant, name="Bahan Sterilisasi", kind=Material.Kind.RAW,
            unit=self.unit, material_use=use, phases=[sterilization_phase],
        )
        fuel = create_material(
            tenant=self.tenant, name="Solar Steamer", kind=Material.Kind.ENERGY,
            unit=self.unit, material_use=use, phases=[sterilization_phase],
        )
        mixing_material = create_material(
            tenant=self.tenant, name="Bahan Mixing", kind=Material.Kind.RAW,
            unit=self.unit, material_use=use, phases=[mixing_phase],
        )
        self.assertEqual(set(sterilization_materials(self.tenant)), {raw, fuel})
        self.assertEqual(set(mixing_recipe_materials(self.tenant)), {mixing_material})
