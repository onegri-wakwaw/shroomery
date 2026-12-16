"""Verifikasi konversi umur ekonomis tanpa menebak data yang kosong."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class UsefulLifeMigrationTests(TransactionTestCase):
    migrate_from = ("tenancy", "0055_productionmachine_payment_type")
    migrate_to = ("tenancy", "0056_machine_energy_snapshot_schema")

    def setUp(self):
        super().setUp()
        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_from])
        old_apps = executor.loader.project_state([self.migrate_from]).apps
        Tenant = old_apps.get_model("tenancy", "Tenant")
        ProductionMachine = old_apps.get_model("tenancy", "ProductionMachine")
        tenant = Tenant.objects.create(name="Migrasi Umur", slug="migrasi-umur")
        ProductionMachine.objects.create(
            tenant=tenant, name="Mesin Delapan Tahun", category="mixer", useful_life_years=8,
        )
        ProductionMachine.objects.create(
            tenant=tenant, name="Mesin Belum Diketahui", category="mixer", useful_life_years=None,
        )
        ProductionMachine.objects.create(
            tenant=tenant, name="Mesin Umur Nol", category="mixer", useful_life_years=0,
        )

        executor = MigrationExecutor(connection)
        executor.migrate([self.migrate_to])
        new_apps = executor.loader.project_state([self.migrate_to]).apps
        self.Machine = new_apps.get_model("tenancy", "ProductionMachine")
        self.tenant_id = tenant.pk

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_years_convert_to_months_and_unknown_values_stay_null(self):
        known = self.Machine.objects.get(tenant_id=self.tenant_id, name="Mesin Delapan Tahun")
        unknown = self.Machine.objects.get(tenant_id=self.tenant_id, name="Mesin Belum Diketahui")
        invalid = self.Machine.objects.get(tenant_id=self.tenant_id, name="Mesin Umur Nol")
        self.assertEqual(known.useful_life_months, 96)
        self.assertIsNone(unknown.useful_life_months)
        self.assertIsNone(invalid.useful_life_months)
