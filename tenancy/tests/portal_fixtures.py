"""Fixture bersama tes Portal Pelanggan.

Pelanggan portal disetujui, satu lot siap panen, dan panen 50 kg dengan
HPP 700/kg. Dipakai oleh tes PR-2 (notifikasi + pembelian) dan PR-3
(pembayaran + histori) supaya angka acuan tidak diulang.
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from tenancy.domain.portal.accounts import (
    approve_portal_access,
    register_portal_account,
    request_tenant_access,
)
from tenancy.domain.production.harvest import create_harvest
from tenancy.models import (
    BaglogLocation,
    BaglogRack,
    InoculationAllocation,
    InoculationRun,
    MachineEnergyRate,
    MushroomSalePrice,
    Plan,
    ProductionMachine,
    ProductionOverheadPeriod,
    SterilizationRun,
    Subscription,
    TenantCustomer,
)

from .base import create_material

PASSWORD = "SecurePass123!"


class PortalShopMixin:
    """Fixture portal: pelanggan disetujui, satu lot, panen 50 kg."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.month_start = self.today.replace(day=1)
        self.premium = Plan.objects.get(code=Plan.Code.PREMIUM)
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.premium)
        Subscription.objects.filter(tenant=self.other_tenant).update(plan=self.premium)

        self.account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )
        self.access = request_tenant_access(
            customer=self.account.customer, tenant_slug=self.tenant.slug,
        )
        approve_portal_access(
            tenant=self.tenant, access_id=self.access.pk, user=self.owner,
        )
        self.link = TenantCustomer.objects.get(
            tenant=self.tenant, customer=self.account.customer,
        )

        self.variety, self.allocation, self.rack = self._make_ready_baglog_stock(count=100)
        ProductionOverheadPeriod.objects.create(
            tenant=self.tenant,
            period=(self.month_start - timedelta(days=1)).replace(day=1),
            scope=ProductionOverheadPeriod.Scope.FRUITING,
            status=ProductionOverheadPeriod.Status.FINAL,
            total_cost=Decimal("50000.0000"),
            rate_per_kg=Decimal("500.00000000"),
            harvest_kg_total=Decimal("100.0000"),
            finalized_by=self.owner,
        )
        MushroomSalePrice.objects.create(
            tenant=self.tenant, variety=self.variety,
            price_per_kg=Decimal("25000.00"), effective_from=self.today,
        )
        self.harvest = create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=self.allocation.pk, rack_id=self.rack.pk,
            harvest_date=self.today, quantity_kg=Decimal("50"), baglogs_retired=10,
        )

    def _make_steamer_named(self, name):
        """Mesin sterilizer dengan nama unik (dipakai lot tambahan)."""
        MachineEnergyRate.objects.get_or_create(
            tenant=self.tenant,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            effective_from=timezone.localdate(),
            defaults={"rate_per_unit": Decimal("20")},
        )
        return ProductionMachine.objects.create(
            tenant=self.tenant, name=name,
            category=ProductionMachine.Category.STEAMER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            motor_power=Decimal("1"), standard_consumption=Decimal("10"),
            basis_baglogs=100, steamer_capacity=100,
        )

    def _make_extra_lot(self, *, rack_name, process_date):
        """Buat lot tambahan untuk jenis yang sama (dipakai tes FIFO)."""
        from tenancy.domain.inventory.baglog import move_baglog_to_rack

        use = self.tenant.material_uses.get_or_create(
            code="baglog", defaults={"name": "Baglog"},
        )[0]
        phase = self.tenant.material_phases.get_or_create(
            code="inoculation", defaults={"name": "Inokulasi"},
        )[0]
        seed = create_material(
            tenant=self.tenant, name=f"Bibit {rack_name}", unit=self.unit,
            material_use=use, phases=[phase],
        )
        machine = self._make_steamer_named(f"Steamer {rack_name}")
        sterilized = SterilizationRun.objects.create(
            tenant=self.tenant, process_date=process_date, machine=machine,
            steamer_capacity=100, effective_capacity=100, loaded_count=100,
            good_count=100, total_cost=Decimal("100000"), cost_per_baglog=Decimal("1000"),
        )
        inoculation = InoculationRun.objects.create(
            tenant=self.tenant, process_date=process_date, source_run=sterilized,
            baglog_count=100, good_count=100,
        )
        allocation = InoculationAllocation.objects.create(
            run=inoculation, variety=self.variety, baglog_count=100, reject_count=0,
            good_count=100, seed_material=seed, seed_quantity=Decimal("1"),
            seed_unit_cost=Decimal("0"), seed_cost=Decimal("0"),
            source_cost=Decimal("100000"), shared_material_cost=Decimal("0"),
            total_cost=Decimal("100000"), reject_memo=Decimal("0"),
            cost_per_baglog=Decimal("1000"),
        )
        location = BaglogLocation.objects.get_or_create(
            tenant=self.tenant, name="Kumbung Jual", kind=BaglogLocation.Kind.KUMBUNG,
        )[0]
        rack = BaglogRack.objects.create(
            tenant=self.tenant, location=location, name=rack_name, capacity=100,
        )
        move_baglog_to_rack(
            tenant=self.tenant, user=self.owner, allocation_id=allocation.pk,
            target_rack_id=rack.pk, quantity=100,
        )
        return allocation, rack

    def _other_portal_customer(self, *, name="Pelanggan Dua"):
        """Pelanggan portal lain pada tenant yang sama."""
        account = register_portal_account(
            name=name, email=f"{name.lower().replace(' ', '-')}@contoh.test", password=PASSWORD,
        )
        access = request_tenant_access(
            customer=account.customer, tenant_slug=self.tenant.slug,
        )
        approve_portal_access(
            tenant=self.tenant, access_id=access.pk, user=self.owner,
        )
        return account

    def _purchase(
        self, *, quantity_kg=Decimal("12"), payment_method="transfer",
        customer_link=None, user=None,
    ):
        from tenancy.domain.portal.purchases import purchase_portal_mushroom

        return purchase_portal_mushroom(
            tenant=self.tenant,
            customer_link=customer_link or self.link,
            user=user or self.account.user,
            lines=[{"variety_id": self.variety.pk, "quantity_kg": quantity_kg}],
            payment_method=payment_method,
        )
