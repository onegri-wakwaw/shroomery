from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from finance.api import post_material_receipt, post_purchase_payment
from finance.models import Account, FinanceSetting, JournalEntry
from finance.services import close_period, get_open_period, initialize_tenant, post_journal
from tenancy.domain.inventory.material_purchases import (
    create_purchase_draft, pay_purchase, purchase_remaining, receive_purchase,
)
from tenancy.models import (
    Customer, Material, MaterialBalance, MaterialMovement,
    MaterialPurchasePayment, Membership, Plan, Subscription, Tenant,
    TenantCustomer, UnitOfMeasure,
)
from tenancy.services import feature_enabled


class PurchaseFinanceIntegrationTests(TestCase):
    def setUp(self):
        call_command("seed_catalog", verbosity=0)
        user_model = get_user_model()
        self.owner = user_model.objects.create_user("purchase-finance-owner", password="SecurePass123!")
        self.admin = user_model.objects.create_user("purchase-finance-admin", password="SecurePass123!")
        self.tenant = Tenant.objects.create(
            name="Kebun Pembelian", slug="kebun-pembelian", status=Tenant.Status.ACTIVE,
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
        self.supplier = TenantCustomer.objects.create(
            tenant=self.tenant,
            customer=Customer.objects.create(name="Pemasok Dedak"),
            is_supplier=True,
        )

    def _draft(self, *, payment_type="cash", supplier=None, extra_cost="0", quantity="10", unit_cost="1000"):
        return create_purchase_draft(
            tenant=self.tenant,
            user=self.owner,
            purchase_date=self.today,
            supplier=supplier,
            payment_type=payment_type,
            extra_cost=Decimal(extra_cost),
            note="",
            line_data=[{
                "material": self.material,
                "quantity": Decimal(quantity),
                "unit_cost": Decimal(unit_cost),
            }],
        )

    def _journal(self, purchase):
        return JournalEntry.objects.get(
            tenant=self.tenant, source_key=f"purchase:{purchase.pk}",
        )

    def _credit_purchase(self, *, quantity="10", unit_cost="1000", extra_cost="0"):
        purchase = self._draft(
            payment_type="credit", supplier=self.supplier,
            quantity=quantity, unit_cost=unit_cost, extra_cost=extra_cost,
        )
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)
        purchase.refresh_from_db()
        return purchase

    def _pay(self, purchase, *, amount="4000", user=None, date=None):
        return pay_purchase(
            tenant=self.tenant, purchase_id=purchase.pk, user=user or self.owner,
            payment_date=date or self.today, amount=Decimal(amount),
            reference="TRF-1", note="",
        )

    def test_cash_purchase_posts_inventory_and_cash_for_owner(self):
        purchase = self._draft(payment_type="cash")
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)

        entry = self._journal(purchase)
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.PURCHASE)
        self.assertEqual(entry.date, self.today)
        self.assertEqual(entry.source_type, "material_purchase")
        self.assertEqual(entry.source_id, str(purchase.pk))
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1300"].debit, Decimal("10000.00"))
        self.assertEqual(lines["1100"].credit, Decimal("10000.00"))
        self.assertEqual(entry.lines.count(), 2)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.inventory_value, Decimal("10000.00000000"))

    def test_credit_purchase_posts_inventory_and_payable_with_supplier_party(self):
        purchase = self._draft(
            payment_type="credit", supplier=self.supplier, extra_cost="300",
        )
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)

        entry = self._journal(purchase)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1300"].debit, Decimal("10300.00"))
        self.assertEqual(lines["2100"].credit, Decimal("10300.00"))
        self.assertEqual(entry.party_type, "supplier")
        self.assertEqual(entry.party_id, str(self.supplier.customer_id))
        self.assertEqual(entry.party_name, "Pemasok Dedak")

    def test_admin_receipt_creates_draft_until_owner_posts(self):
        purchase = self._draft(payment_type="cash")
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.admin)

        entry = self._journal(purchase)
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)
        self.assertIsNone(entry.posted_by_id)
        post_journal(entry, user=self.owner)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.posted_by, self.owner)

    def test_receipt_without_finance_feature_keeps_stock_flow_working(self):
        other_tenant = Tenant.objects.create(
            name="Kebun Tanpa Keuangan", slug="kebun-tanpa-keuangan", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other_tenant, role=Membership.Role.OWNER)
        unit = UnitOfMeasure.objects.create(tenant=other_tenant, code="kg", name="Kilogram")
        material = Material.objects.create(tenant=other_tenant, name="Dedak lain", unit=unit)
        MaterialBalance.objects.create(material=material)
        purchase = create_purchase_draft(
            tenant=other_tenant, user=self.owner, purchase_date=self.today,
            supplier=None, payment_type="cash", extra_cost=Decimal("0"), note="",
            line_data=[{"material": material, "quantity": Decimal("2"), "unit_cost": Decimal("500")}],
        )

        self.assertFalse(feature_enabled(other_tenant, "finance"))
        receive_purchase(tenant=other_tenant, purchase_id=purchase.pk, user=self.owner)

        self.assertFalse(FinanceSetting.objects.filter(tenant=other_tenant).exists())
        material.balance.refresh_from_db()
        self.assertEqual(material.balance.on_hand, Decimal("2"))
        self.assertFalse(JournalEntry.objects.filter(tenant=other_tenant).exists())

    def test_receipt_auto_initializes_ledger_and_posts_journal(self):
        other_tenant = Tenant.objects.create(
            name="Kebun Auto Jurnal", slug="kebun-auto-jurnal", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other_tenant, role=Membership.Role.OWNER)
        Subscription.objects.create(
            tenant=other_tenant, plan=Plan.objects.get(code=Plan.Code.BASIC),
            status=Subscription.Status.ACTIVE,
        )
        unit = UnitOfMeasure.objects.create(tenant=other_tenant, code="kg", name="Kilogram")
        material = Material.objects.create(tenant=other_tenant, name="Dedak auto", unit=unit)
        MaterialBalance.objects.create(material=material)
        purchase = create_purchase_draft(
            tenant=other_tenant, user=self.owner, purchase_date=self.today,
            supplier=None, payment_type="cash", extra_cost=Decimal("0"), note="",
            line_data=[{"material": material, "quantity": Decimal("2"), "unit_cost": Decimal("500")}],
        )

        self.assertFalse(FinanceSetting.objects.filter(tenant=other_tenant).exists())
        receive_purchase(tenant=other_tenant, purchase_id=purchase.pk, user=self.owner)

        self.assertTrue(FinanceSetting.objects.filter(tenant=other_tenant).exists())
        entry = JournalEntry.objects.get(
            tenant=other_tenant, source_key=f"purchase:{purchase.pk}",
        )
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1300"].debit, Decimal("1000.00"))
        self.assertEqual(lines["1100"].credit, Decimal("1000.00"))
        material.balance.refresh_from_db()
        self.assertEqual(material.balance.on_hand, Decimal("2"))

    def test_receipt_backdated_before_ledger_start_is_recognized_at_ledger_start(self):
        purchase = self._draft(payment_type="cash")
        journal = post_material_receipt(
            tenant=self.tenant, purchase_id=purchase.pk, reference="TRF-LAMA",
            date_value=self.today - timedelta(days=1), total=Decimal("10000"),
            payment_type="cash", user=self.owner,
        )
        self.assertEqual(journal.date, self.today)
        self.assertIn("diakui saat mulai buku besar", journal.description)

    def test_closed_period_rolls_back_receipt_and_stock(self):
        purchase = self._draft(payment_type="cash")
        period = get_open_period(self.tenant, self.today)
        close_period(period, user=self.owner)

        with self.assertRaisesMessage(ValueError, "Jurnal pembelian gagal dibuat"):
            receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)

        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "draft")
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("0"))
        self.assertFalse(MaterialMovement.objects.filter(purchase_line__purchase=purchase).exists())
        self.assertFalse(JournalEntry.objects.filter(tenant=self.tenant).exists())

    def test_posting_same_receipt_twice_reuses_journal(self):
        purchase = self._draft(payment_type="cash")
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)
        entry = self._journal(purchase)

        purchase.refresh_from_db()
        again = post_material_receipt(
            tenant=self.tenant, purchase_id=purchase.pk, reference=purchase.reference,
            date_value=purchase.received_date, total=Decimal("10000"),
            payment_type="cash", user=self.owner,
        )

        self.assertEqual(again.pk, entry.pk)
        self.assertEqual(JournalEntry.objects.filter(tenant=self.tenant, source_key=f"purchase:{purchase.pk}").count(), 1)

    def test_purchase_form_requires_explicit_payment_type(self):
        self.client.force_login(self.owner)
        page = self.client.get("/stock/materials/purchases/")
        self.assertContains(page, "Tunai")
        self.assertContains(page, "Kredit")

        response = self.client.post("/stock/materials/purchases/new/", {
            "purchase_date": self.today.isoformat(), "extra_cost": "0",
            "lines-0-material": str(self.material.pk),
            "lines-0-quantity": "1", "lines-0-unit_cost": "1000",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pilih tunai atau kredit")
        self.assertEqual(self.tenant.material_purchases.count(), 0)

    def test_purchase_service_rejects_unknown_payment_type(self):
        with self.assertRaisesMessage(ValueError, "tunai atau kredit"):
            self._draft(payment_type="bank")

    def test_cash_purchase_reduces_mapped_cash_account_only_after_posting(self):
        cash = Account.objects.get(tenant=self.tenant, code="1100")
        purchase = self._draft(payment_type="cash")
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)
        entry = self._journal(purchase)
        line = entry.lines.get(account=cash)
        self.assertEqual(line.credit, Decimal("10000.00"))
        self.assertEqual(line.debit, Decimal("0.00"))

    def test_owner_can_pay_credit_purchase_in_parts(self):
        purchase = self._credit_purchase()

        first = self._pay(purchase, amount="4000")
        self.assertEqual(purchase_remaining(purchase), Decimal("6000.00"))
        second = self._pay(purchase, amount="6000")

        self.assertEqual(purchase_remaining(purchase), Decimal("0.00"))
        self.assertEqual(
            MaterialPurchasePayment.objects.filter(purchase=purchase).count(), 2,
        )
        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_key=f"purchase_payment:{first.pk}",
        )
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.entry_type, JournalEntry.EntryType.PURCHASE_PAYMENT)
        self.assertEqual(entry.source_type, "material_purchase_payment")
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["2100"].debit, Decimal("4000.00"))
        self.assertEqual(lines["1100"].credit, Decimal("4000.00"))
        self.assertEqual(entry.party_name, "Pemasok Dedak")
        self.assertEqual(second.purchase_id, purchase.pk)

    def test_admin_payment_creates_draft_until_owner_posts(self):
        purchase = self._credit_purchase()

        payment = self._pay(purchase, user=self.admin)
        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_key=f"purchase_payment:{payment.pk}",
        )
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)

    def test_payment_rejects_overpay_cash_purchase_and_early_date(self):
        credit = self._credit_purchase()
        with self.assertRaisesMessage(ValueError, "melebihi sisa utang"):
            self._pay(credit, amount="10000.01")

        cash = self._draft(payment_type="cash")
        receive_purchase(tenant=self.tenant, purchase_id=cash.pk, user=self.owner)
        with self.assertRaisesMessage(ValueError, "Pembelian tunai"):
            self._pay(cash)

        with self.assertRaisesMessage(ValueError, "sebelum tanggal penerimaan"):
            self._pay(credit, date=self.today - timezone.timedelta(days=1))

    def test_payment_before_receipt_is_rejected(self):
        purchase = self._draft(
            payment_type="credit", supplier=self.supplier,
        )
        with self.assertRaisesMessage(ValueError, "sudah diterima"):
            self._pay(purchase)

    def test_other_tenant_cannot_pay_purchase(self):
        purchase = self._credit_purchase()
        other = Tenant.objects.create(
            name="Kebun Lain", slug="kebun-lain", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other, role=Membership.Role.OWNER)

        with self.assertRaisesMessage(ValueError, "tidak ditemukan"):
            pay_purchase(
                tenant=other, purchase_id=purchase.pk, user=self.owner,
                payment_date=self.today, amount=Decimal("1000"),
            )
        self.assertFalse(MaterialPurchasePayment.objects.exists())

    def test_payment_without_finance_feature_keeps_working(self):
        other = Tenant.objects.create(
            name="Kebun Tanpa Jurnal", slug="kebun-tanpa-jurnal",
            status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other, role=Membership.Role.OWNER)
        unit = UnitOfMeasure.objects.create(tenant=other, code="kg", name="Kilogram")
        material = Material.objects.create(tenant=other, name="Dedak lain", unit=unit)
        MaterialBalance.objects.create(material=material)
        purchase = create_purchase_draft(
            tenant=other, user=self.owner, purchase_date=self.today,
            supplier=None, payment_type="credit", extra_cost=Decimal("0"), note="",
            line_data=[{"material": material, "quantity": Decimal("2"), "unit_cost": Decimal("500")}],
        )
        receive_purchase(tenant=other, purchase_id=purchase.pk, user=self.owner)

        payment = pay_purchase(
            tenant=other, purchase_id=purchase.pk, user=self.owner,
            payment_date=self.today, amount=Decimal("500"),
        )

        self.assertEqual(payment.amount, Decimal("500.00"))
        self.assertFalse(FinanceSetting.objects.filter(tenant=other).exists())
        self.assertFalse(JournalEntry.objects.filter(tenant=other).exists())

    def test_payment_auto_initializes_ledger_and_posts_journal(self):
        other = Tenant.objects.create(
            name="Kebun Auto Bayar", slug="kebun-auto-bayar",
            status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other, role=Membership.Role.OWNER)
        Subscription.objects.create(
            tenant=other, plan=Plan.objects.get(code=Plan.Code.BASIC),
            status=Subscription.Status.ACTIVE,
        )
        unit = UnitOfMeasure.objects.create(tenant=other, code="kg", name="Kilogram")
        material = Material.objects.create(tenant=other, name="Dedak auto", unit=unit)
        MaterialBalance.objects.create(material=material)
        purchase = create_purchase_draft(
            tenant=other, user=self.owner, purchase_date=self.today,
            supplier=None, payment_type="credit", extra_cost=Decimal("0"), note="",
            line_data=[{"material": material, "quantity": Decimal("2"), "unit_cost": Decimal("500")}],
        )
        receive_purchase(tenant=other, purchase_id=purchase.pk, user=self.owner)

        payment = pay_purchase(
            tenant=other, purchase_id=purchase.pk, user=self.owner,
            payment_date=self.today, amount=Decimal("500"),
        )

        self.assertEqual(payment.amount, Decimal("500.00"))
        self.assertTrue(FinanceSetting.objects.filter(tenant=other).exists())
        receipt = JournalEntry.objects.get(
            tenant=other, source_key=f"purchase:{purchase.pk}",
        )
        self.assertEqual(receipt.status, JournalEntry.Status.POSTED)
        entry = JournalEntry.objects.get(
            tenant=other, source_key=f"purchase_payment:{payment.pk}",
        )
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["2100"].debit, Decimal("500.00"))
        self.assertEqual(lines["1100"].credit, Decimal("500.00"))

    def test_closed_period_rolls_back_payment(self):
        purchase = self._credit_purchase()
        period = get_open_period(self.tenant, self.today)
        close_period(period, user=self.owner)

        with self.assertRaisesMessage(ValueError, "Jurnal pembayaran pembelian gagal dibuat"):
            self._pay(purchase)

        self.assertFalse(MaterialPurchasePayment.objects.exists())

    def test_payment_posting_is_idempotent(self):
        purchase = self._credit_purchase()
        payment = self._pay(purchase)
        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_key=f"purchase_payment:{payment.pk}",
        )

        again = post_purchase_payment(
            tenant=self.tenant, payment_id=payment.pk, purchase_id=purchase.pk,
            reference=purchase.reference, date_value=self.today,
            amount=Decimal("4000"), supplier_id=self.supplier.customer_id,
            supplier_name="Pemasok Dedak", user=self.owner,
        )

        self.assertEqual(again.pk, entry.pk)
        self.assertEqual(
            JournalEntry.objects.filter(
                tenant=self.tenant, source_key=f"purchase_payment:{payment.pk}",
            ).count(), 1,
        )

    def test_purchases_page_posts_payment(self):
        purchase = self._credit_purchase()
        self.client.force_login(self.owner)

        page = self.client.get("/stock/materials/purchases/")
        self.assertContains(page, "Sisa utang")
        self.assertContains(page, "Bayar utang")

        response = self.client.post("/stock/materials/purchases/pay/", {
            "purchase": str(purchase.pk), "payment_date": self.today.isoformat(),
            "amount": "4000", "reference": "TRF-1", "note": "",
        })

        self.assertRedirects(response, "/stock/materials/purchases/")
        self.assertTrue(MaterialPurchasePayment.objects.filter(purchase=purchase).exists())

    def test_purchases_page_keeps_overpay_error_in_modal(self):
        purchase = self._credit_purchase()
        self.client.force_login(self.owner)

        response = self.client.post("/stock/materials/purchases/pay/", {
            "purchase": str(purchase.pk), "payment_date": self.today.isoformat(),
            "amount": "10.000,01", "reference": "", "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "melebihi sisa utang")
        self.assertFalse(MaterialPurchasePayment.objects.exists())

    def test_other_tenant_cannot_post_payment_or_see_amount(self):
        purchase = self._credit_purchase()
        other = Tenant.objects.create(
            name="Kebun Tetangga", slug="kebun-tetangga", status=Tenant.Status.ACTIVE,
        )
        Membership.objects.create(user=self.owner, tenant=other, role=Membership.Role.OWNER)
        Subscription.objects.create(
            tenant=other, plan=Plan.objects.get(code=Plan.Code.BASIC),
            status=Subscription.Status.ACTIVE,
        )
        self.client.force_login(self.owner)
        session = self.client.session
        session["tenant_id"] = other.pk
        session.save()

        response = self.client.post("/stock/materials/purchases/pay/", {
            "purchase": str(purchase.pk),
            "payment_date": self.today.isoformat(),
            "amount": "4.000,00", "reference": "", "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(MaterialPurchasePayment.objects.exists())

        page = self.client.get("/stock/materials/purchases/")
        self.assertNotContains(page, purchase.reference)

    def test_staff_role_cannot_open_payment_endpoint(self):
        self._credit_purchase()
        staff = get_user_model().objects.create_user("staff-pembelian", password="SecurePass123!")
        Membership.objects.create(
            tenant=self.tenant, user=staff, role=Membership.Role.OPERATOR,
        )
        self.client.force_login(staff)

        response = self.client.post("/stock/materials/purchases/pay/", {})

        self.assertEqual(response.status_code, 403)
        self.assertFalse(MaterialPurchasePayment.objects.exists())
