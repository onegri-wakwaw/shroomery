"""Tes jurnal pendapatan dan HPP penjualan baglog ke buku besar."""

from decimal import Decimal

from django.utils import timezone

from finance.baglog_sales import post_baglog_invoice
from finance.models import FinanceSetting, JournalEntry
from finance.services import initialize_tenant

from tenancy.tests.base import *  # noqa: F401,F403
from tenancy.tests.base import _TenantApplicationTestCase
from tenancy.domain.sales.baglog_orders import (
    confirm_baglog_order, create_baglog_order, fulfill_baglog_order,
    record_baglog_payment,
)


class BaglogSaleJournalTest(_TenantApplicationTestCase):

    def setUp(self):
        super().setUp()
        from tenancy.services import feature_enabled

        initialize_tenant(self.tenant, user=self.owner, year=timezone.localdate().year)
        self.assertTrue(feature_enabled(self.tenant, "finance"))

    def _sale(self, *, count=100, price="2500", fulfill=100, user=None):
        variety, allocation, rack = self._make_ready_baglog_stock(count=count)
        customer = Customer.objects.create(name=f"Pembeli Jurnal {count}-{fulfill}")
        link = TenantCustomer.objects.create(
            tenant=self.tenant, customer=customer, is_buyer=True,
        )
        BaglogSalePrice.objects.create(
            tenant=self.tenant, variety=variety, price_per_baglog=Decimal(price),
            effective_from=timezone.localdate(),
        )
        order = create_baglog_order(
            tenant=self.tenant, customer_id=link.pk, user=self.owner,
            order_date=timezone.localdate(), note="", lines=[(variety.pk, count)],
        )
        confirm_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner)
        line = order.lines.get()
        invoice = fulfill_baglog_order(
            tenant=self.tenant, order_id=order.pk, user=user or self.owner,
            quantities={str(line.pk): fulfill},
        )
        return invoice, link

    def _balances(self, entry):
        balances = {}
        for line in entry.lines.select_related("account"):
            net = line.debit - line.credit
            balances[line.account.code] = balances.get(line.account.code, Decimal("0")) + net
        return balances

    def test_invoice_journal_records_receivable_revenue_and_snapshot_cogs(self):
        invoice, link = self._sale(count=100, price="2500", fulfill=60)

        entry = JournalEntry.objects.get(tenant=self.tenant, source_type="baglog_invoice")
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.SALES)
        self.assertEqual(entry.source_id, str(invoice.pk))
        self.assertEqual(entry.source_key, f"baglog_invoice:{invoice.pk}")
        self.assertEqual(entry.period.period, invoice.invoice_date.replace(day=1))
        self.assertEqual(entry.party_name, link.customer.name)
        balances = self._balances(entry)
        self.assertEqual(balances["1200"], Decimal("150000.00"))
        self.assertEqual(balances["4100"], Decimal("-150000.00"))
        self.assertEqual(balances["5100"], Decimal("60000.00"))
        self.assertEqual(balances["1320"], Decimal("-60000.00"))
        total = sum(entry.lines.values_list("debit", flat=True), Decimal("0"))
        self.assertEqual(total, sum(entry.lines.values_list("credit", flat=True), Decimal("0")))

    def test_admin_invoice_journal_stays_draft_until_owner_posts(self):
        Membership.objects.create(
            user=self.User.objects.create_user("admin-jual", password="SecurePass123!"),
            tenant=self.tenant, role=Membership.Role.ADMIN,
        )
        admin = self.User.objects.get(username="admin-jual")

        self._sale(count=10, fulfill=10, user=admin)

        entry = JournalEntry.objects.get(tenant=self.tenant, source_type="baglog_invoice")
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)

    def test_posting_the_same_invoice_twice_does_not_duplicate_the_journal(self):
        invoice, _ = self._sale(count=100, fulfill=50)
        customer = invoice.order.customer.customer
        cost_total = sum(
            invoice.lines.values_list("cost_total", flat=True), Decimal("0"),
        )

        post_baglog_invoice(
            tenant=self.tenant, invoice_id=invoice.pk,
            invoice_number=invoice.invoice_number, invoice_date=invoice.invoice_date,
            total=invoice.total, cost_total=cost_total,
            memo=f"Penjualan baglog {invoice.invoice_number} · {customer.name}",
            customer_id=customer.pk, customer_name=customer.name, user=self.owner,
        )

        self.assertEqual(
            JournalEntry.objects.filter(
                tenant=self.tenant, source_type="baglog_invoice", source_id=str(invoice.pk),
            ).count(),
            1,
        )

    def test_journal_is_posted_when_finance_setting_is_auto_repaired(self):
        FinanceSetting.objects.filter(tenant=self.tenant).delete()

        invoice, _ = self._sale(count=100, fulfill=100)
        record_baglog_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=timezone.localdate(), amount=Decimal("50000"),
        )

        self.assertTrue(FinanceSetting.objects.filter(tenant=self.tenant).exists())
        self.assertEqual(
            JournalEntry.objects.filter(
                tenant=self.tenant, source_type="baglog_invoice", source_id=str(invoice.pk),
            ).count(),
            1,
        )
        self.assertTrue(
            JournalEntry.objects.filter(
                tenant=self.tenant, source_type="baglog_payment",
            ).exists(),
        )

    def test_payment_journal_moves_receivable_to_cash(self):
        invoice, link = self._sale(count=100, price="2500", fulfill=40)

        record_baglog_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=timezone.localdate(), amount=Decimal("40000"),
        )

        entry = JournalEntry.objects.get(tenant=self.tenant, source_type="baglog_payment")
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        balances = self._balances(entry)
        self.assertEqual(balances["1100"], Decimal("40000.00"))
        self.assertEqual(balances["1200"], Decimal("-40000.00"))

