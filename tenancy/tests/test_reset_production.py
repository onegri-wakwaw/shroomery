from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from ..domain.inventory.material_stock import post_material_movement
from ..models import (
    BaglogLogging,
    BaglogRackStockMovement,
    InoculationAllocation,
    InoculationRun,
    InoculationRunMaterial,
    Material,
    MaterialBalance,
    MaterialMovement,
    MixingBatch,
    MixingRecipe,
    MixingRecipeVersion,
    ProductionMachine,
    SterilizationInput,
    SterilizationRun,
    Tenant,
    UnitOfMeasure,
    Variety,
)


class KosongkanProduksiCommandTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Tenant Uji", slug="tenant-uji")
        self.unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kg", name="Kilogram")
        self.use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        self.phase_mixing = self.tenant.material_phases.create(code="mixing", name="Mixing")
        self.phase_logging = self.tenant.material_phases.create(code="logging", name="Logging")
        self.phase_sterilization = self.tenant.material_phases.create(code="sterilization", name="Sterilisasi")
        self.phase_inoculation = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")

        self.material = Material.objects.create(
            tenant=self.tenant, name="Bahan Uji", unit=self.unit,
            material_use=self.use,
        )
        self.material.production_phases.set([self.phase_mixing])
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.OPENING, quantity=Decimal("100"),
            unit_cost=Decimal("1000"), note="Saldo awal",
        )

        recipe = MixingRecipe.objects.create(tenant=self.tenant, name="Resep Uji")
        version = MixingRecipeVersion.objects.create(
            recipe=recipe, version=1, standard_baglog_count=10,
            reference_material=self.material,
        )
        self.mixing = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=10,
        )
        self.logging = BaglogLogging.objects.create(
            tenant=self.tenant, mixing_batch=self.mixing, baglog_count=10,
        )

        self.machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Steamer Uji",
            category=ProductionMachine.Category.STEAMER, steamer_capacity=10,
        )
        self.sterilization = SterilizationRun.objects.create(
            tenant=self.tenant, machine=self.machine, steamer_capacity=10,
            effective_capacity=10, loaded_count=10, reject_count=0, good_count=10,
        )
        SterilizationInput.objects.create(
            run=self.sterilization, logging=self.logging, loaded_count=10,
            reject_count=0, good_count=10, source_cost_per_baglog=Decimal("0"),
            input_cost=Decimal("0"),
        )

        self.variety = Variety.objects.create(tenant=self.tenant, name="Tiram Uji", code="tiram-uji")
        self.seed = Material.objects.create(
            tenant=self.tenant, name="Bibit Uji", unit=self.unit,
            material_use=self.use,
        )
        self.seed.production_phases.set([self.phase_inoculation])
        self.inoculation = InoculationRun.objects.create(
            tenant=self.tenant, source_run=self.sterilization,
            baglog_count=10, reject_count=0, good_count=10,
        )
        InoculationAllocation.objects.create(
            run=self.inoculation, variety=self.variety, baglog_count=10,
            reject_count=0, good_count=10, seed_material=self.seed,
            seed_quantity=Decimal("1"), seed_unit_cost=Decimal("1000"),
            seed_cost=Decimal("1000"), source_cost=Decimal("0"),
            shared_material_cost=Decimal("0"), total_cost=Decimal("1000"),
            reject_memo=Decimal("0"), cost_per_baglog=Decimal("100"),
        )

        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("2"),
            note=f"Pemakaian Mixing {self.mixing.batch_number}",
        )
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("3"),
            note=f"Pemakaian Logging {self.logging.log_number}",
        )
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("1"),
            note=f"Pemakaian Sterilisasi {self.sterilization.run_number}",
        )
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("1"),
            note=f"Bibit Inokulasi {self.inoculation.run_number} · {self.variety.name}",
        )

    def test_command_menghapus_empat_modul_dan_memulihkan_saldo_bahan(self):
        self.assertEqual(MaterialBalance.objects.get(material=self.material).on_hand, Decimal("93"))

        call_command("kosongkan_produksi", yes=True, stdout=StringIO())

        self.assertFalse(MixingBatch.objects.exists())
        self.assertFalse(BaglogLogging.objects.exists())
        self.assertFalse(SterilizationRun.objects.exists())
        self.assertFalse(InoculationRun.objects.exists())
        self.assertFalse(InoculationAllocation.objects.exists())
        self.assertFalse(InoculationRunMaterial.objects.exists())
        self.assertFalse(BaglogRackStockMovement.objects.exists())
        self.assertEqual(
            MaterialMovement.objects.filter(kind=MaterialMovement.Kind.CONSUMPTION).count(),
            0,
        )
        balance = MaterialBalance.objects.get(material=self.material)
        self.assertEqual(balance.on_hand, Decimal("100"))
        self.assertEqual(balance.inventory_value, Decimal("100000"))
        self.assertEqual(balance.average_unit_cost, Decimal("1000"))

    def test_command_tanpa_yes_hanya_pratinjau(self):
        call_command("kosongkan_produksi", stdout=StringIO())

        self.assertTrue(MixingBatch.objects.exists())
        self.assertTrue(BaglogLogging.objects.exists())
        self.assertTrue(SterilizationRun.objects.exists())
        self.assertTrue(InoculationRun.objects.exists())
        self.assertEqual(
            MaterialMovement.objects.filter(kind=MaterialMovement.Kind.CONSUMPTION).count(),
            4,
        )
