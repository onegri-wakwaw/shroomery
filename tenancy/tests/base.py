"""Fixture dan import umum untuk tes aplikasi tenancy.

Modul tes per domain memakai ``from .base import *`` agar model, helper,
dan utilitas tes tidak diduplikasi. Kelas dasar diawali garis bawah supaya
tidak dipungut sebagai kelas tes.
"""

from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from ..models import (
    BaglogInvoice, BaglogInvoiceLine, BaglogLocation, BaglogOrder, BaglogOrderLine, BaglogPayment, BaglogRack, BaglogRackStockMovement, BaglogReservation, BaglogReservationMovement, BaglogSalePrice, Customer, Feature, InoculationAllocation, InoculationPreset, InoculationPresetLine, InoculationPresetVersion, InoculationRun, InoculationRunMaterial, MachineEnergyRate, Material, MaterialBalance, MaterialMovement, MaterialPhase, MaterialUse, Membership,
    BaglogLogging, BaglogLoggingMaterial, MixingBatch, MixingRecipe, MixingRecipeLine, MixingRecipeVersion, Plan, PlanFeature, ProductionMachine, ProductionOverheadItem, ProductionOverheadPeriod, SterilizationInput, SterilizationRun, Subscription, Tenant, TenantCustomer, TenantFeatureAddon, UnitOfMeasure, Variety,
)
from ..services import feature_enabled
from ..domain.inventory.material_import import HEADERS, confirm_import, make_template, preview_workbook, sign_preview
from ..templatetags.querystring import querystring
from ..templatetags.number_format import angka_ringkas, rupiah


def create_material(*, phases=(), **kwargs):
    material = Material.objects.create(**kwargs)
    if phases:
        material.production_phases.set(phases)
    return material


class _TenantApplicationTestCase(TestCase):

    def setUp(self):
        call_command("seed_catalog", verbosity=0)
        self.User = get_user_model()
        self.owner = self.User.objects.create_user("owner", password="SecurePass123!")
        self.other_owner = self.User.objects.create_user("other-owner", password="SecurePass123!")
        self.platform = self.User.objects.create_superuser("platform", "platform@example.test", "SecurePass123!")
        self.tenant = Tenant.objects.create(name="Kebun Satu", slug="kebun-satu", status=Tenant.Status.ACTIVE)
        self.other_tenant = Tenant.objects.create(name="Kebun Dua", slug="kebun-dua", status=Tenant.Status.ACTIVE)
        Membership.objects.create(user=self.owner, tenant=self.tenant, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.other_owner, tenant=self.other_tenant, role=Membership.Role.OWNER)
        self.basic = Plan.objects.get(code=Plan.Code.BASIC)
        Subscription.objects.create(tenant=self.tenant, plan=self.basic, status=Subscription.Status.ACTIVE)
        Subscription.objects.create(tenant=self.other_tenant, plan=self.basic, status=Subscription.Status.ACTIVE)
        self.unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kg", name="Kilogram")
        self.material = create_material(tenant=self.tenant, name="Serbuk kayu", unit=self.unit)
        MaterialBalance.objects.create(
            material=self.material,
            on_hand=Decimal("5.0000"),
            average_unit_cost=Decimal("3000.00000000"),
            inventory_value=Decimal("15000.00000000"),
        )

    def _material_excel(self, data_rows):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Bahan"
        sheet.append(HEADERS)
        for row in data_rows:
            sheet.append(row)
        output = BytesIO()
        workbook.save(output)
        return output.getvalue()

    def _make_logging_lot(self, *, number, baglog_count, mixing_cost, logging_cost, process_date=None, tenant=None):
        tenant = tenant or self.tenant
        version, _ = self._make_mixing_recipe(tenant=tenant)
        batch = MixingBatch.objects.create(
            tenant=tenant, recipe_version=version, estimated_baglog_count=baglog_count,
            total_cost=Decimal(mixing_cost),
        )
        record = BaglogLogging.objects.create(
            tenant=tenant, log_number=number, process_date=process_date or timezone.localdate(),
            mixing_batch=batch, baglog_count=baglog_count,
            total_cost=Decimal(logging_cost), cost_per_baglog=Decimal(logging_cost) / Decimal(baglog_count),
        )
        return record

    def _make_steamer(self, *, tenant=None, capacity=400):
        tenant = tenant or self.tenant
        MachineEnergyRate.objects.get_or_create(
            tenant=tenant, energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            effective_from=timezone.localdate(), defaults={"rate_per_unit": Decimal("20")},
        )
        return ProductionMachine.objects.create(
            tenant=tenant, name="Steamer", category=ProductionMachine.Category.STEAMER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY, motor_power=Decimal("1"),
            standard_consumption=Decimal("10"), basis_baglogs=100, steamer_capacity=capacity,
        )

    def _make_ready_baglog_stock(self, *, count=100, process_date=None):
        from datetime import timedelta

        process_date = process_date or (timezone.localdate() - timedelta(days=45))
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Jual", code="tiram-jual", incubation_days=30)
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="inoculation", defaults={"name": "Inokulasi"})[0]
        seed = create_material(tenant=self.tenant, name="Bibit Jual", unit=self.unit, material_use=use, phases=[phase])
        machine = self._make_steamer(capacity=count)
        sterilized = SterilizationRun.objects.create(
            tenant=self.tenant, process_date=process_date, machine=machine,
            steamer_capacity=count, effective_capacity=count, loaded_count=count,
            good_count=count, total_cost=Decimal(count * 1000), cost_per_baglog=Decimal("1000"),
        )
        inoculation = InoculationRun.objects.create(
            tenant=self.tenant, process_date=process_date, source_run=sterilized,
            baglog_count=count, good_count=count,
        )
        allocation = InoculationAllocation.objects.create(
            run=inoculation, variety=variety, baglog_count=count, reject_count=0,
            good_count=count, seed_material=seed, seed_quantity=Decimal("1"),
            seed_unit_cost=Decimal("0"), seed_cost=Decimal("0"), source_cost=Decimal(count * 1000),
            shared_material_cost=Decimal("0"), total_cost=Decimal(count * 1000),
            reject_memo=Decimal("0"), cost_per_baglog=Decimal("1000"),
        )
        location = BaglogLocation.objects.create(tenant=self.tenant, name="Kumbung Jual", kind=BaglogLocation.Kind.KUMBUNG)
        rack = BaglogRack.objects.create(tenant=self.tenant, location=location, name="Rak Jual", capacity=count)
        from ..domain.inventory.baglog import move_baglog_to_rack
        move_baglog_to_rack(
            tenant=self.tenant, user=self.owner, allocation_id=allocation.pk,
            target_rack_id=rack.pk, quantity=count,
        )
        return variety, allocation, rack

    def _make_mixing_recipe(self, *, tenant=None, material=None):
        tenant = tenant or self.tenant
        suffix = Material.objects.filter(tenant=tenant).count()
        if material is None:
            use = tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
            phase = tenant.material_phases.get_or_create(code="mixing", defaults={"name": "Mixing"})[0]
            unit = self.unit if tenant == self.tenant else tenant.units.get_or_create(code="kg", defaults={"name": "Kilogram"})[0]
            material = create_material(
                tenant=tenant, name=f"Bahan Resep Mixing {suffix}", kind=Material.Kind.RAW,
                unit=unit, material_use=use, phases=[phase],
            )
        recipe = MixingRecipe.objects.create(tenant=tenant, name=f"Resep Batch {suffix}")
        version = MixingRecipeVersion.objects.create(
            recipe=recipe, version=1, standard_baglog_count=100,
            reference_material=material,
        )
        MixingRecipeLine.objects.create(version=version, material=material, quantity=Decimal("10"))
        return version, material
