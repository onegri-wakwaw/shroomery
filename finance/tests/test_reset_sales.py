"""Reset produksi harus ikut membersihkan data penjualan dan jurnalnya."""

from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from finance.models import JournalEntry
from finance.services import initialize_tenant

from tenancy.tests.base import *  # noqa: F401,F403
from tenancy.tests.base import _TenantApplicationTestCase
from tenancy.domain.sales.baglog_orders import (
    confirm_baglog_order, create_baglog_order, fulfill_baglog_order,
    record_baglog_payment,
)
from tenancy.models import (
    BaglogInvoice, BaglogInvoiceLine, BaglogLateCost, BaglogPayment,
    BaglogReservation, BaglogReservationMovement, InoculationAllocation,
)


class ResetProduksiPenjualanTest(_TenantApplicationTestCase):

    def _sell(self, *, initialize=False, user=None):
        variety, allocation, rack = self._make_ready_baglog_stock(count=100)
        if initialize:
            initialize_tenant(self.tenant, user=self.owner, year=timezone.localdate().year)
        user = user or self.owner
        customer = Customer.objects.create(name="Pembeli Reset")
        link = TenantCustomer.objects.create(
            tenant=self.tenant, customer=customer, is_buyer=True,
        )
        BaglogSalePrice.objects.create(
            tenant=self.tenant, variety=variety, price_per_baglog=Decimal("2000"),
            effective_from=timezone.localdate(),
        )
        order = create_baglog_order(
            tenant=self.tenant, customer_id=link.pk, user=self.owner,
            order_date=timezone.localdate(), note="", lines=[(variety.pk, 100)],
        )
        confirm_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner)
        line = order.lines.get()
        invoice = fulfill_baglog_order(
            tenant=self.tenant, order_id=order.pk, user=user,
            quantities={str(line.pk): 40},
        )
        record_baglog_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=user,
            payment_date=timezone.localdate(), amount=Decimal("10000"),
        )
        return order, invoice

    def test_reset_produksi_menolak_bila_jurnal_penjualan_sudah_diposting(self):
        order, invoice = self._sell(initialize=True)
        self.assertTrue(BaglogInvoiceLine.objects.exists())
        self.assertTrue(BaglogPayment.objects.exists())
        self.assertTrue(
            JournalEntry.objects.filter(tenant=self.tenant, source_type="baglog_invoice").exists(),
        )

        with self.assertRaisesMessage(CommandError, "sudah diposting atau dibalik"):
            call_command(
                "kosongkan_produksi", tenant=self.tenant.slug, yes=True, stdout=StringIO(),
            )

        self.assertTrue(BaglogInvoice.objects.exists())
        self.assertTrue(BaglogInvoiceLine.objects.exists())
        self.assertTrue(InoculationAllocation.objects.exists())
        order.refresh_from_db()
        self.assertEqual(order.status, BaglogOrder.Status.PARTIAL)

    def test_reset_produksi_menghapus_tagihan_reservasi_dan_jurnal_draft(self):
        admin = self.User.objects.create_user("admin-reset", password="SecurePass123!")
        Membership.objects.create(tenant=self.tenant, user=admin, role=Membership.Role.ADMIN)
        order, invoice = self._sell(initialize=True, user=admin)
        self.assertTrue(BaglogInvoiceLine.objects.exists())
        self.assertTrue(BaglogPayment.objects.exists())

        call_command("kosongkan_produksi", tenant=self.tenant.slug, yes=True, stdout=StringIO())

        self.assertFalse(BaglogInvoiceLine.objects.exists())
        self.assertFalse(BaglogLateCost.objects.exists())
        self.assertFalse(BaglogPayment.objects.exists())
        self.assertFalse(BaglogInvoice.objects.exists())
        self.assertFalse(BaglogReservationMovement.objects.exists())
        self.assertFalse(BaglogReservation.objects.exists())
        self.assertFalse(InoculationAllocation.objects.exists())
        self.assertFalse(
            JournalEntry.objects.filter(
                tenant=self.tenant,
                source_type__in=["baglog_invoice", "baglog_payment", "baglog_transfer"],
            ).exists(),
        )
        order.refresh_from_db()
        self.assertEqual(order.status, BaglogOrder.Status.PARTIAL)

