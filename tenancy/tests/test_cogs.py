"""Tes snapshot HPP penjualan dan late cost saat tutup overhead."""
from datetime import timedelta

from django.utils import timezone

from .base import *  # noqa: F401,F403
from .base import _TenantApplicationTestCase
from ..domain.sales.baglog_costs import invoice_totals, sales_month_metrics
from ..domain.sales.baglog_orders import (
    confirm_baglog_order, create_baglog_order, fulfill_baglog_order,
)
from ..domain.production.overhead import close_overhead_month
from ..models import BaglogLateCost


class BaglogCogsTest(_TenantApplicationTestCase):

    def test_closing_overhead_posts_late_cost_without_overwriting_invoice_snapshot(self):
        from ..models import SterilizationInput

        process_date = timezone.localdate() - timedelta(days=45)
        month_start = process_date.replace(day=1)
        variety, allocation, rack = self._make_ready_baglog_stock(
            count=100, process_date=process_date,
        )
        logging = self._make_logging_lot(
            number="LOG-COGS", baglog_count=100, mixing_cost=0,
            logging_cost=0, process_date=process_date,
        )
        SterilizationInput.objects.create(
            run=allocation.run.source_run, logging=logging, loaded_count=100,
            reject_count=0, good_count=100,
            source_cost_per_baglog=Decimal("0"), input_cost=Decimal("0"),
        )
        customer = Customer.objects.create(name="Pembeli Margin")
        link = TenantCustomer.objects.create(
            tenant=self.tenant, customer=customer, is_buyer=True,
        )
        BaglogSalePrice.objects.create(
            tenant=self.tenant, variety=variety, price_per_baglog=Decimal("2500"),
            effective_from=timezone.localdate(),
        )
        order = create_baglog_order(
            tenant=self.tenant, customer_id=link.pk, user=self.owner,
            order_date=timezone.localdate(), note="", lines=[(variety.pk, 100)],
        )
        confirm_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner)
        line = order.lines.get()
        invoice = fulfill_baglog_order(
            tenant=self.tenant, order_id=order.pk, user=self.owner,
            quantities={str(line.pk): 100},
        )
        invoice_line = invoice.lines.get()
        self.assertEqual(invoice_line.unit_cost, Decimal("1000"))
        self.assertEqual(invoice_line.cost_total, Decimal("100000.0000"))
        self.assertEqual(invoice_line.cost_status, "provisional")

        period = ProductionOverheadPeriod.objects.create(
            tenant=self.tenant, period=month_start, created_by=self.owner,
        )
        ProductionOverheadItem.objects.create(
            tenant=self.tenant, period=period, category=ProductionOverheadItem.Category.OTHER,
            description="Listrik uji", amount=Decimal("10000"), created_by=self.owner,
        )
        close_overhead_month(tenant=self.tenant, user=self.owner, month_start=month_start)

        invoice_line.refresh_from_db()
        self.assertEqual(invoice_line.cost_status, "final")
        self.assertEqual(invoice_line.unit_cost, Decimal("1000"))
        self.assertEqual(invoice_line.cost_total, Decimal("100000.0000"))
        late_cost = BaglogLateCost.objects.get(invoice_line=invoice_line)
        self.assertEqual(late_cost.amount, Decimal("10000.0000"))
        self.assertEqual(late_cost.unit_cost_before, Decimal("1000"))
        self.assertEqual(late_cost.unit_cost_after, Decimal("1100"))
        totals = invoice_totals(invoice)
        self.assertEqual(totals["cogs"], Decimal("110000.0000"))
        self.assertEqual(totals["late_cost"], Decimal("10000.0000"))
        self.assertEqual(totals["margin"], Decimal("140000.0000"))
        self.assertEqual(totals["cost_status"], "final")

        monthly = sales_month_metrics(self.tenant, timezone.localdate().replace(day=1))
        self.assertEqual(monthly["cogs"], Decimal("110000.0000"))
        self.assertEqual(monthly["margin"], Decimal("140000.0000"))
        posting_month = sales_month_metrics(self.tenant, month_start)
        self.assertEqual(posting_month["late_cost_posted"], Decimal("10000.0000"))

        with self.assertRaisesMessage(ValueError, "tidak dapat diedit"):
            late_cost.amount = Decimal("1")
            late_cost.save()

    def test_negative_true_up_is_a_negative_late_cost(self):
        from ..models import SterilizationInput

        process_date = timezone.localdate() - timedelta(days=45)
        month_start = process_date.replace(day=1)
        previous_month = (month_start - timedelta(days=1)).replace(day=1)
        ProductionOverheadPeriod.objects.create(
            tenant=self.tenant, period=previous_month,
            status=ProductionOverheadPeriod.Status.FINAL,
            baglog_count=100, total_cost=Decimal("100000"),
            rate_per_baglog=Decimal("1000"),
            provisional_rate_per_baglog=Decimal("0"),
            provisional_total=Decimal("0"), true_up_total=Decimal("100000"),
            finalized_by=self.owner, finalized_at=timezone.now(),
        )
        variety, allocation, rack = self._make_ready_baglog_stock(
            count=100, process_date=process_date,
        )
        logging = self._make_logging_lot(
            number="LOG-COGS-NEG", baglog_count=100, mixing_cost=0,
            logging_cost=0, process_date=process_date,
        )
        SterilizationInput.objects.create(
            run=allocation.run.source_run, logging=logging, loaded_count=100,
            reject_count=0, good_count=100,
            source_cost_per_baglog=Decimal("0"), input_cost=Decimal("0"),
        )
        customer = Customer.objects.create(name="Pembeli True Up")
        link = TenantCustomer.objects.create(
            tenant=self.tenant, customer=customer, is_buyer=True,
        )
        BaglogSalePrice.objects.create(
            tenant=self.tenant, variety=variety, price_per_baglog=Decimal("2500"),
            effective_from=timezone.localdate(),
        )
        order = create_baglog_order(
            tenant=self.tenant, customer_id=link.pk, user=self.owner,
            order_date=timezone.localdate(), note="", lines=[(variety.pk, 100)],
        )
        confirm_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner)
        line = order.lines.get()
        invoice = fulfill_baglog_order(
            tenant=self.tenant, order_id=order.pk, user=self.owner,
            quantities={str(line.pk): 100},
        )
        invoice_line = invoice.lines.get()
        self.assertEqual(invoice_line.unit_cost, Decimal("2000"))
        self.assertEqual(invoice_line.cost_total, Decimal("200000.0000"))

        period = ProductionOverheadPeriod.objects.create(
            tenant=self.tenant, period=month_start, created_by=self.owner,
        )
        ProductionOverheadItem.objects.create(
            tenant=self.tenant, period=period, category=ProductionOverheadItem.Category.OTHER,
            description="Listrik uji negatif", amount=Decimal("5000"), created_by=self.owner,
        )
        close_overhead_month(tenant=self.tenant, user=self.owner, month_start=month_start)

        invoice_line.refresh_from_db()
        late_cost = BaglogLateCost.objects.get(invoice_line=invoice_line)
        self.assertEqual(late_cost.amount, Decimal("-95000.0000"))
        self.assertEqual(invoice_line.cost_status, "final")
        posting_month = sales_month_metrics(self.tenant, month_start)
        self.assertEqual(posting_month["late_cost_posted"], Decimal("-95000.0000"))
        totals = invoice_totals(invoice)
        self.assertEqual(totals["cogs"], Decimal("105000.0000"))
        self.assertEqual(totals["margin"], Decimal("145000.0000"))
