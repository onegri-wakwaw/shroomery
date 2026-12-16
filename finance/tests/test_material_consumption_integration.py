from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from finance.api import post_material_consumption
from finance.models import Account, FinanceSetting, JournalEntry
from finance.services import COA_TEMPLATE
from finance.services import close_period, get_open_period, initialize_tenant, post_journal
from tenancy.domain.inventory.material_stock import post_material_movement
from tenancy.models import (
    Material, MaterialBalance, MaterialMovement, Membership, Plan, Subscription,
    Tenant, UnitOfMeasure,
)
from tenancy.services import feature_enabled


class MaterialConsumptionFinanceTests(TestCase):
    def setUp(self):
        call_command("seed_catalog", verbosity=0)
        user_model = get_user_model()
        self.owner = user_model.objects.create_user("usage-finance-owner", password="SecurePass123!")
        self.admin = user_model.objects.create_user("usage-finance-admin", password="SecurePass123!")
        self.tenant = Tenant.objects.create(
            name="Kebun Pemakaian", slug="kebun-pemakaian", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=self.tenant, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.admin, tenant=self.tenant, role=Membership.Role.ADMIN)
        Subscription.objects.create(
            tenant=self.tenant, plan=Plan.objects.get(code=Plan.Code.BASIC),
            status=Subscription.Status.ACTIVE,
        )
        self.today = timezone.localdate()
        initialize_tenant(self.tenant, user=self.owner, year=self.today.year)
        self.unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kg", name="Kilogram")
        self.material = Material.objects.create(tenant=self.tenant, name="Dedak", unit=self.unit)
        MaterialBalance.objects.create(material=self.material)
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.OPENING, quantity=Decimal("10"),
            unit_cost=Decimal("1000"), note="Saldo awal", user=self.owner,
        )

    def _consume(self, user=None, quantity="2", kind=MaterialMovement.Kind.CONSUMPTION):
        return post_material_movement(
            tenant=self.tenant,
            material_id=self.material.pk,
            kind=kind,
            quantity=Decimal(quantity),
            note="Pemakaian Mixing MB-1",
            user=user or self.owner,
        )

    def _entry(self, movement):
        return JournalEntry.objects.get(
            tenant=self.tenant, source_key=f"material_usage:{movement.pk}",
        )

    def test_owner_consumption_posts_wip_and_reduces_inventory(self):
        movement = self._consume()

        entry = self._entry(movement)
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.MATERIAL_USAGE)
        self.assertEqual(entry.source_type, "material_consumption")
        self.assertEqual(entry.source_id, str(movement.pk))
        self.assertEqual(entry.date, self.today)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1310"].debit, Decimal("2000.00"))
        self.assertEqual(lines["1300"].credit, Decimal("2000.00"))
        self.assertEqual(entry.lines.count(), 2)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("8"))
        self.assertEqual(self.material.balance.inventory_value, Decimal("8000.00000000"))

    def test_admin_consumption_creates_draft_until_owner_posts(self):
        movement = self._consume(user=self.admin)

        entry = self._entry(movement)
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)
        self.assertIsNone(entry.posted_by_id)
        post_journal(entry, user=self.owner)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.posted_by, self.owner)

    def test_stock_flow_without_finance_feature_skips_journal(self):
        other_tenant = Tenant.objects.create(
            name="Kebun Tanpa Keuangan", slug="kebun-tanpa-keuangan", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other_tenant, role=Membership.Role.OWNER)
        unit = UnitOfMeasure.objects.create(tenant=other_tenant, code="kg", name="Kilogram")
        material = Material.objects.create(tenant=other_tenant, name="Dedak lain", unit=unit)
        MaterialBalance.objects.create(material=material)
        post_material_movement(
            tenant=other_tenant, material_id=material.pk,
            kind=MaterialMovement.Kind.OPENING, quantity=Decimal("5"),
            unit_cost=Decimal("200"), note="Saldo awal", user=self.owner,
        )
        post_material_movement(
            tenant=other_tenant, material_id=material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("1"),
            note="Pemakaian Mixing MB-2", user=self.owner,
        )

        self.assertFalse(feature_enabled(other_tenant, "finance"))
        self.assertFalse(FinanceSetting.objects.filter(tenant=other_tenant).exists())
        material.balance.refresh_from_db()
        self.assertEqual(material.balance.on_hand, Decimal("4"))
        self.assertFalse(JournalEntry.objects.filter(tenant=other_tenant).exists())

    def test_opening_auto_initializes_ledger_and_posts_journal(self):
        other_tenant = Tenant.objects.create(
            name="Kebun Auto Siap", slug="kebun-auto-siap", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other_tenant, role=Membership.Role.OWNER)
        Subscription.objects.create(
            tenant=other_tenant, plan=Plan.objects.get(code=Plan.Code.BASIC),
            status=Subscription.Status.ACTIVE,
        )
        unit = UnitOfMeasure.objects.create(tenant=other_tenant, code="kg", name="Kilogram")
        material = Material.objects.create(tenant=other_tenant, name="Dedak auto", unit=unit)
        MaterialBalance.objects.create(material=material)

        self.assertFalse(FinanceSetting.objects.filter(tenant=other_tenant).exists())
        opening = post_material_movement(
            tenant=other_tenant, material_id=material.pk,
            kind=MaterialMovement.Kind.OPENING, quantity=Decimal("5"),
            unit_cost=Decimal("200"), note="Saldo awal", user=self.owner,
        )

        self.assertTrue(FinanceSetting.objects.filter(tenant=other_tenant).exists())
        self.assertEqual(
            Account.objects.filter(tenant=other_tenant).count(), len(COA_TEMPLATE),
        )
        material.balance.refresh_from_db()
        self.assertEqual(material.balance.on_hand, Decimal("5"))
        entry = JournalEntry.objects.get(
            tenant=other_tenant, source_key=f"material_opening:{opening.pk}",
        )
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1300"].debit, Decimal("1000.00"))
        self.assertEqual(lines["3290"].credit, Decimal("1000.00"))

        consumption = post_material_movement(
            tenant=other_tenant, material_id=material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("1"),
            note="Pemakaian Mixing MB-2", user=self.owner,
        )
        usage = JournalEntry.objects.get(
            tenant=other_tenant, source_key=f"material_usage:{consumption.pk}",
        )
        self.assertEqual(usage.status, JournalEntry.Status.POSTED)
        material.balance.refresh_from_db()
        self.assertEqual(material.balance.on_hand, Decimal("4"))

    def test_closed_period_rolls_back_consumption_and_stock(self):
        period = get_open_period(self.tenant, self.today)
        close_period(period, user=self.owner)

        with self.assertRaisesMessage(ValueError, "Jurnal pemakaian bahan gagal dibuat"):
            self._consume()

        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("10"))
        self.assertEqual(self.material.balance.inventory_value, Decimal("10000.00000000"))
        self.assertFalse(MaterialMovement.objects.filter(kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.assertFalse(JournalEntry.objects.filter(tenant=self.tenant, source_type="material_consumption").exists())

    def test_posting_same_consumption_twice_reuses_journal(self):
        movement = self._consume()
        entry = self._entry(movement)

        again = post_material_consumption(
            tenant=self.tenant, movement_id=movement.pk, date_value=self.today,
            total=Decimal("2000"), note=movement.note, user=self.owner,
        )

        self.assertEqual(again.pk, entry.pk)
        self.assertEqual(JournalEntry.objects.filter(tenant=self.tenant, source_key=f"material_usage:{movement.pk}").count(), 1)

    def test_adjustment_out_does_not_create_wip_journal(self):
        movement = self._consume(quantity="1", kind=MaterialMovement.Kind.ADJUSTMENT_OUT)

        self.assertFalse(JournalEntry.objects.filter(tenant=self.tenant, source_type="material_consumption").exists())
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("9"))

    def test_reset_production_stops_when_usage_journal_is_posted(self):
        self._consume()

        with self.assertRaisesMessage(CommandError, "Jurnal produksi berikut sudah diposting atau dibalik"):
            call_command("kosongkan_produksi", yes=True, stdout=StringIO())

        self.assertTrue(MaterialMovement.objects.filter(kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.assertTrue(JournalEntry.objects.filter(tenant=self.tenant).exists())

    def test_reset_production_removes_draft_usage_journal_with_movement(self):
        self._consume(user=self.admin)

        call_command("kosongkan_produksi", yes=True, stdout=StringIO())

        self.assertFalse(MaterialMovement.objects.filter(kind=MaterialMovement.Kind.CONSUMPTION).exists())
        self.assertFalse(JournalEntry.objects.filter(tenant=self.tenant, source_type="material_consumption").exists())
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("10"))
