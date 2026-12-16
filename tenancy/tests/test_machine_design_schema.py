"""Tes lapisan skema aditif redesign Mesin dan Sterilisasi."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from .base import _TenantApplicationTestCase
from ..models import (
    EnergyType,
    EnergyTypeRate,
    MachineUsage,
    Material,
    MaterialMovement,
    MixingBatch,
    ProductionMachine,
    ProductionMachineCategory,
    SterilizationRun,
    UnitOfMeasure,
)


class MachineDesignSchemaTests(_TenantApplicationTestCase):
    def test_energy_types_are_tenant_scoped_and_stock_method_requires_matching_energy_material(self):
        energy_unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kWh", name="Kilowatt jam")
        energy_material = Material.objects.create(
            tenant=self.tenant, name="Listrik", kind=Material.Kind.ENERGY, unit=energy_unit,
        )
        stock_type = EnergyType.objects.create(
            tenant=self.tenant, code="listrik", name="Listrik PLN", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=energy_material,
        )
        self.assertEqual(stock_type.material_id, energy_material.pk)

        invalid = EnergyType(
            tenant=self.tenant, code="bahan-baku", name="Bukan energi", unit="kg",
            price_label="Rp/kg", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=self.material,
        )
        with self.assertRaises(ValidationError):
            invalid.save()

        other_energy_type = EnergyType(
            tenant=self.other_tenant, code="listrik", name="Listrik tenant lain", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=energy_material,
        )
        with self.assertRaises(ValidationError):
            other_energy_type.save()

    def test_tariff_rates_are_tenant_checked_and_append_only(self):
        energy_type = EnergyType.objects.create(
            tenant=self.tenant, code="gas", name="Gas", unit="kg", price_label="Rp/kg",
            cost_method=EnergyType.CostMethod.TARIFF,
        )
        rate = EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy_type, rate_per_unit=Decimal("12500"),
            effective_from=timezone.localdate(),
        )
        self.assertEqual(rate.rate_per_unit, Decimal("12500"))
        with self.assertRaises(ValueError):
            rate.save()
        with self.assertRaises(ValueError):
            rate.delete()

        invalid_rate = EnergyTypeRate(
            tenant=self.other_tenant, energy_type=energy_type, rate_per_unit=Decimal("13000"),
            effective_from=timezone.localdate(),
        )
        with self.assertRaises(ValidationError):
            invalid_rate.save()

    def test_tariff_usage_snapshots_quantity_and_calculated_cost(self):
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Mixer Tarif", process_function="mixing",
        )
        energy_type = EnergyType.objects.create(
            tenant=self.tenant, code="daya", name="Listrik", unit="kWh", price_label="Rp/kWh",
            cost_method=EnergyType.CostMethod.TARIFF,
        )
        rate = EnergyTypeRate.objects.create(
            tenant=self.tenant, energy_type=energy_type, rate_per_unit=Decimal("3.0000"),
            effective_from=timezone.localdate(),
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer Tarif", category=ProductionMachine.Category.MIXER,
            category_config=category, energy_type_config=energy_type,
            energy_mode=ProductionMachine.EnergyMode.TARIFF,
            configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_consumption_per_hour=Decimal("1.250000"),
            throughput_baglogs_per_hour=Decimal("50.0000"),
        )
        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
        )
        usage = MachineUsage.objects.create(
            tenant=self.tenant, machine=machine, mixing_batch=batch,
            process_function="mixing", process_date=batch.process_date,
            process_quantity=100, throughput_baglogs_per_hour=Decimal("50.0000"),
            machine_name=machine.name, category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.TARIFF,
            energy_type=energy_type, energy_type_name=energy_type.name, energy_unit=energy_type.unit,
            consumption_per_hour=Decimal("1.250000"), duration_hours=Decimal("2.00"),
            energy_quantity=Decimal("2.5000"), energy_rate=rate,
            rate_per_unit=rate.rate_per_unit, total_cost=Decimal("7.5000"),
        )
        self.assertEqual(usage.total_cost, Decimal("7.5000"))

        another_batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
        )
        invalid = MachineUsage(
            tenant=self.tenant, machine=machine, mixing_batch=another_batch,
            process_function="mixing", process_date=another_batch.process_date,
            process_quantity=100, throughput_baglogs_per_hour=Decimal("50.0000"),
            machine_name=machine.name, category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.TARIFF,
            energy_type=energy_type, energy_type_name=energy_type.name, energy_unit=energy_type.unit,
            consumption_per_hour=Decimal("1.250000"), duration_hours=Decimal("2.00"),
            energy_quantity=Decimal("2.5000"), energy_rate=rate,
            rate_per_unit=rate.rate_per_unit, total_cost=Decimal("7.4900"),
        )
        with self.assertRaises(ValidationError):
            invalid.save()

    def test_stock_material_usage_ties_cost_and_quantity_to_inventory_movement(self):
        energy_unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kWh", name="Kilowatt jam")
        energy_material = Material.objects.create(
            tenant=self.tenant, name="Listrik stok", kind=Material.Kind.ENERGY, unit=energy_unit,
        )
        energy_type = EnergyType.objects.create(
            tenant=self.tenant, code="listrik-stok", name="Listrik stok", unit="kWh",
            price_label="Rp/kWh", cost_method=EnergyType.CostMethod.STOCK_MATERIAL,
            material=energy_material,
        )
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Mixer Stok", process_function="mixing",
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer Stok", category=ProductionMachine.Category.MIXER,
            category_config=category, energy_type_config=energy_type,
            energy_mode=ProductionMachine.EnergyMode.STOCK_MATERIAL,
            configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_consumption_per_hour=Decimal("1.250000"),
            throughput_baglogs_per_hour=Decimal("50.0000"),
        )
        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
        )
        movement = MaterialMovement.objects.create(
            tenant=self.tenant, material=energy_material, kind="consumption",
            quantity_delta=Decimal("-2.5000"), unit_cost=Decimal("4.00000000"),
        )
        usage = MachineUsage.objects.create(
            tenant=self.tenant, machine=machine, mixing_batch=batch,
            process_function="mixing", process_date=batch.process_date,
            process_quantity=100, throughput_baglogs_per_hour=Decimal("50.0000"),
            machine_name=machine.name, category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.STOCK_MATERIAL,
            energy_type=energy_type, energy_type_name=energy_type.name, energy_unit=energy_type.unit,
            consumption_per_hour=Decimal("1.250000"), duration_hours=Decimal("2.00"),
            energy_quantity=Decimal("2.5000"), material=energy_material,
            material_movement=movement, material_name=energy_material.name, material_unit="kWh",
            material_average_unit_cost=Decimal("4.00000000"), total_cost=Decimal("10.0000"),
        )
        self.assertEqual(usage.material_movement.quantity_delta, Decimal("-2.5000"))
        self.assertEqual(usage.total_cost, Decimal("10.0000"))

    def test_machine_usage_requires_one_matching_ready_machine_and_document_and_is_immutable(self):
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Mixer horizontal", process_function="mixing",
        )
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer siap", category=ProductionMachine.Category.MIXER,
            category_config=category, configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
        )
        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
        )
        usage = MachineUsage.objects.create(
            tenant=self.tenant, machine=machine, mixing_batch=batch,
            process_function="mixing", process_date=batch.process_date, process_quantity=100,
            machine_name=machine.name, category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
        )
        self.assertEqual(usage.total_cost, Decimal("0"))

        second_machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer siap kedua", category=ProductionMachine.Category.MIXER,
            category_config=category, configuration_status=ProductionMachine.ConfigurationStatus.READY,
            energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
        )
        MachineUsage.objects.create(
            tenant=self.tenant, machine=second_machine, mixing_batch=batch,
            process_function="mixing", process_date=batch.process_date, process_quantity=100,
            machine_name=second_machine.name, category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
        )
        duplicate_machine_usage = MachineUsage(
            tenant=self.tenant, machine=machine, mixing_batch=batch,
            process_function="mixing", process_date=batch.process_date, process_quantity=100,
            machine_name=machine.name, category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
        )
        with self.assertRaises(ValidationError):
            duplicate_machine_usage.save()

        with self.assertRaises(ValueError):
            usage.save()
        with self.assertRaises(ValueError):
            usage.delete()

        invalid = MachineUsage(
            tenant=self.tenant, machine=machine, process_function="mixing",
            process_date=batch.process_date, process_quantity=100, machine_name=machine.name,
            category_name=category.name,
            energy_mode=ProductionMachine.EnergyMode.WITHOUT_ENERGY,
        )
        with self.assertRaises(ValidationError):
            invalid.save()

    def test_machine_category_function_cannot_change_after_it_is_used(self):
        category = ProductionMachineCategory.objects.create(
            tenant=self.tenant, name="Kategori Mixer", process_function="mixing",
        )
        ProductionMachine.objects.create(
            tenant=self.tenant, name="Mixer kategori", category=ProductionMachine.Category.MIXER,
            category_config=category,
        )
        category.process_function = ProductionMachineCategory.ProcessFunction.LOGGING
        with self.assertRaises(ValueError):
            category.save()

    def test_legacy_useful_life_years_are_kept_in_months_for_new_legacy_path_writes(self):
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mesin Masa Ekonomis", category=ProductionMachine.Category.MIXER,
            useful_life_years=8,
        )
        self.assertEqual(machine.useful_life_months, 96)
        zero = ProductionMachine.objects.create(
            tenant=self.tenant, name="Mesin Umur Legacy Nol", category=ProductionMachine.Category.MIXER,
            useful_life_years=0,
        )
        self.assertIsNone(zero.useful_life_months)

    def test_legacy_sterilization_run_duration_remains_nullable(self):
        machine = self._make_steamer(capacity=100)
        run = SterilizationRun.objects.create(
            tenant=self.tenant, machine=machine, steamer_capacity=100,
            effective_capacity=100, loaded_count=10, good_count=10,
        )
        self.assertIsNone(run.duration_hours)
