"""Tes penjualan jamur segar: tagihan, pembayaran, write-off, dan late cost.

Angka utama memakai hitungan tangan:

    Panen  : 50 kg, 10 baglog diafkir @ HPP baglog 1.000, tarif fruiting 500/kg
             → biaya baglog 10.000 + fruiting 25.000 = 35.000 → HPP 700/kg
    Tagihan: 12 kg × 25.000/kg          = 300.000
             HPP 12 kg × 700/kg         =   8.400
             margin                      = 291.600
    Bayar  : 100.000 → sisa tagihan 200.000
    Busuk  : 3 kg × 700/kg              =   2.100
    Afkir  : 20 baglog × 1.000          =  20.000
    True-up: tarif final 700/kg (pool 35.000 / 50 kg)
             HPP final (35.000 + 10.000) / 50 kg = 900/kg
             late cost (900 − 700) × 12 kg       =   2.400
"""

from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from .base import *  # noqa: F401,F403
from .base import _TenantApplicationTestCase

from finance.models import FinanceSetting, JournalEntry
from tenancy.domain.production.harvest import create_harvest
from tenancy.domain.production.overhead import close_fruiting_month
from tenancy.domain.sales.mushroom_sales import (
    create_mushroom_invoice, invoice_balance, lot_mushroom_stock,
    mushroom_month_summary, mushroom_monthly_recap, record_mushroom_payment,
    record_mushroom_write_off,
)
from tenancy.models import (
    BaglogRackStockMovement,
    Customer,
    Membership,
    MushroomInvoice,
    MushroomInvoiceLine,
    MushroomLateCost,
    MushroomPayment,
    MushroomSalePrice,
    MushroomWriteOff,
    PlanFeature,
    ProductionOverheadItem,
    ProductionOverheadPeriod,
    TenantCustomer,
)


class MushroomSalesTestCase(_TenantApplicationTestCase):
    """Fixture bersama: satu lot, satu pelanggan, satu panen 50 kg."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.month_start = self.today.replace(day=1)
        self.url = reverse("mushroom-invoice")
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
        self.customer = self._make_buyer()
        self.price = MushroomSalePrice.objects.create(
            tenant=self.tenant, variety=self.allocation.variety,
            price_per_kg=Decimal("25000.00"), effective_from=self.today,
        )
        self.harvest = create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=self.allocation.pk, rack_id=self.rack.pk,
            harvest_date=self.today, quantity_kg=Decimal("50"), baglogs_retired=10,
        )

    def _make_buyer(self, *, tenant=None, name="Pelanggan Satu"):
        tenant = tenant or self.tenant
        customer = Customer.objects.create(name=name, email=f"{name.lower().replace(' ', '-')}@contoh.test")
        return TenantCustomer.objects.create(
            tenant=tenant, customer=customer, is_buyer=True, is_active=True,
        )

    def _invoice(self, **overrides):
        data = {
            "tenant": self.tenant,
            "user": self.owner,
            "customer_id": self.customer.pk,
            "invoice_date": self.today,
            "lines": [{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("12")}],
        }
        data.update(overrides)
        return create_mushroom_invoice(**data)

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


class MushroomInvoiceTests(MushroomSalesTestCase):
    """Tagihan langsung, snapshot HPP, dan jurnal pendapatan + COGS."""

    def test_invoice_uses_price_list_and_running_average_cost(self):
        invoice = self._invoice()

        self.assertEqual(invoice.total, Decimal("300000.00"))
        self.assertTrue(invoice.invoice_number.startswith("INV-JS-"))
        line = invoice.lines.get()
        self.assertEqual(line.quantity_kg, Decimal("12.0000"))
        self.assertEqual(line.unit_price, Decimal("25000.00"))
        self.assertEqual(line.line_total, Decimal("300000.00"))
        self.assertEqual(line.unit_cost, Decimal("700.00000000"))
        self.assertEqual(line.cost_basis_kg, Decimal("50.0000"))
        self.assertEqual(line.cost_basis_total, Decimal("35000.0000"))
        self.assertEqual(line.cost_total, Decimal("8400.0000"))
        self.assertEqual(line.cost_status, MushroomInvoiceLine.CostStatus.PROVISIONAL)

    def test_invoice_posts_revenue_and_cogs_journal(self):
        invoice = self._invoice()

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_invoice", source_id=str(invoice.pk),
        )
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.SALES)
        self.assertEqual(entry.source_key, f"mushroom_invoice:{invoice.pk}")
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1200"].debit, Decimal("300000.00"))
        self.assertEqual(lines["4200"].credit, Decimal("300000.00"))
        self.assertEqual(lines["5200"].debit, Decimal("8400.00"))
        self.assertEqual(lines["1330"].credit, Decimal("8400.00"))
        self.assertEqual(entry.total_debit, entry.total_credit)

    def test_invoice_journal_is_idempotent_for_same_source_key(self):
        invoice = self._invoice()

        from finance.mushroom_sales import post_mushroom_invoice

        entry = post_mushroom_invoice(
            tenant=self.tenant, invoice_id=invoice.pk,
            invoice_number=invoice.invoice_number, invoice_date=invoice.invoice_date,
            total=invoice.total, cost_total=Decimal("8400.0000"),
            memo=f"Penjualan jamur segar {invoice.invoice_number} · {self.customer.customer.name}",
            customer_id=self.customer.customer_id, customer_name=self.customer.customer.name,
            user=self.owner,
        )

        self.assertEqual(
            entry.pk,
            JournalEntry.objects.get(source_key=f"mushroom_invoice:{invoice.pk}").pk,
        )
        self.assertEqual(
            JournalEntry.objects.filter(source_key=f"mushroom_invoice:{invoice.pk}").count(), 1,
        )

    def test_invoice_reduces_mushroom_stock(self):
        self._invoice()

        stock = lot_mushroom_stock(self.allocation)

        self.assertEqual(stock["harvested_kg"], Decimal("50.0000"))
        self.assertEqual(stock["sold_kg"], Decimal("12.0000"))
        self.assertEqual(stock["available_kg"], Decimal("38.0000"))

    def test_invoice_rejects_quantity_above_stock(self):
        with self.assertRaisesMessage(ValueError, "tidak mencukupi"):
            self._invoice(lines=[{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("80")}])

        self.assertFalse(MushroomInvoice.objects.filter(tenant=self.tenant).exists())

    def test_invoice_rejects_non_positive_quantity(self):
        with self.assertRaisesMessage(ValueError, "lebih besar dari nol"):
            self._invoice(lines=[{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("0")}])

    def test_invoice_requires_price_for_variety(self):
        MushroomSalePrice.objects.filter(pk=self.price.pk).delete()

        with self.assertRaisesMessage(ValueError, "belum diatur"):
            self._invoice()

    def test_invoice_rejects_duplicate_lot_in_one_invoice(self):
        with self.assertRaisesMessage(ValueError, "satu kali"):
            self._invoice(lines=[
                {"allocation_id": self.allocation.pk, "quantity_kg": Decimal("5")},
                {"allocation_id": self.allocation.pk, "quantity_kg": Decimal("6")},
            ])

    def test_invoice_uses_customer_specific_price(self):
        MushroomSalePrice.objects.create(
            tenant=self.tenant, variety=self.allocation.variety, customer=self.customer,
            price_per_kg=Decimal("30000.00"), effective_from=self.today,
        )

        invoice = self._invoice()

        self.assertEqual(invoice.total, Decimal("360000.00"))

    def test_invoice_accepts_unit_price_override(self):
        invoice = self._invoice(lines=[{
            "allocation_id": self.allocation.pk,
            "quantity_kg": Decimal("12"),
            "unit_price": Decimal("20000"),
        }])

        self.assertEqual(invoice.total, Decimal("240000.00"))
        self.assertEqual(invoice.lines.get().unit_price, Decimal("20000.00"))

    def test_invoice_is_immutable(self):
        invoice = self._invoice()
        line = invoice.lines.get()

        with self.assertRaisesMessage(ValueError, "tidak dapat diedit"):
            line.unit_price = Decimal("1")
            line.save()
        with self.assertRaisesMessage(ValueError, "tidak dapat dihapus"):
            invoice.delete()

    def test_invoice_is_isolated_between_tenants(self):
        invoice = self._invoice()
        other_customer = self._make_buyer(tenant=self.other_tenant, name="Pelanggan Dua")

        with self.assertRaisesMessage(ValueError, "Lot jamur tidak ditemukan"):
            create_mushroom_invoice(
                tenant=self.other_tenant, user=self.other_owner,
                customer_id=other_customer.pk, invoice_date=self.today,
                lines=[{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("5")}],
            )

        self.assertEqual(
            MushroomInvoice.objects.filter(tenant=self.other_tenant).count(), 0,
        )
        self.assertEqual(invoice.total, Decimal("300000.00"))


class MushroomPaymentTests(MushroomSalesTestCase):
    """Pembayaran sebagian/lunas dan jurnal kas."""

    def test_partial_payment_reduces_balance(self):
        invoice = self._invoice()

        payment = record_mushroom_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=self.today, amount=Decimal("100000"),
        )

        self.assertEqual(payment.amount, Decimal("100000.00"))
        self.assertEqual(invoice_balance(invoice), Decimal("200000.00"))

    def test_payment_posts_cash_journal(self):
        invoice = self._invoice()

        record_mushroom_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=self.today, amount=Decimal("100000"),
        )

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_payment",
        )
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1100"].debit, Decimal("100000.00"))
        self.assertEqual(lines["1200"].credit, Decimal("100000.00"))
        self.assertEqual(entry.total_debit, entry.total_credit)

    def test_payment_rejects_amount_above_balance(self):
        invoice = self._invoice()

        with self.assertRaisesMessage(ValueError, "melebihi sisa tagihan"):
            record_mushroom_payment(
                tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
                payment_date=self.today, amount=Decimal("300000.01"),
            )

        self.assertEqual(MushroomPayment.objects.filter(invoice=invoice).count(), 0)

    def test_payment_is_immutable(self):
        invoice = self._invoice()
        payment = record_mushroom_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=self.today, amount=Decimal("100000"),
        )

        with self.assertRaisesMessage(ValueError, "tidak dapat diedit"):
            payment.amount = Decimal("1")
            payment.save()
        with self.assertRaisesMessage(ValueError, "tidak dapat dihapus"):
            payment.delete()

    def test_payment_cannot_target_other_tenant_invoice(self):
        invoice = self._invoice()

        with self.assertRaisesMessage(ValueError, "Tagihan tidak ditemukan"):
            record_mushroom_payment(
                tenant=self.other_tenant, invoice_id=invoice.pk, user=self.other_owner,
                payment_date=self.today, amount=Decimal("1000"),
            )


class MushroomWriteOffTests(MushroomSalesTestCase):
    """Write-off jamur busuk dan afkir baglog akhir siklus."""

    def test_spoiled_mushroom_write_off_uses_average_cost(self):
        write_off = record_mushroom_write_off(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            write_off_date=self.today, category=MushroomWriteOff.Category.SPOILED,
            quantity_kg=Decimal("3"),
        )

        self.assertEqual(write_off.unit_cost, Decimal("700.00000000"))
        self.assertEqual(write_off.book_value, Decimal("2100.0000"))
        self.assertEqual(
            lot_mushroom_stock(self.allocation)["available_kg"], Decimal("47.0000"),
        )

    def test_spoiled_write_off_posts_expense_journal(self):
        write_off = record_mushroom_write_off(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            write_off_date=self.today, category=MushroomWriteOff.Category.SPOILED,
            quantity_kg=Decimal("3"),
        )

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_write_off", source_id=str(write_off.pk),
        )
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["6180"].debit, Decimal("2100.00"))
        self.assertEqual(lines["1330"].credit, Decimal("2100.00"))
        self.assertEqual(entry.total_debit, entry.total_credit)

    def test_spoiled_write_off_rejects_above_stock(self):
        with self.assertRaisesMessage(ValueError, "tidak mencukupi"):
            record_mushroom_write_off(
                tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
                write_off_date=self.today, category=MushroomWriteOff.Category.SPOILED,
                quantity_kg=Decimal("60"),
            )

        self.assertEqual(MushroomWriteOff.objects.filter(tenant=self.tenant).count(), 0)

    def test_baglog_retirement_reduces_rack_balance(self):
        write_off = record_mushroom_write_off(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            rack_id=self.rack.pk, write_off_date=self.today,
            category=MushroomWriteOff.Category.BAGLOG_RETIRED, quantity_baglog=20,
        )

        self.assertEqual(write_off.book_value, Decimal("20000.0000"))
        balance = sum(
            BaglogRackStockMovement.objects.filter(
                allocation=self.allocation, rack=self.rack,
            ).values_list("quantity_delta", flat=True)
        )
        # 100 baglog masuk, 10 diafkir saat panen, 20 diafkir di akhir siklus.
        self.assertEqual(balance, 70)

    def test_baglog_retirement_posts_expense_journal(self):
        write_off = record_mushroom_write_off(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            rack_id=self.rack.pk, write_off_date=self.today,
            category=MushroomWriteOff.Category.BAGLOG_RETIRED, quantity_baglog=20,
        )

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_write_off", source_id=str(write_off.pk),
        )
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["6180"].debit, Decimal("20000.00"))
        self.assertEqual(lines["1320"].credit, Decimal("20000.00"))

    def test_baglog_retirement_rejects_above_rack_balance(self):
        with self.assertRaisesMessage(ValueError, "melebihi saldo lot"):
            record_mushroom_write_off(
                tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
                rack_id=self.rack.pk, write_off_date=self.today,
                category=MushroomWriteOff.Category.BAGLOG_RETIRED, quantity_baglog=200,
            )

    def test_write_off_is_isolated_between_tenants(self):
        with self.assertRaisesMessage(ValueError, "Lot jamur tidak ditemukan"):
            record_mushroom_write_off(
                tenant=self.other_tenant, user=self.other_owner, allocation_id=self.allocation.pk,
                write_off_date=self.today, category=MushroomWriteOff.Category.SPOILED,
                quantity_kg=Decimal("3"),
            )


class MushroomLateCostTests(MushroomSalesTestCase):
    """True-up tarif fruiting setelah pool bulanan ditutup."""

    def test_fruiting_close_creates_late_cost_for_provisional_line(self):
        invoice = self._invoice()
        self._fruiting_pool()

        close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        late_cost = MushroomLateCost.objects.get(invoice_line=invoice.lines.get())
        # Tarif final 700/kg → HPP lot 900/kg → selisih 200/kg × 12 kg.
        self.assertEqual(late_cost.amount, Decimal("2400.0000"))
        self.assertEqual(late_cost.unit_cost_before, Decimal("700.00000000"))
        self.assertEqual(late_cost.unit_cost_after, Decimal("900.00000000"))
        self.assertEqual(late_cost.overhead_period.period, self.month_start)
        invoice.lines.get().refresh_from_db()
        self.assertEqual(invoice.lines.get().cost_status, MushroomInvoiceLine.CostStatus.FINAL)
        # Snapshot baris tagihan tidak ditimpa.
        self.assertEqual(invoice.lines.get().unit_cost, Decimal("700.00000000"))
        self.assertEqual(invoice.lines.get().cost_total, Decimal("8400.0000"))

    def test_late_cost_does_not_change_harvest_snapshot(self):
        self._invoice()
        self._fruiting_pool()

        close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        self.harvest.refresh_from_db()
        self.assertEqual(self.harvest.oh_per_kg, Decimal("500.00000000"))
        self.assertEqual(self.harvest.harvest_cost_total, Decimal("35000.0000"))

    def test_invoice_after_final_rate_is_final_without_late_cost(self):
        self._fruiting_pool()
        close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        invoice = self._invoice()

        line = invoice.lines.get()
        self.assertEqual(line.unit_cost, Decimal("900.00000000"))
        self.assertEqual(line.cost_total, Decimal("10800.0000"))
        self.assertEqual(line.cost_status, MushroomInvoiceLine.CostStatus.FINAL)
        self.assertEqual(MushroomLateCost.objects.filter(invoice_line=line).count(), 0)

    def test_late_cost_is_isolated_between_tenants(self):
        self._invoice()
        self._fruiting_pool()

        close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        self.assertEqual(MushroomLateCost.objects.filter(tenant=self.other_tenant).count(), 0)
        self.assertEqual(MushroomLateCost.objects.filter(tenant=self.tenant).count(), 1)


class MushroomLedgerTests(MushroomSalesTestCase):
    """Konsistensi buku besar: jurnal otomatis dan saldo persediaan 1330."""

    def test_invoice_posts_journal_without_manually_preparing_ledger(self):
        # Tenant belum pernah membuka halaman keuangan; buku besar disiapkan
        # otomatis oleh alur sumber (ensure_ledger) dan jurnal tetap terbit.
        self.assertTrue(FinanceSetting.objects.filter(tenant=self.tenant).exists())

        invoice = self._invoice()

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_invoice", source_id=str(invoice.pk),
        )
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.total_debit, entry.total_credit)

    def test_inventory_balance_matches_harvest_minus_sales_and_write_off(self):
        self._invoice()
        record_mushroom_write_off(
            tenant=self.tenant, user=self.owner, allocation_id=self.allocation.pk,
            write_off_date=self.today, category=MushroomWriteOff.Category.SPOILED,
            quantity_kg=Decimal("3"),
        )

        balance = self._account_balance("1330")

        # 35.000 nilai panen − 8.400 HPP terjual − 2.100 write-off = 24.500.
        self.assertEqual(balance, Decimal("24500.00"))

    def _account_balance(self, code):
        from finance.models import Account

        account = Account.objects.get(tenant=self.tenant, code=code)
        debit = sum(
            (line.debit for line in account.journal_lines.select_related("entry")), Decimal("0"),
        )
        credit = sum(
            (line.credit for line in account.journal_lines.select_related("entry")), Decimal("0"),
        )
        return debit - credit


class MushroomSalesPageTests(MushroomSalesTestCase):
    """Halaman penjualan: entitlement, peran, dan alur POST."""

    def test_page_requires_feature_entitlement(self):
        PlanFeature.objects.filter(
            plan=self.basic, feature__code="mushroom-invoice",
        ).delete()
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_other_tenant_page_does_not_show_invoices(self):
        self._invoice()
        self.client.force_login(self.other_owner)

        page = self.client.get(self.url)

        self.assertEqual(page.status_code, 200)
        self.assertEqual(list(page.context["invoices"]), [])
        self.assertEqual(page.context["metrics"]["invoice_count"], 0)

    def test_operator_can_open_page_but_cannot_post(self):
        operator = self.User.objects.create_user("operator-sales", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)

        page = self.client.get(self.url)

        self.assertEqual(page.status_code, 200)
        self.assertFalse(page.context["can_manage"])

    def test_post_creates_invoice_and_redirects(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "create_invoice",
            "customer": self.customer.pk,
            "invoice_date": self.today.isoformat(),
            "note": "Pengiriman pagi",
            "lines-TOTAL_FORMS": "1",
            "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0",
            "lines-MAX_NUM_FORMS": "1000",
            "lines-0-allocation": self.allocation.pk,
            "lines-0-quantity_kg": "12",
            "lines-0-unit_price": "",
        })

        self.assertEqual(response.status_code, 302)
        invoice = MushroomInvoice.objects.get(tenant=self.tenant)
        self.assertEqual(invoice.total, Decimal("300000.00"))
        self.assertEqual(invoice.lines.get().unit_cost, Decimal("700.00000000"))

    def test_post_rejects_quantity_above_stock(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "create_invoice",
            "customer": self.customer.pk,
            "invoice_date": self.today.isoformat(),
            "lines-TOTAL_FORMS": "1",
            "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0",
            "lines-MAX_NUM_FORMS": "1000",
            "lines-0-allocation": self.allocation.pk,
            "lines-0-quantity_kg": "80",
            "lines-0-unit_price": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(MushroomInvoice.objects.filter(tenant=self.tenant).exists())

    def test_post_records_price(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "save_price",
            "variety": self.allocation.variety.pk,
            "customer": "",
            "price_per_kg": "27.500",
            "effective_from": self.today.isoformat(),
        })

        self.assertEqual(response.status_code, 302)
        price = MushroomSalePrice.objects.get(
            tenant=self.tenant, customer__isnull=True, price_per_kg=Decimal("27500.00"),
        )
        self.assertEqual(price.effective_from, self.today)

    def test_post_records_payment(self):
        invoice = self._invoice()
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "record_payment",
            "invoice": invoice.pk,
            "payment_date": self.today.isoformat(),
            "amount": "100.000",
            "reference": "TRX-1",
            "note": "",
        })

        self.assertEqual(response.status_code, 302)
        payment = MushroomPayment.objects.get(invoice=invoice)
        self.assertEqual(payment.amount, Decimal("100000.00"))
        self.assertEqual(invoice_balance(invoice), Decimal("200000.00"))

    def test_post_records_spoilage_write_off(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "write_off_spoiled",
            "allocation": self.allocation.pk,
            "quantity_kg": "3",
            "note": "Busuk overnight",
        })

        self.assertEqual(response.status_code, 302)
        write_off = MushroomWriteOff.objects.get(tenant=self.tenant)
        self.assertEqual(write_off.book_value, Decimal("2100.0000"))

    def test_post_records_baglog_retirement(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "write_off_baglog",
            "allocation": self.allocation.pk,
            "rack": self.rack.pk,
            "quantity_baglog": "20",
            "note": "Selesai siklus",
        })

        self.assertEqual(response.status_code, 302)
        write_off = MushroomWriteOff.objects.get(tenant=self.tenant)
        self.assertEqual(write_off.book_value, Decimal("20000.0000"))


class MushroomMonthlyRecapTests(MushroomSalesTestCase):
    """Rekap bulanan: panen, tarif fruiting, penjualan, dan write-off."""

    def test_recap_row_matches_hand_calculated_month(self):
        self._invoice()

        row = mushroom_monthly_recap(self.tenant, months=12)[0]

        self.assertEqual(row["month"], self.month_start)
        self.assertEqual(row["harvest_kg"], Decimal("50.0000"))
        self.assertEqual(row["avg_cost_per_kg"], Decimal("700.00000000"))
        self.assertEqual(row["sold_kg"], Decimal("12.0000"))
        self.assertEqual(row["revenue"], Decimal("300000.00"))
        self.assertEqual(row["cogs"], Decimal("8400.00"))
        self.assertEqual(row["late_cost"], Decimal("0.00"))
        self.assertEqual(row["margin"], Decimal("291600.00"))
        self.assertEqual(row["invoice_count"], 1)

    def test_recap_reflects_final_fruiting_rate_and_late_cost(self):
        self._invoice()
        self._fruiting_pool()
        close_fruiting_month(
            tenant=self.tenant, user=self.owner, month_start=self.month_start,
        )

        row = mushroom_monthly_recap(self.tenant, months=12)[0]

        # Pool final 35.000 / 50 kg = 700/kg → HPP lot 900/kg.
        self.assertEqual(row["fruiting_rate"], Decimal("700.00000000"))
        self.assertTrue(row["fruiting_is_final"])
        self.assertEqual(row["avg_cost_per_kg"], Decimal("900.00000000"))
        # late cost (900 − 700) × 12 kg = 2.400.
        self.assertEqual(row["late_cost"], Decimal("2400.00"))
        self.assertEqual(row["cogs"], Decimal("10800.00"))
        self.assertEqual(row["margin"], Decimal("289200.00"))

    def test_recap_lists_month_with_pool_only_and_skips_empty_months(self):
        rows = mushroom_monthly_recap(self.tenant, months=12)

        # Bulan berjalan (panen + tagihan) lalu bulan sebelumnya (pool final
        # 500/kg tanpa panen); bulan tanpa aktivitas tidak ditampilkan.
        self.assertEqual([row["month"] for row in rows], [
            self.month_start, (self.month_start - timedelta(days=1)).replace(day=1),
        ])
        self.assertEqual(rows[1]["fruiting_rate"], Decimal("500.00000000"))
        self.assertEqual(rows[1]["harvest_kg"], Decimal("0.0000"))
        self.assertEqual(rows[1]["revenue"], Decimal("0.00"))

    def test_recap_is_isolated_between_tenants(self):
        self._invoice()

        self.assertEqual(mushroom_monthly_recap(self.other_tenant, months=12), [])
        other_summary = mushroom_month_summary(self.other_tenant, self.month_start)
        self.assertEqual(other_summary["revenue"], Decimal("0.00"))
        self.assertEqual(other_summary["invoice_count"], 0)

    def test_page_shows_recap_tab_and_respects_month_filter(self):
        self._invoice()
        self.client.force_login(self.owner)

        page = self.client.get(self.url)

        self.assertContains(page, "mushroom-recap-panel")
        self.assertEqual(page.context["monthly_recap"][0]["revenue"], Decimal("300000.00"))
        self.assertEqual(page.context["monthly_metrics"]["revenue"], Decimal("300000.00"))

        previous_month = (self.month_start - timedelta(days=1)).replace(day=1)
        page = self.client.get(self.url, {"month": f"{previous_month:%Y-%m}"})

        self.assertEqual(page.context["monthly_metrics"]["revenue"], Decimal("0.00"))
        self.assertEqual(page.context["month_value"], f"{previous_month:%Y-%m}")


class MushroomDashboardCardTests(MushroomSalesTestCase):
    """Kartu Jamur Segar di dashboard mengikuti entitlement paket."""

    def test_dashboard_shows_mushroom_card_with_metrics(self):
        self.client.force_login(self.owner)

        page = self.client.get(reverse("dashboard"))

        self.assertIsNotNone(page.context["mushroom_summary"])
        self.assertEqual(page.context["mushroom_summary"]["harvest_kg"], Decimal("50.0000"))
        self.assertEqual(page.context["mushroom_summary"]["available_kg"], Decimal("50.0000"))
        self.assertEqual(page.context["mushroom_summary"]["revenue"], Decimal("0.00"))
        self.assertContains(page, "Jamur Segar")
        self.assertContains(page, reverse("mushroom-invoice"))

    def test_dashboard_hides_mushroom_card_without_feature(self):
        PlanFeature.objects.filter(
            plan=self.basic, feature__code="mushroom-sales",
        ).delete()
        self.client.force_login(self.owner)

        page = self.client.get(reverse("dashboard"))

        self.assertIsNone(page.context["mushroom_summary"])
        self.assertNotContains(page, "Ringkasan panen dan penjualan jamur segar")
