from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone

from finance.api import post_baglog_transfer
from finance.models import FinanceSetting, JournalEntry, JournalLine
from finance.services import close_period, get_open_period, initialize_tenant, post_journal
from tenancy.domain.inventory.baglog import move_baglog_to_rack, transfer_baglog_to_kumbung
from tenancy.domain.inventory.material_stock import post_material_movement
from tenancy.management.commands.kosongkan_produksi import _hapus_jurnal_produksi
from tenancy.models import (
    BaglogLocation, BaglogRack, BaglogRackStockMovement,
    Material, MaterialBalance, MaterialMovement, Membership, Plan, Subscription,
    Tenant, UnitOfMeasure,
)
from tenancy.tests.base import _TenantApplicationTestCase


class BaglogTransferFinanceTests(TestCase):
    def setUp(self):
        call_command("seed_catalog", verbosity=0)
        self.owner = get_user_model().objects.create_user("transfer-owner", password="SecurePass123!")
        self.admin = get_user_model().objects.create_user("transfer-admin", password="SecurePass123!")
        self.tenant = Tenant.objects.create(name="Kumbung Transfer", slug="kumbung-transfer", status=Tenant.Status.ACTIVE)
        Membership.objects.create(user=self.owner, tenant=self.tenant, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.admin, tenant=self.tenant, role=Membership.Role.ADMIN)
        Subscription.objects.create(tenant=self.tenant, plan=Plan.objects.get(code=Plan.Code.BASIC), status=Subscription.Status.ACTIVE)
        self.today = timezone.localdate()
        initialize_tenant(self.tenant, user=self.owner, year=self.today.year)
        unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kg", name="Kilogram")
        self.material = Material.objects.create(tenant=self.tenant, name="Serbuk", unit=unit)
        MaterialBalance.objects.create(
            material=self.material, on_hand=Decimal("5"),
            average_unit_cost=Decimal("3000"), inventory_value=Decimal("15000"),
        )
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("1"),
            note="Pemakaian Mixing MX-1", user=self.owner,
        )

    def _transfer(self, quantity, remaining, user=None):
        return post_baglog_transfer(
            tenant=self.tenant, transfer_id=101, date_value=self.today,
            quantity=quantity, remaining_quantity=remaining,
            note="Transfer baglog", user=user or self.owner,
        )

    def _entry(self):
        return JournalEntry.objects.get(tenant=self.tenant, source_type="baglog_transfer")

    def test_partial_transfer_uses_share_of_wip_and_finishes_at_zero(self):
        first = self._transfer(4, 10)
        self.assertEqual(first.status, JournalEntry.Status.POSTED)
        self.assertEqual(first.entry_type, JournalEntry.EntryType.WIP_TRANSFER)
        self.assertEqual(first.source_id, "101")
        lines = {line.account.code: line for line in first.lines.select_related("account")}
        self.assertEqual(lines["1320"].debit, Decimal("1200.00"))
        self.assertEqual(lines["1310"].credit, Decimal("1200.00"))

        second = post_baglog_transfer(
            tenant=self.tenant, transfer_id=102, date_value=self.today,
            quantity=6, remaining_quantity=6, note="Sisa lot", user=self.owner,
        )
        self.assertEqual(second.lines.get(account__code="1320").debit, Decimal("1800.00"))
        wip = JournalLine.objects.filter(
            entry__tenant=self.tenant, entry__status=JournalEntry.Status.POSTED, account__code="1310",
        )
        self.assertEqual(
            sum(wip.values_list("debit", flat=True)) - sum(wip.values_list("credit", flat=True)),
            Decimal("0.00"),
        )

    def test_admin_transfer_is_draft_until_owner_posts(self):
        entry = self._transfer(10, 10, user=self.admin)

        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)
        post_journal(entry, user=self.owner)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.posted_by, self.owner)

    def test_unposted_usage_journal_blocks_transfer(self):
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("0.5"),
            note="Pemakaian Mixing MX-2", user=self.admin,
        )

        with self.assertRaisesMessage(ValueError, "Masih ada jurnal pemakaian atau transfer baglog draft"):
            self._transfer(10, 10)

        self.assertFalse(JournalEntry.objects.filter(tenant=self.tenant, source_type="baglog_transfer").exists())

    def test_reset_helper_deletes_draft_transfer_and_blocks_posted(self):
        self._transfer(10, 10, user=self.admin)
        _hapus_jurnal_produksi([self.tenant], MaterialMovement.objects.none())
        self.assertFalse(
            JournalEntry.objects.filter(tenant=self.tenant, source_type="baglog_transfer").exists()
        )

        self._transfer(10, 10)
        with self.assertRaisesMessage(CommandError, "Jurnal produksi berikut sudah diposting"):
            _hapus_jurnal_produksi([self.tenant], MaterialMovement.objects.none())

    def test_transfer_without_finance_feature_is_skipped(self):
        other = Tenant.objects.create(name="Tanpa Transfer", slug="tanpa-transfer", status=Tenant.Status.ACTIVE)
        Membership.objects.create(user=self.owner, tenant=other, role=Membership.Role.OWNER)

        self.assertIsNone(post_baglog_transfer(
            tenant=other, transfer_id=1, date_value=self.today,
            quantity=1, remaining_quantity=1, user=self.owner,
        ))
        self.assertFalse(FinanceSetting.objects.filter(tenant=other).exists())
        self.assertFalse(JournalEntry.objects.filter(tenant=other).exists())

    def test_transfer_auto_initializes_ledger_but_posts_nothing_without_wip(self):
        other = Tenant.objects.create(name="Transfer Auto", slug="transfer-auto", status=Tenant.Status.ACTIVE)
        Membership.objects.create(user=self.owner, tenant=other, role=Membership.Role.OWNER)
        Subscription.objects.create(tenant=other, plan=Plan.objects.get(code=Plan.Code.BASIC), status=Subscription.Status.ACTIVE)

        self.assertIsNone(post_baglog_transfer(
            tenant=other, transfer_id=1, date_value=self.today,
            quantity=1, remaining_quantity=1, user=self.owner,
        ))
        self.assertTrue(FinanceSetting.objects.filter(tenant=other).exists())
        self.assertFalse(JournalEntry.objects.filter(tenant=other).exists())


class BaglogTransferDomainTests(_TenantApplicationTestCase):
    def setUp(self):
        super().setUp()
        initialize_tenant(self.tenant, user=self.owner, year=timezone.localdate().year)
        post_material_movement(
            tenant=self.tenant, material_id=self.material.pk,
            kind=MaterialMovement.Kind.CONSUMPTION, quantity=Decimal("1"),
            note="Pemakaian Mixing MX-DOMAIN", user=self.owner,
        )
        _, self.allocation, source_rack = self._make_ready_baglog_stock(count=10)
        incubation = BaglogLocation.objects.create(
            tenant=self.tenant, name="Inkubasi Transfer Uji", kind=BaglogLocation.Kind.INCUBATION,
        )
        self.incubation_rack = BaglogRack.objects.create(
            tenant=self.tenant, location=incubation, name="Rak Inkubasi Uji", capacity=10,
        )
        move_baglog_to_rack(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            source_rack_id=source_rack.pk, target_rack_id=self.incubation_rack.pk, quantity=10,
        )
        kumbung = BaglogLocation.objects.create(
            tenant=self.tenant, name="Kumbung Transfer Uji", kind=BaglogLocation.Kind.KUMBUNG,
        )
        self.kumbung_rack = BaglogRack.objects.create(
            tenant=self.tenant, location=kumbung, name="Rak Kumbung Uji", capacity=10,
        )

    def _move(self):
        return transfer_baglog_to_kumbung(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            source_rack_id=self.incubation_rack.pk, target_rack_id=self.kumbung_rack.pk,
            good_count=8, reject_count=2,
        )

    def test_transfer_to_kumbung_capitalizes_good_baglog_and_absorbs_reject(self):
        self._move()

        entry = JournalEntry.objects.get(tenant=self.tenant, source_type="baglog_transfer")
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.WIP_TRANSFER)
        self.assertEqual(lines["1320"].debit, Decimal("3000.00"))
        self.assertEqual(lines["1310"].credit, Decimal("3000.00"))
        movement = BaglogRackStockMovement.objects.get(pk=int(entry.source_id))
        self.assertEqual(movement.quantity_delta, -8)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(rack=self.kumbung_rack).values_list("quantity_delta", flat=True)), 8)
        self.assertEqual(
            sum(BaglogRackStockMovement.objects.filter(allocation=self.allocation).values_list("quantity_delta", flat=True)),
            8,
        )
        self.assertEqual(
            sum(BaglogRackStockMovement.objects.filter(rack=self.incubation_rack).values_list("quantity_delta", flat=True)),
            0,
        )

    def test_closed_period_rolls_back_physical_transfer(self):
        close_period(get_open_period(self.tenant, timezone.localdate()), user=self.owner)

        with self.assertRaisesMessage(ValueError, "Jurnal transfer baglog gagal dibuat"):
            self._move()

        self.assertFalse(BaglogRackStockMovement.objects.filter(rack=self.kumbung_rack).exists())
        self.assertEqual(
            sum(BaglogRackStockMovement.objects.filter(rack=self.incubation_rack).values_list("quantity_delta", flat=True)),
            10,
        )
        self.assertFalse(JournalEntry.objects.filter(tenant=self.tenant, source_type="baglog_transfer").exists())
