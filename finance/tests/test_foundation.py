from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from finance.models import (
    Account,
    AccountingPeriod,
    AccountMapping,
    DocumentSequence,
    FinanceAuditLog,
    FinanceSetting,
    FiscalYear,
    JournalEntry,
    JournalLine,
)
from finance.services import (
    COA_TEMPLATE,
    MAPPING_TEMPLATE,
    close_period,
    create_journal,
    ensure_ledger,
    get_open_period,
    initialize_tenant,
    ledger_setup_status,
    mapping_account,
    next_document_number,
    post_journal,
    reverse_journal,
    set_mapping,
)
from tenancy.models import Membership, Plan, Subscription, Tenant
from tenancy.services import feature_enabled


class FinanceFoundationTestCase(TestCase):
    def setUp(self):
        call_command("seed_catalog", verbosity=0)
        self.User = get_user_model()
        self.owner = self.User.objects.create_user("owner", password="SecurePass123!")
        self.admin = self.User.objects.create_user("admin", password="SecurePass123!")
        self.other_owner = self.User.objects.create_user("other-owner", password="SecurePass123!")
        self.tenant = Tenant.objects.create(name="Kebun Satu", slug="kebun-satu", status=Tenant.Status.ACTIVE)
        self.other_tenant = Tenant.objects.create(name="Kebun Dua", slug="kebun-dua", status=Tenant.Status.ACTIVE)
        Membership.objects.create(user=self.owner, tenant=self.tenant, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.admin, tenant=self.tenant, role=Membership.Role.ADMIN)
        Membership.objects.create(user=self.other_owner, tenant=self.other_tenant, role=Membership.Role.OWNER)
        basic = Plan.objects.get(code=Plan.Code.BASIC)
        Subscription.objects.create(tenant=self.tenant, plan=basic, status=Subscription.Status.ACTIVE)
        Subscription.objects.create(tenant=self.other_tenant, plan=basic, status=Subscription.Status.ACTIVE)
        initialize_tenant(self.tenant, user=self.owner, year=2026)
        self.cash = Account.objects.get(tenant=self.tenant, code="1100")
        self.bank = Account.objects.get(tenant=self.tenant, code="1110")
        self.equity = Account.objects.get(tenant=self.tenant, code="3100")
        self.revenue = Account.objects.get(tenant=self.tenant, code="4100")
        self.period = get_open_period(self.tenant, date(2026, 1, 1))

    def _journal(self, *, amount="1000", date_value=date(2026, 1, 15), source_key="", user=None):
        return create_journal(
            tenant=self.tenant,
            date_value=date_value,
            description="Setoran modal",
            lines=[
                {"account": self.cash, "debit": Decimal(amount), "memo": "Kas"},
                {"account": self.equity, "credit": Decimal(amount), "memo": "Modal"},
            ],
            source_key=source_key,
            user=user or self.owner,
        )


class FinanceSeedTests(FinanceFoundationTestCase):
    def test_ledger_setup_status_checks_complete_setup(self):
        self.assertEqual(ledger_setup_status(self.tenant, on_date=date(2026, 3, 15)), {"ready": True, "missing": []})

        AccountMapping.objects.filter(tenant=self.tenant, key="RAW_MATERIAL_INVENTORY").delete()
        status = ledger_setup_status(self.tenant, on_date=date(2026, 3, 15))
        self.assertFalse(status["ready"])
        self.assertTrue(any("Mapping akun" in item for item in status["missing"]))

        AccountingPeriod.objects.filter(tenant=self.tenant, period=date(2026, 3, 1)).delete()
        status = ledger_setup_status(self.tenant, on_date=date(2026, 3, 15))
        self.assertFalse(status["ready"])
        self.assertTrue(any("12 periode" in item for item in status["missing"]))

    def _uninitialized_tenant(self, *, with_subscription=True):
        tenant = Tenant.objects.create(name="Kebun Auto", slug="kebun-auto", status=Tenant.Status.ACTIVE)
        Membership.objects.create(user=self.owner, tenant=tenant, role=Membership.Role.OWNER)
        if with_subscription:
            basic = Plan.objects.get(code=Plan.Code.BASIC)
            Subscription.objects.create(tenant=tenant, plan=basic, status=Subscription.Status.ACTIVE)
        return tenant

    def test_ensure_ledger_is_noop_when_finance_feature_disabled(self):
        tenant = self._uninitialized_tenant(with_subscription=False)

        status = ensure_ledger(tenant, user=self.owner)

        self.assertFalse(status["ready"])
        self.assertFalse(FinanceSetting.objects.filter(tenant=tenant).exists())
        self.assertEqual(Account.objects.filter(tenant=tenant).count(), 0)

    def test_ensure_ledger_seeds_once_even_when_triggered_by_admin(self):
        tenant = self._uninitialized_tenant()

        status = ensure_ledger(tenant, user=self.admin)

        self.assertTrue(status["ready"])
        self.assertEqual(Account.objects.filter(tenant=tenant).count(), len(COA_TEMPLATE))
        self.assertTrue(FinanceAuditLog.objects.filter(
            tenant=tenant, action=FinanceAuditLog.Action.CREATE,
            object_type="FinanceSetting", after__auto=True,
        ).exists())
        # Panggilan kedua idempoten: tidak ada akun ganda.
        ensure_ledger(tenant, user=self.owner)
        self.assertEqual(Account.objects.filter(tenant=tenant).count(), len(COA_TEMPLATE))

    def test_ensure_ledger_raises_when_coa_cannot_be_auto_repaired(self):
        tenant = self._uninitialized_tenant()
        ensure_ledger(tenant, user=self.owner)
        Account.objects.filter(tenant=tenant, code="1300").update(is_active=False)

        with self.assertRaisesMessage(ValueError, "Buku besar belum siap"):
            ensure_ledger(tenant, user=self.owner)

    def test_seed_is_idempotent_and_creates_coa_mapping_and_periods(self):
        self.assertEqual(Account.objects.filter(tenant=self.tenant).count(), len(COA_TEMPLATE))
        self.assertEqual(AccountMapping.objects.filter(tenant=self.tenant).count(), len(MAPPING_TEMPLATE))
        self.assertEqual(AccountingPeriod.objects.filter(tenant=self.tenant).count(), 12)
        self.assertEqual(FiscalYear.objects.filter(tenant=self.tenant).count(), 1)
        self.assertTrue(Account.objects.get(tenant=self.tenant, code="1340").is_postable)
        self.assertEqual(Account.objects.get(tenant=self.tenant, code="1340").parent.code, "1000")
        self.assertEqual(mapping_account(self.tenant, "CASH", date(2026, 1, 1)), self.cash)
        self.assertEqual(mapping_account(self.tenant, "OVERHEAD_CONTROL", date(2026, 1, 1)).code, "1340")
        initialize_tenant(self.tenant, user=self.owner, year=2026)
        self.assertEqual(Account.objects.filter(tenant=self.tenant).count(), len(COA_TEMPLATE))
        self.assertEqual(AccountingPeriod.objects.filter(tenant=self.tenant).count(), 12)

    def test_finance_feature_is_available_on_basic_plan(self):
        self.assertTrue(feature_enabled(self.tenant, "finance"))
        self.assertTrue(feature_enabled(self.other_tenant, "finance"))

    def test_setting_rejects_non_january_fiscal_year(self):
        setting = FinanceSetting.objects.get(tenant=self.tenant)
        setting.fiscal_year_start_month = 2
        with self.assertRaises(ValidationError):
            setting.full_clean()

    def test_fiscal_year_overlap_is_rejected(self):
        fiscal = FiscalYear(
            tenant=self.tenant,
            year=2027,
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
        )
        with self.assertRaises(ValidationError):
            fiscal.full_clean()


class FinancePostingTests(FinanceFoundationTestCase):
    def test_post_balanced_journal_creates_number_lines_and_audit(self):
        entry = create_journal(
            tenant=self.tenant,
            date_value=date(2026, 1, 15),
            description="Setoran modal",
            lines=[
                {"account": self.cash, "debit": Decimal("1000")},
                {"account": self.equity, "credit": Decimal("1000")},
            ],
            user=self.owner,
            status=JournalEntry.Status.POSTED,
        )
        self.assertEqual(entry.number, "JU-2026-000001")
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.lines.count(), 2)
        self.assertTrue(FinanceAuditLog.objects.filter(tenant=self.tenant, action=FinanceAuditLog.Action.POST).exists())
        self.assertEqual(entry.total_debit, Decimal("1000.00"))
        self.assertEqual(entry.total_credit, Decimal("1000.00"))

    def test_superuser_without_membership_can_post(self):
        from finance.api import _is_owner

        superuser = get_user_model().objects.create_superuser(
            "platform-posting", "platform-posting@example.test", "SecurePass123!",
        )
        self.assertTrue(_is_owner(self.tenant, superuser))
        self.assertFalse(_is_owner(self.tenant, self.admin))
        entry = self._journal(user=self.admin)
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)
        post_journal(entry, user=superuser)
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.posted_by, superuser)

    def test_unbalanced_journal_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_journal(
                tenant=self.tenant,
                date_value=date(2026, 1, 15),
                description="Tidak seimbang",
                lines=[
                    {"account": self.cash, "debit": Decimal("1000")},
                    {"account": self.equity, "credit": Decimal("900")},
                ],
                user=self.owner,
            )

    def test_line_with_debit_and_credit_is_rejected(self):
        with self.assertRaises(ValidationError):
            create_journal(
                tenant=self.tenant,
                date_value=date(2026, 1, 15),
                description="Dua sisi",
                lines=[
                    {"account": self.cash, "debit": Decimal("1000"), "credit": Decimal("1000")},
                    {"account": self.equity, "credit": Decimal("1000")},
                ],
                user=self.owner,
            )

    def test_header_inactive_and_other_tenant_accounts_are_rejected(self):
        header = Account.objects.get(tenant=self.tenant, code="1000")
        with self.assertRaises(ValidationError):
            create_journal(
                tenant=self.tenant,
                date_value=date(2026, 1, 15),
                description="Header",
                lines=[
                    {"account": header, "debit": Decimal("1000")},
                    {"account": self.equity, "credit": Decimal("1000")},
                ],
                user=self.owner,
            )
        initialize_tenant(self.other_tenant, user=self.other_owner, year=2026)
        other_cash = Account.objects.get(tenant=self.other_tenant, code="1100")
        with self.assertRaises(ValidationError):
            create_journal(
                tenant=self.tenant,
                date_value=date(2026, 1, 15),
                description="Tenant lain",
                lines=[
                    {"account": other_cash, "debit": Decimal("1000")},
                    {"account": self.equity, "credit": Decimal("1000")},
                ],
                user=self.owner,
            )

    def test_closed_period_rejects_new_journal(self):
        close_period(self.period, user=self.owner)
        with self.assertRaises(ValidationError):
            self._journal()

    def test_source_key_is_idempotent_and_rejects_different_payload(self):
        first = self._journal(source_key="sales.invoice:1")
        again = self._journal(source_key="sales.invoice:1")
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(JournalEntry.objects.filter(tenant=self.tenant, source_key="sales.invoice:1").count(), 1)
        with self.assertRaises(ValidationError):
            self._journal(amount="2000", source_key="sales.invoice:1")

    def test_reversal_zeroes_original_and_is_idempotent(self):
        entry = self._journal()
        post_journal(entry, user=self.owner)
        reversal = reverse_journal(entry, user=self.owner, reason="Salah input", date_value=date(2026, 2, 1))
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.REVERSED)
        self.assertEqual(reversal.entry_type, JournalEntry.EntryType.REVERSAL)
        self.assertEqual(reversal.reversal_of, entry)
        self.assertEqual(reversal.lines.get(account=self.cash).credit, Decimal("1000.00"))
        self.assertEqual(reversal.lines.get(account=self.equity).debit, Decimal("1000.00"))
        again = reverse_journal(entry, user=self.owner, reason="Salah input", date_value=date(2026, 2, 1))
        self.assertEqual(again.pk, reversal.pk)
        self.assertEqual(JournalEntry.objects.filter(tenant=self.tenant, reversal_of=entry).count(), 1)

    def test_only_owner_can_post_and_close(self):
        entry = self._journal(user=self.admin)
        with self.assertRaises(PermissionError):
            post_journal(entry, user=self.admin)
        post_journal(entry, user=self.owner)
        with self.assertRaises(PermissionError):
            close_period(self.period, user=self.admin)

    def test_sequence_is_incremental_and_unique(self):
        first = next_document_number(self.tenant, "journal", 2026)
        second = next_document_number(self.tenant, "journal", 2026)
        self.assertEqual(first, "JU-2026-000001")
        self.assertEqual(second, "JU-2026-000002")
        self.assertEqual(DocumentSequence.objects.get(tenant=self.tenant, doc_type="journal", year=2026).last_number, 2)

    def test_mapping_change_closes_previous_range(self):
        old = AccountMapping.objects.get(tenant=self.tenant, key="CASH", effective_to__isnull=True)
        new = set_mapping(self.tenant, "CASH", self.cash, effective_from=date(2026, 7, 1), user=self.owner)
        old.refresh_from_db()
        self.assertEqual(old.effective_to, date(2026, 6, 30))
        self.assertEqual(mapping_account(self.tenant, "CASH", date(2026, 7, 1)), new.account)

    def test_mapping_overlap_and_account_type_are_rejected(self):
        with self.assertRaises(ValidationError):
            AccountMapping(
                tenant=self.tenant,
                key="CASH",
                account=self.cash,
                effective_from=date(2026, 1, 1),
            ).full_clean()
        with self.assertRaises(ValidationError):
            AccountMapping(
                tenant=self.tenant,
                key="CASH",
                account=self.revenue,
                effective_from=date(2026, 8, 1),
            ).full_clean()


class FinanceConstraintTests(FinanceFoundationTestCase):
    def test_duplicate_account_code_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Account.objects.create(
                    tenant=self.tenant,
                    code="1100",
                    name="Kas duplikat",
                    account_type=Account.Type.ASSET,
                    normal_balance=Account.NormalBalance.DEBIT,
                    report_group=Account.ReportGroup.CURRENT_ASSET,
                )

    def test_line_with_two_sides_is_rejected_by_database(self):
        entry = self._journal()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                JournalLine.objects.create(entry=entry, account=self.cash, debit=Decimal("10"), credit=Decimal("10"))

    def test_duplicate_source_key_is_rejected_by_database(self):
        entry = self._journal(source_key="sales.invoice:9")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                JournalEntry.objects.create(
                    tenant=self.tenant,
                    number="JU-2026-999999",
                    date=date(2026, 1, 16),
                    period=self.period,
                    description="Duplikat",
                    source_key="sales.invoice:9",
                )

    def test_audit_log_is_append_only(self):
        log = FinanceAuditLog.objects.create(
            tenant=self.tenant,
            user=self.owner,
            action=FinanceAuditLog.Action.CREATE,
            object_type="Account",
            object_id="1100",
        )
        log.reason = "ubah"
        with self.assertRaises(ValidationError):
            log.save()
        with self.assertRaises(ValidationError):
            log.delete()

