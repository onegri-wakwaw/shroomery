"""Logging baglog dan bahan pendukung."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class LoggingTests(_TenantApplicationTestCase):

    def test_logging_material_filter_matches_all_requested_criteria_and_tenant(self):
        from ..domain.inventory.material_filters import logging_materials

        baglog = self.tenant.material_uses.create(code="baglog", name="Baglog")
        both = self.tenant.material_uses.create(code="both", name="Keduanya")
        logging = self.tenant.material_phases.create(code="logging", name="Logging")
        mixing = self.tenant.material_phases.create(code="mixing", name="Mixing")
        accepted = [
            create_material(tenant=self.tenant, name="Bahan Logging", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog, phases=[logging]),
            create_material(tenant=self.tenant, name="Bahan Logging Keduanya", kind=Material.Kind.RAW, unit=self.unit, material_use=both, phases=[logging]),
            create_material(tenant=self.tenant, name="Majun Logging", kind=Material.Kind.SUPPORT, unit=self.unit, material_use=both, phases=[logging]),
        ]
        create_material(tenant=self.tenant, name="Kemasan Logging", kind=Material.Kind.PACKAGING, unit=self.unit, material_use=baglog, phases=[logging])
        create_material(tenant=self.tenant, name="Bahan Mixing", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog, phases=[mixing])
        create_material(tenant=self.tenant, name="Bahan tanpa penggunaan", kind=Material.Kind.RAW, unit=self.unit, phases=[logging])
        create_material(tenant=self.tenant, name="Bahan tanpa fase", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog)
        create_material(tenant=self.tenant, name="Bahan Logging nonaktif", kind=Material.Kind.RAW, unit=self.unit, material_use=baglog, phases=[logging], is_active=False)

        other_unit = self.other_tenant.units.create(code="kg", name="Kilogram")
        other_use = self.other_tenant.material_uses.create(code="baglog", name="Baglog")
        other_phase = self.other_tenant.material_phases.create(code="logging", name="Logging")
        create_material(tenant=self.other_tenant, name="Bahan Logging tenant lain", kind=Material.Kind.RAW, unit=other_unit, material_use=other_use, phases=[other_phase])

        self.assertEqual(set(logging_materials(self.tenant)), set(accepted))
        self.assertEqual(list(logging_materials(None)), [])

    def test_logging_post_uses_mixing_results_consumes_stock_and_snapshots_cost(self):
        from ..domain.inventory.material_filters import logging_materials

        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
            material_cost=Decimal("30000"), machine_overhead=Decimal("5000"), total_cost=Decimal("35000"),
        )
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        material = create_material(
            tenant=self.tenant, name="Plastik Logging", kind=Material.Kind.RAW,
            unit=self.unit, material_use=use, phases=[phase],
        )
        MaterialBalance.objects.create(material=material, on_hand=Decimal("10"), average_unit_cost=Decimal("2000"), inventory_value=Decimal("20000"))
        MachineEnergyRate.objects.create(
            tenant=self.tenant, energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            rate_per_unit=Decimal("20"), effective_from=timezone.localdate(),
        )
        press = ProductionMachine.objects.create(
            tenant=self.tenant, name="Press Logging Uji", category=ProductionMachine.Category.BAGLOG_PRESS,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power=Decimal("1"),
            standard_consumption=Decimal("10"), basis_baglogs=100,
        )
        ProductionMachine.objects.create(
            tenant=self.tenant, name="Press Tidak Dipakai", category=ProductionMachine.Category.BAGLOG_PRESS,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power=Decimal("1"),
            standard_consumption=Decimal("30"), basis_baglogs=100,
        )
        self.client.force_login(self.owner)
        self.client.force_login(self.other_owner)
        other_page = self.client.get("/production/baglog/logging/")
        self.assertEqual(other_page.status_code, 200)
        self.assertEqual(list(other_page.context["available_batches"]), [])
        self.assertEqual(list(other_page.context["logging_records"]), [])
        operator = self.User.objects.create_user("logging-viewer", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.VIEWER)
        self.client.force_login(operator)
        self.assertEqual(self.client.post("/production/baglog/logging/", {"action": "save_logging"}).status_code, 403)

        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/logging/")
        self.assertEqual(page.status_code, 200)
        self.assertEqual([item.pk for item in page.context["available_batches"]], [batch.pk])
        self.assertContains(page, "Catat Logging")
        self.assertEqual({item["id"] for item in page.context["material_picker_options"]}, {material.pk})
        self.assertContains(page, 'id="logging-batch-modal"', html=False)
        self.assertContains(page, 'data-angka="int"', html=False)
        self.assertContains(page, 'id="logging-batches"', html=False)
        self.assertContains(page, "hasil Mixing", html=False)
        self.assertNotContains(page, "data-validation-failed", html=False)
        self.assertNotContains(page, "data-logging-mixing-cost", html=False)
        self.assertContains(page, "data-logging-machine-cost-per-baglog", html=False)
        self.assertContains(page, "data-logging-machine-cost", html=False)
        self.assertContains(page, "Biaya Overhead Mesin", html=False)
        self.assertContains(page, "Biaya Tenaga Kerja", html=False)
        self.assertContains(page, "Belum diketahui", html=False)
        self.assertContains(page, "Biaya Tahap Sebelumnya", html=False)
        self.assertContains(page, "Ringkasan Biaya Tahap Logging", html=False)
        for heading in ("Tanggal", "Nomor Lot", "Sumber / Proses", "Jumlah Baglog", "Biaya Bahan", "Overhead Mesin", "HPP/baglog"):
            self.assertContains(page, f"<th>{heading}</th>", html=False)
        self.assertContains(page, 'updateLoggingCostPreview();', html=False)
        response = self.client.post("/production/baglog/logging/", {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(batch.pk), "baglog_count": "50",
            "material_id_1": str(material.pk), "material_qty_1": "2",
            "machine_ids": [str(press.pk)],
        })
        self.assertRedirects(response, "/production/baglog/logging/")
        record = BaglogLogging.objects.get(tenant=self.tenant)
        self.assertEqual(record.log_number, f"LG-{timezone.localdate():%d%m%y}-01")
        self.assertEqual(record.material_cost, Decimal("4000.0000"))
        self.assertEqual(record.machine_overhead, Decimal("100.0000"))
        self.assertEqual(record.total_cost, Decimal("4100.0000"))
        self.assertEqual(record.cost_per_baglog, Decimal("82.0000"))
        self.assertEqual(BaglogLoggingMaterial.objects.get(logging=record).unit_cost, Decimal("2000"))
        self.assertEqual(MaterialMovement.objects.filter(material=material, kind=MaterialMovement.Kind.CONSUMPTION, note__contains=record.log_number).count(), 1)
        self.assertEqual(list(MixingBatch.objects.filter(tenant=self.tenant).exclude(logging_record__isnull=False)), [])
        history = self.client.get("/production/baglog/logging/")
        self.assertContains(history, record.log_number)
        self.assertContains(history, batch.batch_number)
        self.assertContains(history, "Rp 4.000")
        self.assertContains(history, "Rp 82")

    def test_ready_logging_machine_creates_usage_snapshot(self):
        from ..domain.production.logging import create_baglog_logging
        from ..models import EnergyType, EnergyTypeRate, ProductionMachineCategory

        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
            total_cost=Decimal("30000"),
        )
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Press terpetakan", process_function=ProductionMachineCategory.ProcessFunction.LOGGING,
        )
        energy = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-press", name="Listrik press", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.TARIFF,
        )
        EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy, rate_per_unit=Decimal("300"),
            effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Press siap", category=ProductionMachine.Category.BAGLOG_PRESS,
            category_config=category, configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_mode=ProductionMachine.EnergyMode.TARIFF, energy_type_config=energy,
            energy_consumption_per_hour=Decimal("2"), throughput_baglogs_per_hour=Decimal("1000"),
        )

        record = create_baglog_logging(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            mixing_batch_id=batch.pk, baglog_count=50, material_lines=(), machine_ids=[machine.pk],
        )
        usage = record.machine_usages.get(machine=machine)
        self.assertEqual(record.machine_overhead, Decimal("30.0000"))
        self.assertEqual(record.total_cost, Decimal("30.0000"))
        self.assertEqual(usage.process_function, ProductionMachineCategory.ProcessFunction.LOGGING)
        self.assertEqual(usage.process_quantity, 50)
        self.assertEqual(usage.duration_hours, Decimal("0.05"))
        self.assertEqual(usage.energy_quantity, Decimal("0.1000"))
        self.assertEqual(usage.total_cost, Decimal("30.0000"))

    def test_logging_accepts_support_material_assigned_to_logging(self):
        from ..domain.production.logging import create_baglog_logging

        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=10,
            total_cost=Decimal("1000"),
        )
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        majun = create_material(
            tenant=self.tenant, name="Majun Pendukung", kind=Material.Kind.SUPPORT,
            unit=self.unit, material_use=use, phases=[phase],
        )
        MaterialBalance.objects.create(
            material=majun, on_hand=Decimal("10"), average_unit_cost=Decimal("100"),
            inventory_value=Decimal("1000"),
        )
        record = create_baglog_logging(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
            mixing_batch_id=batch.pk, baglog_count=10,
            material_lines=[(majun, Decimal("2"))],
        )
        self.assertEqual(record.material_cost, Decimal("200.0000"))
        self.assertEqual(record.cost_per_baglog, Decimal("20.0000"))
        self.assertTrue(MaterialMovement.objects.filter(
            material=majun, kind=MaterialMovement.Kind.CONSUMPTION,
            quantity_delta=Decimal("-2"),
        ).exists())

    def test_logging_rejects_insufficient_stock_without_partial_writes(self):
        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(tenant=self.tenant, recipe_version=version, estimated_baglog_count=10, total_cost=Decimal("100"))
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        material = create_material(tenant=self.tenant, name="Bahan Logging Kurang", unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=material, on_hand=Decimal("1"), average_unit_cost=Decimal("200"), inventory_value=Decimal("200"))
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/logging/", {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(batch.pk), "baglog_count": "5",
            "material_id_1": str(material.pk), "material_qty_1": "2",
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["modal_open"])
        self.assertFalse(BaglogLogging.objects.filter(tenant=self.tenant).exists())
        self.assertFalse(MaterialMovement.objects.filter(material=material, kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.assertContains(response, "Stok")

    def test_logging_rejects_duplicate_mixing_batch_and_cross_tenant_data(self):
        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(tenant=self.tenant, recipe_version=version, estimated_baglog_count=10, total_cost=Decimal("100"))
        logging_use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        logging_phase = self.tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        local_material = create_material(tenant=self.tenant, name="Bahan Logging", unit=self.unit, material_use=logging_use, phases=[logging_phase])
        MaterialBalance.objects.create(material=local_material, on_hand=Decimal("5"), average_unit_cost=Decimal("200"), inventory_value=Decimal("1000"))
        other_version, _ = self._make_mixing_recipe(tenant=self.other_tenant)
        other_batch = MixingBatch.objects.create(tenant=self.other_tenant, recipe_version=other_version, estimated_baglog_count=10)
        other_unit = self.other_tenant.units.get(code="kg")
        other_use = self.other_tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        other_phase = self.other_tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        other_material = create_material(tenant=self.other_tenant, name="Bahan Rahasia", unit=other_unit, material_use=other_use, phases=[other_phase])
        self.client.force_login(self.owner)

        cross_batch = self.client.post("/production/baglog/logging/", {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(other_batch.pk), "baglog_count": "5",
            "material_id_1": str(local_material.pk), "material_qty_1": "1",
        })
        self.assertEqual(cross_batch.status_code, 200)
        self.assertFalse(BaglogLogging.objects.filter(tenant=self.tenant).exists())

        invalid_material = self.client.post("/production/baglog/logging/", {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(batch.pk), "baglog_count": "5",
            "material_id_1": str(other_material.pk), "material_qty_1": "1",
        })
        self.assertEqual(invalid_material.status_code, 200)
        self.assertFalse(BaglogLogging.objects.filter(tenant=self.tenant).exists())

        self.client.post("/production/baglog/logging/", {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(batch.pk), "baglog_count": "5",
            "material_id_1": str(local_material.pk), "material_qty_1": "1",
        })
        self.assertEqual(BaglogLogging.objects.filter(tenant=self.tenant).count(), 1)
        duplicate = self.client.post("/production/baglog/logging/", {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(batch.pk), "baglog_count": "5",
            "material_id_1": str(local_material.pk), "material_qty_1": "1",
        }, follow=True)
        self.assertRedirects(duplicate, "/production/baglog/logging/")
        self.assertEqual(BaglogLogging.objects.filter(tenant=self.tenant).count(), 1)
        self.assertContains(duplicate, "Hasil Mixing ini sudah tercatat sebagai")

        raced_batch = MixingBatch.objects.create(tenant=self.tenant, recipe_version=version, estimated_baglog_count=10)

        def simulate_concurrent_save(**kwargs):
            BaglogLogging.objects.create(
                tenant=self.tenant, mixing_batch=raced_batch, baglog_count=5,
            )
            raise ValueError("Hasil Mixing ini sudah dicatat pada Logging.")

        with patch("tenancy.view_modules.production.logging.create_baglog_logging", side_effect=simulate_concurrent_save):
            raced = self.client.post("/production/baglog/logging/", {
                "action": "save_logging", "process_date": timezone.localdate().isoformat(),
                "mixing_batch_id": str(raced_batch.pk), "baglog_count": "5",
                "material_id_1": str(local_material.pk), "material_qty_1": "1",
            }, follow=True)
        self.assertRedirects(raced, "/production/baglog/logging/")
        self.assertContains(raced, "Hasil Mixing ini sudah tercatat sebagai")
        self.assertEqual(BaglogLogging.objects.filter(tenant=self.tenant).count(), 2)

        integrity_batch = MixingBatch.objects.create(tenant=self.tenant, recipe_version=version, estimated_baglog_count=10)
        from ..domain.production.logging import create_baglog_logging

        with patch.object(BaglogLogging.objects, "create", side_effect=IntegrityError("unrelated database constraint")):
            with self.assertRaisesMessage(ValueError, "Catatan Logging tidak dapat disimpan karena konflik data"):
                create_baglog_logging(
                    tenant=self.tenant, user=self.owner, process_date=timezone.localdate(),
                    mixing_batch_id=integrity_batch.pk, baglog_count=5,
                    material_lines=[(local_material, Decimal("1"))],
                )
        self.assertFalse(BaglogLogging.objects.filter(mixing_batch=integrity_batch).exists())
