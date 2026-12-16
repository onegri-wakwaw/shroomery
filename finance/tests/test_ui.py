from datetime import date
from decimal import Decimal

from django.urls import reverse

from finance.models import Account, AccountMapping, FinanceAuditLog, JournalEntry, OpeningBalanceBatch
from finance.services import COA_TEMPLATE, create_journal, create_opening_batch, initialize_tenant
from finance.tests.test_foundation import FinanceFoundationTestCase
from tenancy.models import Membership, Plan, Subscription, Tenant


class FinanceUiTests(FinanceFoundationTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.owner)

    def test_dashboard_and_reports_render(self):
        dashboard = self.client.get(reverse("finance-dashboard"), {"as_of": "2026-02-20"})
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Laporan utama")
        self.assertContains(dashboard, "Laba Rugi")
        self.assertContains(dashboard, "Neraca")
        self.assertContains(dashboard, "Neraca Saldo")
        self.assertContains(dashboard, "Rincian buku besar")
        self.assertContains(dashboard, "Overhead umum dan upah produksi belum terintegrasi penuh")
        self.assertContains(dashboard, "bukan aging invoice")
        self.assertContains(dashboard, "/finance/laporan/laba-rugi/?start=2026-02-01&end=2026-02-20")
        self.assertContains(dashboard, "/finance/laporan/neraca/?as_of=2026-02-20")
        self.assertContains(dashboard, "/finance/laporan/neraca-saldo/?as_of=2026-02-20")
        self.assertNotContains(dashboard, "Arus Kas")
        urls = [
            reverse("finance-accounts"),
            reverse("finance-journals"),
            reverse("finance-journal-create"),
            reverse("finance-opening"),
            reverse("finance-report-trial"),
            reverse("finance-report-income"),
            reverse("finance-report-balance"),
            reverse("finance-report-ledger"),
        ]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

    def test_ledger_account_selector_reloads_on_change(self):
        response = self.client.get(reverse("finance-report-ledger"), {"account": self.cash.pk})
        self.assertContains(response, 'id="account" name="account" class="form-field" onchange="this.form.submit()"')

    def test_dashboard_flags_coa_that_auto_setup_cannot_repair(self):
        # Mapping yang hilang diperbaiki otomatis; akun yang diubah owner tidak.
        AccountMapping.objects.filter(
            tenant=self.tenant, key="RAW_MATERIAL_INVENTORY",
        ).delete()
        response = self.client.get(reverse("finance-dashboard"), {"as_of": "2026-02-20"})
        self.assertTrue(response.context["setup_ready"])

        Account.objects.filter(tenant=self.tenant, code="1300").update(is_active=False)
        response = self.client.get(reverse("finance-dashboard"), {"as_of": "2026-02-20"})

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["setup_ready"])
        self.assertContains(response, "COA standar belum lengkap/valid")
        self.assertNotContains(response, "Laporan utama")

        journal_response = self.client.post(reverse("finance-journal-create"), {
            "date": "2026-02-20", "description": "Jurnal harus ditolak",
        })
        self.assertEqual(journal_response.status_code, 200)
        self.assertFalse(JournalEntry.objects.filter(
            tenant=self.tenant, description="Jurnal harus ditolak",
        ).exists())

        opening_response = self.client.post(reverse("finance-opening-create"), {
            "cutover_date": "2026-01-31", "notes": "Tidak boleh dibuat",
        })
        self.assertEqual(opening_response.status_code, 302)
        self.assertFalse(OpeningBalanceBatch.objects.filter(tenant=self.tenant).exists())

    def test_owner_can_create_and_post_journal(self):
        response = self.client.post(reverse("finance-journal-create"), {
            "date": "2026-01-15",
            "description": "Setoran modal lewat UI",
            "account_1": self.cash.pk,
            "debit_1": "1.000",
            "credit_1": "",
            "memo_1": "Kas",
            "account_2": self.equity.pk,
            "debit_2": "",
            "credit_2": "1.000",
            "memo_2": "Modal",
        })
        self.assertEqual(response.status_code, 302)
        entry = JournalEntry.objects.get(tenant=self.tenant, description="Setoran modal lewat UI")
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)
        detail = self.client.get(reverse("finance-journal-detail", args=[entry.pk]))
        self.assertContains(detail, "Setoran modal lewat UI")
        self.assertContains(detail, '<p class="mt-2 font-semibold">Rp 1.000</p>', count=2)
        journal_list = self.client.get(reverse("finance-journals"))
        self.assertContains(journal_list, '<td class="text-right">Rp 1.000</td>', count=1)
        posting = self.client.post(reverse("finance-journal-post", args=[entry.pk]))
        self.assertEqual(posting.status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)

    def test_journal_and_opening_actions_are_tenant_scoped(self):
        initialize_tenant(self.other_tenant, user=self.other_owner, year=2026)
        other_cash = Account.objects.get(tenant=self.other_tenant, code="1100")
        other_equity = Account.objects.get(tenant=self.other_tenant, code="3100")
        other_entry = create_journal(
            tenant=self.other_tenant,
            date_value=date(2026, 1, 15),
            description="Milik tenant lain",
            lines=[
                {"account": other_cash, "debit": Decimal("100")},
                {"account": other_equity, "credit": Decimal("100")},
            ],
            user=self.other_owner,
        )
        self.assertEqual(self.client.get(reverse("finance-journal-detail", args=[other_entry.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("finance-journal-post", args=[other_entry.pk])).status_code, 404)
        other_batch = create_opening_batch(
            self.other_tenant,
            cutover_date=date(2026, 1, 31),
            lines=[
                {"account": other_cash, "debit": Decimal("100"), "support_reference": "BA-02"},
                {"account": other_equity, "credit": Decimal("100"), "support_reference": "BA-02"},
            ],
            user=self.other_owner,
        )
        self.assertEqual(self.client.post(reverse("finance-opening-approve", args=[other_batch.pk])).status_code, 404)

    def test_admin_can_create_but_not_post_journal(self):
        self.client.force_login(self.admin)
        self.client.post(reverse("finance-journal-create"), {
            "date": "2026-01-15",
            "description": "Draft admin",
            "account_1": self.cash.pk,
            "debit_1": "500",
            "account_2": self.equity.pk,
            "credit_2": "500",
        })
        entry = JournalEntry.objects.get(tenant=self.tenant, description="Draft admin")
        response = self.client.post(reverse("finance-journal-post", args=[entry.pk]))
        self.assertEqual(response.status_code, 403)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)

    def test_account_edit_is_owner_only_and_tenant_scoped(self):
        initialize_tenant(self.other_tenant, user=self.other_owner, year=2026)
        other_account = Account.objects.get(tenant=self.other_tenant, code="1100")
        self.assertEqual(self.client.get(reverse("finance-account-edit", args=[other_account.pk])).status_code, 404)
        self.client.force_login(self.admin)
        response = self.client.get(reverse("finance-account-edit", args=[self.cash.pk]))
        self.assertEqual(response.status_code, 403)

    def test_account_edit_writes_audit_log(self):
        response = self.client.post(reverse("finance-account-edit", args=[self.cash.pk]), {
            "name": "Kas Utama", "report_group": "current_asset", "is_active": "on",
        })
        self.assertEqual(response.status_code, 302)
        log = FinanceAuditLog.objects.filter(
            tenant=self.tenant, object_type="Account", action=FinanceAuditLog.Action.UPDATE,
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.before["name"], "Kas")
        self.assertEqual(log.after["name"], "Kas Utama")

    def test_opening_balance_ui_flow(self):
        response = self.client.post(reverse("finance-opening-create"), {
            "cutover_date": "2026-01-31",
            "notes": "Cutover awal",
            "account_1": self.cash.pk,
            "debit_1": "2.000",
            "support_reference_1": "BA-01",
            "account_2": self.equity.pk,
            "credit_2": "2.000",
            "support_reference_2": "BA-01",
        })
        self.assertEqual(response.status_code, 302)
        batch = OpeningBalanceBatch.objects.get(tenant=self.tenant)
        self.assertEqual(batch.status, OpeningBalanceBatch.Status.DRAFT)
        self.client.post(reverse("finance-opening-approve", args=[batch.pk]))
        batch.refresh_from_db()
        self.assertEqual(batch.status, OpeningBalanceBatch.Status.APPROVED)
        self.client.post(reverse("finance-opening-post", args=[batch.pk]))
        batch.refresh_from_db()
        self.assertEqual(batch.status, OpeningBalanceBatch.Status.LOCKED)
        self.assertIsNotNone(batch.journal)
        self.assertIsNotNone(batch.locked_at)

    def test_viewer_cannot_open_journal_form(self):
        viewer = self.User.objects.create_user("viewer", password="SecurePass123!")
        Membership.objects.create(user=viewer, tenant=self.tenant, role=Membership.Role.VIEWER)
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(reverse("finance-journal-create")).status_code, 403)
        self.assertEqual(self.client.get(reverse("finance-opening")).status_code, 200)
        dashboard = self.client.get(reverse("finance-dashboard"))
        self.assertNotContains(dashboard, "Bagan akun")
        self.assertNotContains(dashboard, "Saldo awal</a>")

    def test_admin_dashboard_auto_initializes_ledger(self):
        tenant = Tenant.objects.create(name="Kebun Empat", slug="kebun-empat", status=Tenant.Status.ACTIVE)
        admin = self.User.objects.create_user("admin-empat", password="SecurePass123!")
        Membership.objects.create(user=admin, tenant=tenant, role=Membership.Role.ADMIN)
        Subscription.objects.create(tenant=tenant, plan=Plan.objects.get(code=Plan.Code.BASIC), status=Subscription.Status.ACTIVE)
        self.client.force_login(admin)
        response = self.client.get(reverse("finance-dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Account.objects.filter(tenant=tenant).count(), len(COA_TEMPLATE))
        self.assertNotContains(response, "Buku besar belum siap")

    def test_uninitialized_tenant_pages_are_ready_after_auto_setup(self):
        tenant = Tenant.objects.create(name="Kebun Tiga", slug="kebun-tiga", status=Tenant.Status.ACTIVE)
        owner = self.User.objects.create_user("owner-tiga", password="SecurePass123!")
        Membership.objects.create(user=owner, tenant=tenant, role=Membership.Role.OWNER)
        Subscription.objects.create(tenant=tenant, plan=Plan.objects.get(code=Plan.Code.BASIC), status=Subscription.Status.ACTIVE)
        self.client.force_login(owner)
        response = self.client.get(reverse("finance-dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Account.objects.filter(tenant=tenant).count(), len(COA_TEMPLATE))
        self.assertNotContains(response, "Buku besar belum siap")
        opening = self.client.get(reverse("finance-opening"))
        self.assertNotContains(opening, "Buku besar belum siap")
        journal = self.client.get(reverse("finance-journal-create"))
        self.assertNotContains(journal, "Buku besar belum siap")

