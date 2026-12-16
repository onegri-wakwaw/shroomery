"""Penyiapan produksi dan dashboard."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class SetupAndDashboardTests(_TenantApplicationTestCase):

    def test_production_setup_wizard_saves_each_step_and_completes(self):
        self.tenant.reviewed_at = timezone.now()
        self.tenant.save(update_fields=["reviewed_at"])
        self.client.force_login(self.owner)
        dashboard = self.client.get("/workspace/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "0 dari 4 langkah selesai")
        self.assertContains(dashboard, "Lanjutkan penyiapan")

        page = self.client.get("/settings/production-setup/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "LANGKAH 1 DARI 4")
        self.assertContains(page, 'data-open-on-load="true"')
        self.assertNotContains(page, "Tiram Coklat")

        saved_source = self.client.post("/settings/production-setup/", {
            "step": "1", "seed_sourcing": "purchased",
        })
        self.assertRedirects(saved_source, "/settings/production-setup/?step=2")
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.seed_sourcing, Tenant.SeedSourcing.PURCHASED)
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.VARIETIES)
        self.assertIsNone(self.tenant.production_setup_completed_at)

        varieties_page = self.client.get("/settings/production-setup/?step=2")
        self.assertEqual(varieties_page.status_code, 200)
        self.assertContains(varieties_page, "LANGKAH 2 DARI 4")
        self.assertContains(varieties_page, "Tiram Putih")
        self.assertContains(varieties_page, "Tiram Coklat")
        self.assertContains(varieties_page, "Jamur Kuping")
        self.assertContains(varieties_page, 'data-angka="int"')

        payload = {
            "step": "2",
            "varieties-TOTAL_FORMS": "3",
            "varieties-INITIAL_FORMS": "0",
            "varieties-MIN_NUM_FORMS": "0",
            "varieties-MAX_NUM_FORMS": "100",
            "varieties-0-selected": "on",
            "varieties-0-name": "Tiram Putih",
            "varieties-0-code": "tiram-putih",
            "varieties-0-incubation_days": "45",
            "varieties-1-name": "Tiram Coklat",
            "varieties-1-code": "tiram-coklat",
            "varieties-2-selected": "on",
            "varieties-2-name": "Jamur Lokal",
            "varieties-2-code": "jamur-lokal",
        }
        saved_varieties = self.client.post("/settings/production-setup/", payload)
        self.assertRedirects(saved_varieties, "/settings/production-setup/?step=3")
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.MATERIALS)
        self.assertIsNone(self.tenant.production_setup_completed_at)
        selected = list(Variety.objects.filter(tenant=self.tenant, is_active=True).order_by("code"))
        self.assertEqual([item.code for item in selected], ["jamur-lokal", "tiram-putih"])
        self.assertEqual(Variety.objects.get(tenant=self.tenant, code="tiram-putih").incubation_days, 45)
        self.assertIsNone(Variety.objects.get(tenant=self.tenant, code="jamur-lokal").incubation_days)

        materials_page = self.client.get("/settings/production-setup/?step=3")
        self.assertContains(materials_page, "Kesiapan bahan produksi")
        self.assertContains(materials_page, "Serbuk kayu")
        self.assertContains(materials_page, "Belum lengkap")

        saved_materials = self.client.post("/settings/production-setup/", {"step": "3"})
        self.assertRedirects(saved_materials, "/settings/production-setup/?step=4")
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.SUMMARY)

        summary = self.client.get("/settings/production-setup/?step=4")
        self.assertContains(summary, "Ringkasan penyiapan")
        self.assertContains(summary, "Membeli dari pemasok")
        self.assertContains(summary, "Tiram Putih")

        completed = self.client.post("/settings/production-setup/", {"step": "4", "action": "complete"})
        self.assertRedirects(completed, "/workspace/")
        self.tenant.refresh_from_db()
        self.assertIsNotNone(self.tenant.production_setup_completed_at)
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.SUMMARY)
        self.assertNotContains(self.client.get("/workspace/"), "langkah selesai")

    def test_production_setup_rejects_cross_tenant_or_duplicate_varieties_atomically(self):
        foreign = Variety.objects.create(tenant=self.other_tenant, name="Jamur Tetangga", code="jamur-tetangga")
        self.client.force_login(self.owner)
        payload = {
            "step": "2",
            "varieties-TOTAL_FORMS": "1",
            "varieties-INITIAL_FORMS": "0",
            "varieties-MIN_NUM_FORMS": "0",
            "varieties-MAX_NUM_FORMS": "100",
            "varieties-0-variety_id": str(foreign.pk),
            "varieties-0-selected": "on",
            "varieties-0-name": "Manipulasi",
            "varieties-0-code": "manipulasi",
        }
        response = self.client.post("/settings/production-setup/", payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Jenis jamur tidak ditemukan pada tenant ini.")
        self.assertFalse(Variety.objects.filter(tenant=self.tenant).exists())
        self.tenant.refresh_from_db()
        self.assertIsNone(self.tenant.production_setup_completed_at)

        payload = {
            "step": "2",
            "varieties-TOTAL_FORMS": "2",
            "varieties-INITIAL_FORMS": "0",
            "varieties-MIN_NUM_FORMS": "0",
            "varieties-MAX_NUM_FORMS": "100",
            "varieties-0-selected": "on",
            "varieties-0-name": "Tiram Putih",
            "varieties-0-code": "tiram-putih",
            "varieties-1-selected": "on",
            "varieties-1-name": "Jamur Duplikat",
            "varieties-1-code": "tiram-putih",
        }
        response = self.client.post("/settings/production-setup/", payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Variety.objects.filter(tenant=self.tenant).exists())
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.SEED_SOURCING)

    def test_production_setup_can_skip_varieties_but_blocks_completion(self):
        self.client.force_login(self.owner)
        self.client.post("/settings/production-setup/", {"step": "1", "seed_sourcing": "purchased"})
        skipped = self.client.post("/settings/production-setup/", {"step": "2", "action": "skip"})
        self.assertRedirects(skipped, "/settings/production-setup/?step=3")
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.MATERIALS)

        advanced = self.client.post("/settings/production-setup/", {"step": "3"})
        self.assertRedirects(advanced, "/settings/production-setup/?step=4")

        blocked = self.client.post("/settings/production-setup/", {"step": "4", "action": "complete"}, follow=True)
        self.assertEqual(blocked.redirect_chain[-1][0], "/settings/production-setup/?step=2")
        self.assertContains(blocked, "Pilih setidaknya satu jenis jamur")
        self.tenant.refresh_from_db()
        self.assertIsNone(self.tenant.production_setup_completed_at)
        self.assertFalse(Variety.objects.filter(tenant=self.tenant).exists())

    def test_variety_settings_saves_without_completing_the_wizard(self):
        self.client.force_login(self.owner)
        page = self.client.get("/settings/varieties/")
        self.assertContains(page, "Kelola jenis jamur yang dibudidayakan tenant")

        response = self.client.post("/settings/varieties/", {
            "varieties-TOTAL_FORMS": "1",
            "varieties-INITIAL_FORMS": "0",
            "varieties-MIN_NUM_FORMS": "0",
            "varieties-MAX_NUM_FORMS": "100",
            "varieties-0-selected": "on",
            "varieties-0-name": "Tiram Putih",
            "varieties-0-code": "tiram-putih",
        })
        self.assertRedirects(response, "/settings/varieties/")
        self.assertTrue(Variety.objects.filter(tenant=self.tenant, code="tiram-putih", is_active=True).exists())
        self.tenant.refresh_from_db()
        self.assertIsNone(self.tenant.production_setup_completed_at)
        self.assertEqual(self.tenant.production_setup_step, Tenant.SetupStep.SEED_SOURCING)

    def test_dashboard_checklist_counts_classified_materials(self):
        use = MaterialUse.objects.create(tenant=self.tenant, code=MaterialUse.Kind.BAGLOG, name="Baglog")
        phase = MaterialPhase.objects.create(tenant=self.tenant, code=MaterialPhase.Code.LOGGING, name="Logging")
        create_material(
            tenant=self.tenant, name="Cincin Baglog", unit=self.unit,
            kind=Material.Kind.RAW, material_use=use, phases=[phase],
        )
        Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        self.tenant.seed_sourcing = Tenant.SeedSourcing.PURCHASED
        self.tenant.reviewed_at = timezone.now()
        self.tenant.save(update_fields=["seed_sourcing", "reviewed_at"])
        self.client.force_login(self.owner)

        page = self.client.get("/workspace/")
        self.assertContains(page, "3 dari 4 langkah selesai")
        self.assertContains(page, "1 dari 2 bahan siap")
        self.assertContains(page, "Konfirmasi")

    def test_seed_sourcing_is_operational_setting_separate_from_package_entitlement(self):
        self.client.force_login(self.owner)
        url = "/settings/seed-production/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["seed_module_available"])
        self.assertContains(response, "Hak memakai fitur Produksi Bibit ditentukan oleh paket langganan.")
        self.assertContains(response, 'value="purchased"')
        self.assertNotContains(response, 'value="own"')
        response = self.client.post(url, {"save_seed_sourcing": "1", "seed_sourcing": "own"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("seed_sourcing", response.context["form"].errors)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.seed_sourcing, "")
        response = self.client.post(url, {"save_seed_sourcing": "1", "seed_sourcing": "purchased"})
        self.assertEqual(response.status_code, 302)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.seed_sourcing, Tenant.SeedSourcing.PURCHASED)

        pro = Plan.objects.get(code=Plan.Code.PRO)
        self.tenant.subscriptions.update(plan=pro)
        response = self.client.get(url)
        self.assertTrue(response.context["seed_module_available"])
        self.assertContains(response, 'value="own"')
        self.assertContains(response, 'value="both"')
        response = self.client.post(url, {"save_seed_sourcing": "1", "seed_sourcing": "both"})
        self.assertEqual(response.status_code, 302)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.seed_sourcing, Tenant.SeedSourcing.BOTH)

        material_uses = {option.code: option for option in self.tenant.material_uses.all()}
        response = self.client.post(url, {
            "save_material_uses": "1",
            f"material_use_{self.material.pk}": material_uses["both"].pk,
            f"production_phases_{self.material.pk}": [str(self.tenant.material_phases.get(code="mixing").pk)],
        })
        self.assertEqual(response.status_code, 302)
        self.material.refresh_from_db()
        self.assertEqual(self.material.material_use, material_uses["both"])
        self.assertEqual(set(self.material.production_phases.values_list("code", flat=True)), {"mixing"})
        self.client.force_login(self.other_owner)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["seed_module_available"])
        self.assertNotContains(response, 'value="own"')

    def test_dashboard_shows_baglog_readiness_alerts_when_feature_is_active(self):
        from datetime import date
        from types import SimpleNamespace
        from unittest.mock import patch

        allocation = SimpleNamespace(
            lot_number="BG-LOT-SIAP",
            variety=SimpleNamespace(name="Tiram Putih"),
        )
        rows = [{"allocation": allocation, "quantity": 12}]
        readiness = {
            "ready_date": date(2026, 11, 27),
            "days_until_ready": -1,
            "readiness_status": "ready",
        }
        self.client.force_login(self.owner)
        with patch("tenancy.domain.inventory.baglog.baglog_stock_rows", return_value=rows), patch(
            "tenancy.domain.inventory.baglog.baglog_readiness", return_value=readiness
        ):
            response = self.client.get("/workspace/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pengingat kesiapan baglog")
        self.assertContains(response, "BG-LOT-SIAP")
        self.assertContains(response, "Masa inkubasi terlewati")
        self.assertContains(response, "Buka Manajemen Baglog")
