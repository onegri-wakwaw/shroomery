"""Tes pencatatan panen jamur segar dan pool overhead fruiting.

Angka utama memakai hitungan tangan: panen 50 kg, 10 baglog diafkir dengan
HPP baglog Rp 1.000, tarif fruiting final bulan sebelumnya Rp 500/kg.

    Biaya baglog  = 10 × 1.000            = Rp 10.000
    Biaya fruiting = 50 kg × 500/kg       = Rp 25.000
    Total biaya panen                     = Rp 35.000
    HPP per kg      = 35.000 / 50 kg      = Rp 700/kg
"""

from datetime import date, timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from .base import *  # noqa: F401,F403
from .base import _TenantApplicationTestCase

from finance.models import JournalEntry
from tenancy.domain.production.harvest import create_harvest, kumbung_lot_options
from tenancy.domain.production.overhead import close_fruiting_month, fruiting_provisional
from tenancy.models import (
    BaglogRackStockMovement,
    Harvest,
    HarvestCostAdjustment,
    Membership,
    ProductionOverheadItem,
    ProductionOverheadPeriod,
)


class MushroomHarvestTests(_TenantApplicationTestCase):
    """Hitungan tangan, jurnal, dan penjaga data panen."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.month_start = self.today.replace(day=1)
        self.url = reverse("harvest-home")
        _, self.allocation, self.rack = self._make_ready_baglog_stock(count=100)
        self.previous_period = ProductionOverheadPeriod.objects.create(
            tenant=self.tenant,
            period=(self.month_start - timedelta(days=1)).replace(day=1),
            scope=ProductionOverheadPeriod.Scope.FRUITING,
            status=ProductionOverheadPeriod.Status.FINAL,
            total_cost=Decimal("50000.0000"),
            rate_per_kg=Decimal("500.00000000"),
            harvest_kg_total=Decimal("100.0000"),
            finalized_by=self.owner,
        )

    def _harvest(self, **overrides):
        data = {
            "tenant": self.tenant,
            "user": self.owner,
            "allocation_id": self.allocation.pk,
            "rack_id": self.rack.pk,
            "harvest_date": self.today,
            "quantity_kg": Decimal("50"),
            "baglogs_retired": 10,
        }
        data.update(overrides)
        return create_harvest(**data)

    def _rack_balance(self, rack=None, allocation=None):
        return sum(
            BaglogRackStockMovement.objects.filter(
                rack=rack or self.rack,
                allocation=allocation or self.allocation,
            ).values_list("quantity_delta", flat=True)
        )

    def test_harvest_converts_baglog_cost_and_fruiting_overhead(self):
        harvest = self._harvest()

        self.assertEqual(harvest.baglogs_retired, 10)
        self.assertEqual(harvest.baglog_cost_converted, Decimal("10000.0000"))
        self.assertEqual(harvest.oh_per_kg, Decimal("500.00000000"))
        self.assertEqual(harvest.harvest_cost_total, Decimal("35000.0000"))
        self.assertEqual(harvest.cost_per_kg, Decimal("700.00000000"))
        self.assertEqual(harvest.oh_source_period_id, self.previous_period.pk)
        self.assertEqual(self._rack_balance(), 90)

    def test_harvest_without_provisional_rate_has_no_fruiting_cost(self):
        ProductionOverheadPeriod.objects.filter(pk=self.previous_period.pk).delete()

        harvest = self._harvest(baglogs_retired=0, quantity_kg=Decimal("12.5"))

        self.assertEqual(harvest.baglog_cost_converted, Decimal("0.0000"))
        self.assertEqual(harvest.oh_per_kg, Decimal("0.00000000"))
        self.assertEqual(harvest.harvest_cost_total, Decimal("0.0000"))
        self.assertIsNone(harvest.oh_source_period_id)

    def test_harvest_posts_capitalisation_journal(self):
        harvest = self._harvest()

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_harvest", source_id=str(harvest.pk),
        )
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.HARVEST)
        self.assertEqual(entry.source_key, f"mushroom_harvest:{harvest.pk}")
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1330"].debit, Decimal("35000.00"))
        self.assertEqual(lines["1320"].credit, Decimal("10000.00"))
        self.assertEqual(lines["1340"].credit, Decimal("25000.00"))
        self.assertEqual(entry.total_debit, entry.total_credit)

    def test_harvest_journal_is_idempotent_for_same_source_key(self):
        harvest = self._harvest()

        from finance.mushroom import post_harvest_journal

        entry = post_harvest_journal(tenant=self.tenant, harvest=harvest, user=self.owner)

        self.assertEqual(entry.pk, JournalEntry.objects.get(source_key=f"mushroom_harvest:{harvest.pk}").pk)
        self.assertEqual(JournalEntry.objects.filter(source_key=f"mushroom_harvest:{harvest.pk}").count(), 1)

    def test_harvest_rejects_non_positive_quantity(self):
        with self.assertRaisesMessage(ValueError, "lebih besar dari nol"):
            self._harvest(quantity_kg=Decimal("0"))

        self.assertFalse(Harvest.objects.filter(tenant=self.tenant).exists())

    def test_harvest_rejects_retirement_above_rack_balance(self):
        with self.assertRaisesMessage(ValueError, "melebihi saldo lot"):
            self._harvest(baglogs_retired=101)

        self.assertFalse(Harvest.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(self._rack_balance(), 100)

    def test_harvest_rejects_rack_outside_kumbung(self):
        incubation = self.tenant.baglog_locations.create(
            name="Inkubasi Uji", kind="incubation",
        )
        from tenancy.models import BaglogRack

        rack = BaglogRack.objects.create(
            tenant=self.tenant, location=incubation, name="Rak Inkubasi Uji", capacity=10,
        )

        with self.assertRaisesMessage(ValueError, "rak Kumbung"):
            self._harvest(rack_id=rack.pk)

    def test_harvest_is_isolated_between_tenants(self):
        with self.assertRaisesMessage(ValueError, "Rak tidak tersedia"):
            self._harvest(tenant=self.other_tenant)

        self.assertFalse(Harvest.objects.filter(tenant=self.other_tenant).exists())
        self.assertEqual(self._rack_balance(), 100)

    def test_other_tenant_page_does_not_show_harvest(self):
        self._harvest()
        self.client.force_login(self.other_owner)

        page = self.client.get(self.url)

        self.assertEqual(page.status_code, 200)
        self.assertEqual(list(page.context["harvests"]), [])
        self.assertEqual(page.context["summary"]["count"], 0)

    def test_harvest_page_requires_feature_entitlement(self):
        PlanFeature.objects.filter(
            plan=self.basic, feature__code="mushroom-harvest",
        ).delete()
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_harvest_page_lists_lot_options_from_kumbung_rack(self):
        options = kumbung_lot_options(self.tenant)

        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["allocation_id"], self.allocation.pk)
        self.assertEqual(options[0]["balance"], 100)

    def test_post_harvest_from_page_records_and_redirects(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "save_harvest",
            "pair": f"{self.rack.pk}:{self.allocation.pk}",
            "harvest_date": self.today.isoformat(),
            "quantity_kg": "50",
            "baglogs_retired": "10",
            "price_per_kg": "25.000",
            "note": "Panen flush pertama",
        })

        self.assertEqual(response.status_code, 302)
        harvest = Harvest.objects.get(tenant=self.tenant)
        self.assertEqual(harvest.quantity_kg, Decimal("50.0000"))
        self.assertEqual(harvest.baglogs_retired, 10)
        self.assertEqual(harvest.price_per_kg, Decimal("25000.00"))
        self.assertEqual(harvest.harvest_cost_total, Decimal("35000.0000"))

    def test_post_harvest_rejects_oversized_retirement(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "save_harvest",
            "pair": f"{self.rack.pk}:{self.allocation.pk}",
            "harvest_date": self.today.isoformat(),
            "quantity_kg": "50",
            "baglogs_retired": "500",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Harvest.objects.filter(tenant=self.tenant).exists())


class FruitingOverheadCloseTests(_TenantApplicationTestCase):
    """Tutup bulan pool fruiting: tarif final per kg dan true-up panen."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.month_start = self.today.replace(day=1)
        _, self.allocation, self.rack = self._make_ready_baglog_stock(count=100)
        self.previous_period = ProductionOverheadPeriod.objects.create(
            tenant=self.tenant,
            period=(self.month_start - timedelta(days=1)).replace(day=1),
            scope=ProductionOverheadPeriod.Scope.FRUITING,
            status=ProductionOverheadPeriod.Status.FINAL,
            total_cost=Decimal("50000.0000"),
            rate_per_kg=Decimal("500.00000000"),
            harvest_kg_total=Decimal("100.0000"),
            finalized_by=self.owner,
        )
        self.harvest = create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=self.allocation.pk, rack_id=self.rack.pk,
            harvest_date=self.today, quantity_kg=Decimal("50"), baglogs_retired=10,
        )

    def _fruiting_pool(self, amount="35000"):
        period = ProductionOverheadPeriod.objects.create(
            tenant=self.tenant, period=self.month_start,
            scope=ProductionOverheadPeriod.Scope.FRUITING,
        )
        ProductionOverheadItem.objects.create(
            tenant=self.tenant, period=period, category="fruiting_material",
            description="Bahan fruiting", amount=Decimal(amount), created_by=self.owner,
        )
        return period

    def test_provisional_rate_comes_from_previous_final_period(self):
        rate, period = fruiting_provisional(self.tenant, self.month_start)

        self.assertEqual(rate, Decimal("500.00000000"))
        self.assertEqual(period.pk, self.previous_period.pk)

    def test_close_fruiting_month_locks_rate_and_records_true_up(self):
        self._fruiting_pool()

        period = close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        # 35.000 / 50 kg = 700/kg; provisional 500/kg → true-up 200/kg × 50 kg.
        self.assertEqual(period.status, ProductionOverheadPeriod.Status.FINAL)
        self.assertEqual(period.rate_per_kg, Decimal("700.00000000"))
        self.assertEqual(period.harvest_kg_total, Decimal("50.0000"))
        self.assertEqual(period.total_cost, Decimal("35000.0000"))
        self.assertEqual(period.provisional_total, Decimal("25000.0000"))
        self.assertEqual(period.true_up_total, Decimal("10000.0000"))
        adjustment = HarvestCostAdjustment.objects.get(tenant=self.tenant)
        self.assertEqual(adjustment.amount, Decimal("10000.0000"))
        self.assertEqual(adjustment.rate_before, Decimal("500.00000000"))
        self.assertEqual(adjustment.rate_after, Decimal("700.00000000"))
        self.assertEqual(adjustment.harvest_id, self.harvest.pk)
        # Snapshot panen tidak ditimpa oleh true-up.
        self.harvest.refresh_from_db()
        self.assertEqual(self.harvest.oh_per_kg, Decimal("500.00000000"))
        self.assertEqual(self.harvest.harvest_cost_total, Decimal("35000.0000"))

    def test_close_fruiting_month_requires_pool_and_harvest(self):
        with self.assertRaisesMessage(ValueError, "Belum ada data overhead fruiting"):
            close_fruiting_month(
                tenant=self.tenant, user=self.owner, month_start=self.month_start,
            )

        self._fruiting_pool()
        Harvest.objects.filter(pk=self.harvest.pk).delete()

    def test_baglog_pool_is_not_affected_by_fruiting_close(self):
        baglog_period = ProductionOverheadPeriod.objects.create(
            tenant=self.tenant, period=self.month_start,
            scope=ProductionOverheadPeriod.Scope.BAGLOG,
        )
        ProductionOverheadItem.objects.create(
            tenant=self.tenant, period=baglog_period, category="rent",
            description="Sewa", amount=Decimal("1500000"), created_by=self.owner,
        )
        self._fruiting_pool()

        close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        baglog_period.refresh_from_db()
        self.assertEqual(baglog_period.status, ProductionOverheadPeriod.Status.DRAFT)
        self.assertEqual(baglog_period.rate_per_kg, None)

    def test_fruiting_close_requires_owner(self):
        self._fruiting_pool()
        admin = self.User.objects.create_user("admin-fruiting", password="SecurePass123!")
        Membership.objects.create(user=admin, tenant=self.tenant, role=Membership.Role.ADMIN)
        self.client.force_login(admin)

        response = self.client.post(
            reverse("production-overhead-close"),
            {"month": self.month_start.strftime("%Y-%m"), "scope": "fruiting"},
        )

        self.assertEqual(response.status_code, 403)
        period = ProductionOverheadPeriod.objects.get(
            tenant=self.tenant, period=self.month_start,
            scope=ProductionOverheadPeriod.Scope.FRUITING,
        )
        self.assertEqual(period.status, ProductionOverheadPeriod.Status.DRAFT)


class HarvestPageAccessTests(_TenantApplicationTestCase):
    def test_operator_can_open_harvest_page(self):
        operator = self.User.objects.create_user("operator-harvest", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)

        response = self.client.get(reverse("harvest-home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Panen Jamur Segar")

    def test_non_member_cannot_open_harvest_page(self):
        outsider = self.User.objects.create_user("outsider-harvest", password="SecurePass123!")
        self.client.force_login(outsider)

        response = self.client.get(reverse("harvest-home"))

        self.assertIn(response.status_code, (302, 403))
