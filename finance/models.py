from calendar import monthrange
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class FinanceSetting(models.Model):
    class AccountingBasis(models.TextChoices):
        ACCRUAL = "accrual", "Akrual"

    tenant = models.OneToOneField("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_setting")
    accounting_basis = models.CharField(max_length=12, choices=AccountingBasis.choices, default=AccountingBasis.ACCRUAL)
    fiscal_year_start_month = models.PositiveSmallIntegerField(default=1)
    rounding = models.PositiveIntegerField(default=0, help_text="Pembulatan rupiah; 0 berarti tidak dibulatkan.")
    finance_start_date = models.DateField(null=True, blank=True, help_text="Tanggal cutover/aktivasi finance.")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_settings_updated")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan keuangan"
        verbose_name_plural = "Pengaturan keuangan"

    def __str__(self):
        return f"Keuangan {self.tenant}"

    def clean(self):
        errors = {}
        if self.accounting_basis != self.AccountingBasis.ACCRUAL:
            errors["accounting_basis"] = "Versi ini hanya mendukung basis akrual."
        if self.fiscal_year_start_month != 1:
            errors["fiscal_year_start_month"] = "Versi ini hanya mendukung tahun fiskal Januari–Desember."
        if errors:
            raise ValidationError(errors)


class Account(models.Model):
    class Type(models.TextChoices):
        ASSET = "asset", "Aset"
        LIABILITY = "liability", "Liabilitas"
        EQUITY = "equity", "Ekuitas"
        REVENUE = "revenue", "Pendapatan"
        COGS = "cogs", "Harga Pokok Penjualan"
        EXPENSE = "expense", "Beban"

    class NormalBalance(models.TextChoices):
        DEBIT = "debit", "Debit"
        CREDIT = "credit", "Kredit"

    class ReportGroup(models.TextChoices):
        CURRENT_ASSET = "current_asset", "Aset lancar"
        FIXED_ASSET = "fixed_asset", "Aset tetap"
        OTHER_ASSET = "other_asset", "Aset lain"
        CURRENT_LIABILITY = "current_liability", "Liabilitas jangka pendek"
        LONG_TERM_LIABILITY = "long_term_liability", "Liabilitas jangka panjang"
        EQUITY = "equity", "Ekuitas"
        REVENUE = "revenue", "Pendapatan"
        COGS = "cogs", "Harga pokok penjualan"
        OPERATING_EXPENSE = "operating_expense", "Beban usaha"
        OTHER_INCOME = "other_income", "Pendapatan lain"
        OTHER_EXPENSE = "other_expense", "Beban lain"

    REPORT_GROUPS_BY_TYPE = {
        Type.ASSET: {ReportGroup.CURRENT_ASSET, ReportGroup.FIXED_ASSET, ReportGroup.OTHER_ASSET},
        Type.LIABILITY: {ReportGroup.CURRENT_LIABILITY, ReportGroup.LONG_TERM_LIABILITY},
        Type.EQUITY: {ReportGroup.EQUITY},
        Type.REVENUE: {ReportGroup.REVENUE, ReportGroup.OTHER_INCOME},
        Type.COGS: {ReportGroup.COGS},
        Type.EXPENSE: {ReportGroup.OPERATING_EXPENSE, ReportGroup.OTHER_EXPENSE},
    }
    DEBIT_TYPES = {Type.ASSET, Type.COGS, Type.EXPENSE}

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_accounts")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    account_type = models.CharField(max_length=16, choices=Type.choices)
    normal_balance = models.CharField(max_length=6, choices=NormalBalance.choices)
    report_group = models.CharField(max_length=32, choices=ReportGroup.choices, blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    is_postable = models.BooleanField(default=True)
    is_cash_account = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "code"], name="uniq_finance_account_tenant_code"),
            models.CheckConstraint(condition=models.Q(is_postable=False) | ~models.Q(report_group=""), name="finance_account_postable_has_group"),
        ]
        indexes = [models.Index(fields=["tenant", "is_active"], name="fin_account_tenant_active")]

    def __str__(self):
        return f"{self.code} {self.name}"

    def clean(self):
        errors = {}
        if self.parent_id:
            if self.pk and self.parent_id == self.pk:
                errors["parent"] = "Akun tidak boleh menjadi induk dirinya sendiri."
            elif self.parent.tenant_id != self.tenant_id:
                errors["parent"] = "Akun induk harus berasal dari tenant yang sama."
            elif self.parent.is_postable:
                errors["parent"] = "Akun induk harus berupa header non-posting."
        if self.pk and self.children.exists() and self.is_postable:
            errors["is_postable"] = "Akun yang memiliki anak harus berupa header non-posting."
        if self.is_postable and not self.report_group:
            errors["report_group"] = "Akun posting wajib memiliki grup laporan."
        allowed_groups = self.REPORT_GROUPS_BY_TYPE.get(self.account_type, set())
        if self.report_group and self.report_group not in allowed_groups:
            errors["report_group"] = "Grup laporan tidak cocok dengan tipe akun."
        expected_balance = self.NormalBalance.DEBIT if self.account_type in self.DEBIT_TYPES else self.NormalBalance.CREDIT
        if self.normal_balance != expected_balance:
            errors["normal_balance"] = "Saldo normal harus diturunkan dari tipe akun."
        if self.is_cash_account and self.account_type != self.Type.ASSET:
            errors["is_cash_account"] = "Akun kas/bank harus bertipe aset."
        if self.pk:
            old = Account.objects.filter(pk=self.pk).only("code", "account_type").first()
            if old and (old.code != self.code or old.account_type != self.account_type) and self.journal_lines.exists():
                errors["code"] = "Kode dan tipe akun tidak boleh diubah setelah dipakai jurnal."
        if errors:
            raise ValidationError(errors)


class FiscalYear(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Terbuka"
        CLOSED = "closed", "Ditutup"

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_fiscal_years")
    year = models.PositiveSmallIntegerField()
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_fiscal_years_closed")
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-year"]
        constraints = [models.UniqueConstraint(fields=["tenant", "year"], name="uniq_finance_fiscal_tenant_year")]
        indexes = [models.Index(fields=["tenant", "status"], name="fin_fiscal_tenant_status")]

    def __str__(self):
        return f"{self.year} — {self.tenant}"

    def clean(self):
        errors = {}
        if self.start_date and self.end_date and self.start_date > self.end_date:
            errors["end_date"] = "Tanggal akhir harus setelah tanggal mulai."
        if self.start_date and (self.start_date.month != 1 or self.start_date.day != 1):
            errors["start_date"] = "Tahun fiskal harus mulai 1 Januari."
        if self.end_date and (self.end_date.month != 12 or self.end_date.day != 31):
            errors["end_date"] = "Tahun fiskal harus berakhir 31 Desember."
        if self.start_date and self.year != self.start_date.year:
            errors["year"] = "Tahun harus sama dengan tanggal mulai."
        if self.tenant_id and self.start_date and self.end_date:
            overlap = FiscalYear.objects.filter(
                tenant_id=self.tenant_id,
                start_date__lte=self.end_date,
                end_date__gte=self.start_date,
            ).exclude(pk=self.pk)
            if overlap.exists():
                errors["year"] = "Tahun fiskal tidak boleh tumpang tindih."
        if errors:
            raise ValidationError(errors)


class AccountingPeriod(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Terbuka"
        CLOSED = "closed", "Ditutup"

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_periods")
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="periods")
    period = models.DateField(help_text="Selalu tanggal 1 bulan terkait.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_periods_closed")
    closed_at = models.DateTimeField(null=True, blank=True)
    reconciled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_periods_reconciled")
    reconciled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["period"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "period"], name="uniq_finance_period_tenant_period"),
            models.UniqueConstraint(fields=["tenant", "fiscal_year", "period"], name="uniq_finance_period_tenant_fy_period"),
        ]
        indexes = [models.Index(fields=["tenant", "status"], name="fin_period_tenant_status")]

    def __str__(self):
        return self.period.strftime("%m/%Y")

    def clean(self):
        errors = {}
        if self.period and self.period.day != 1:
            errors["period"] = "Periode harus tanggal 1."
        if self.fiscal_year_id and self.tenant_id and self.fiscal_year.tenant_id != self.tenant_id:
            errors["fiscal_year"] = "Tahun fiskal harus berasal dari tenant yang sama."
        if self.fiscal_year_id and self.period and not (self.fiscal_year.start_date <= self.period <= self.fiscal_year.end_date):
            errors["period"] = "Periode harus berada di dalam tahun fiskal."
        if errors:
            raise ValidationError(errors)


class DocumentSequence(models.Model):
    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_document_sequences")
    doc_type = models.CharField(max_length=30)
    year = models.PositiveSmallIntegerField()
    last_number = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "doc_type", "year"], name="uniq_finance_sequence"),
            models.CheckConstraint(condition=models.Q(last_number__gte=0), name="finance_sequence_nonnegative"),
        ]

    def __str__(self):
        return f"{self.doc_type} {self.year}: {self.last_number}"


class JournalEntry(models.Model):
    class EntryType(models.TextChoices):
        MANUAL = "manual", "Manual"
        OPENING = "opening", "Saldo awal"
        SALES = "sales", "Penjualan"
        PURCHASE = "purchase", "Pembelian"
        PURCHASE_PAYMENT = "purchase_payment", "Pembayaran pembelian"
        MATERIAL_USAGE = "material_usage", "Pemakaian bahan"
        WIP_TRANSFER = "wip_transfer", "Transfer baglog siap jual"
        HARVEST = "harvest", "Panen jamur segar"
        EXPENSE = "expense", "Beban"
        PAYROLL = "payroll", "Upah"
        DEPRECIATION = "depreciation", "Penyusutan"
        ALLOCATION = "allocation", "Alokasi"
        CLOSING = "closing", "Penutup"
        REVERSAL = "reversal", "Pembalik"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Diposting"
        REVERSED = "reversed", "Dibalik"

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_journals")
    number = models.CharField(max_length=32)
    date = models.DateField()
    period = models.ForeignKey(AccountingPeriod, on_delete=models.PROTECT, related_name="journals")
    description = models.CharField(max_length=255)
    entry_type = models.CharField(max_length=20, choices=EntryType.choices, default=EntryType.MANUAL)
    source_module = models.CharField(max_length=40, blank=True)
    source_type = models.CharField(max_length=40, blank=True)
    source_id = models.CharField(max_length=64, blank=True)
    source_key = models.CharField(max_length=120, blank=True)
    source_period = models.ForeignKey(AccountingPeriod, null=True, blank=True, on_delete=models.SET_NULL, related_name="source_journals")
    party_type = models.CharField(max_length=20, blank=True)
    party_id = models.CharField(max_length=64, blank=True)
    party_name = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    reversal_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversals")
    posted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_journals_posted")
    posted_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_journals_created")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-number"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "number"], name="uniq_finance_journal_number"),
            models.UniqueConstraint(fields=["tenant", "source_key"], condition=~models.Q(source_key=""), name="uniq_finance_journal_source"),
            models.CheckConstraint(condition=~models.Q(pk=models.F("reversal_of")), name="finance_journal_reversal_not_self"),
        ]
        indexes = [
            models.Index(fields=["tenant", "date"], name="fin_journal_tenant_date"),
            models.Index(fields=["tenant", "status"], name="fin_journal_tenant_status"),
            models.Index(fields=["tenant", "party_type", "party_id"], name="fin_journal_tenant_party"),
        ]

    def __str__(self):
        return f"{self.number} — {self.description}"

    @property
    def total_debit(self):
        return sum((line.debit for line in self.lines.all()), Decimal("0"))

    @property
    def total_credit(self):
        return sum((line.credit for line in self.lines.all()), Decimal("0"))

    def clean(self):
        errors = {}
        if self.reversal_of_id and self.reversal_of_id == self.pk:
            errors["reversal_of"] = "Jurnal tidak boleh membalik dirinya sendiri."
        if self.period_id and self.tenant_id and self.period.tenant_id != self.tenant_id:
            errors["period"] = "Periode harus berasal dari tenant yang sama."
        if self.period_id and self.date and (self.date.year != self.period.period.year or self.date.month != self.period.period.month):
            errors["date"] = "Tanggal jurnal harus berada di periode yang sama."
        if self.source_period_id and self.tenant_id and self.source_period.tenant_id != self.tenant_id:
            errors["source_period"] = "Periode sumber harus berasal dari tenant yang sama."
        if errors:
            raise ValidationError(errors)

    def delete(self, *args, **kwargs):
        if self.status != self.Status.DRAFT:
            raise ValidationError("Jurnal yang sudah diposting tidak boleh dihapus.")
        return super().delete(*args, **kwargs)


class JournalLine(models.Model):
    class CostCenter(models.TextChoices):
        PRODUCTION = "production", "Produksi"
        FRUITING = "fruiting", "Kumbung"
        ADMIN = "admin", "Administrasi"
        SALES = "sales", "Penjualan"

    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="journal_lines")
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    memo = models.CharField(max_length=255, blank=True)
    cost_center = models.CharField(max_length=20, choices=CostCenter.choices, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(debit__gte=0), name="finance_line_debit_nonnegative"),
            models.CheckConstraint(condition=models.Q(credit__gte=0), name="finance_line_credit_nonnegative"),
            models.CheckConstraint(
                condition=models.Q(debit__gt=0, credit=0) | models.Q(debit=0, credit__gt=0),
                name="finance_line_one_side_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(cost_center="") | models.Q(cost_center__in=["production", "fruiting", "admin", "sales"]),
                name="finance_line_cost_center_valid",
            ),
        ]
        indexes = [models.Index(fields=["account"], name="fin_line_account")]

    def __str__(self):
        return f"{self.account} — {self.debit + self.credit}"

    def clean(self):
        errors = {}
        if self.entry_id and self.account_id and self.entry.tenant_id != self.account.tenant_id:
            errors["account"] = "Akun harus berasal dari tenant yang sama dengan jurnal."
        if self.account_id and not self.account.is_postable:
            errors["account"] = "Akun header tidak boleh diposting."
        if self.account_id and not self.account.is_active:
            errors["account"] = "Akun nonaktif tidak boleh diposting."
        if self.debit is None or self.credit is None:
            errors["debit"] = "Debit dan kredit wajib diisi."
        elif self.debit < 0 or self.credit < 0:
            errors["debit"] = "Debit dan kredit tidak boleh negatif."
        elif (self.debit > 0) == (self.credit > 0):
            errors["debit"] = "Isi tepat satu sisi: debit atau kredit."
        if errors:
            raise ValidationError(errors)

    def delete(self, *args, **kwargs):
        if self.entry_id and self.entry.status != JournalEntry.Status.DRAFT:
            raise ValidationError("Baris jurnal posted tidak boleh dihapus.")
        return super().delete(*args, **kwargs)


MAPPING_RULES = {
    "CASH": ({"asset"}, {"current_asset"}),
    "BANK": ({"asset"}, {"current_asset"}),
    "AR": ({"asset"}, {"current_asset"}),
    "AP": ({"liability"}, {"current_liability"}),
    "RAW_MATERIAL_INVENTORY": ({"asset"}, {"current_asset"}),
    "PRODUCTION_EQUIPMENT": ({"asset"}, {"fixed_asset"}),
    "WIP_BAGLOG": ({"asset"}, {"current_asset"}),
    "FINISHED_BAGLOG": ({"asset"}, {"current_asset"}),
    "WIP_KUMBUNG": ({"asset"}, {"current_asset"}),
    "OVERHEAD_CONTROL": ({"asset"}, {"current_asset"}),
    "MUSHROOM_INVENTORY": ({"asset"}, {"current_asset"}),
    "SALES_REVENUE_BAGLOG": ({"revenue"}, {"revenue"}),
    "COGS_BAGLOG": ({"cogs"}, {"cogs"}),
    "SALES_REVENUE_MUSHROOM": ({"revenue"}, {"revenue"}),
    "COGS_MUSHROOM": ({"cogs"}, {"cogs"}),
    "WRITE_OFF_EXPENSE": ({"expense"}, {"operating_expense"}),
    "PAYROLL_EXPENSE": ({"expense"}, {"operating_expense"}),
    "PAYROLL_PAYABLE": ({"liability"}, {"current_liability"}),
    "DEPRECIATION_EXPENSE": ({"expense"}, {"operating_expense"}),
    "ACCUMULATED_DEPRECIATION": ({"asset"}, {"fixed_asset"}),
    "RETAINED_EARNINGS": ({"equity"}, {"equity"}),
    "CURRENT_YEAR_EARNINGS": ({"equity"}, {"equity"}),
    "OPENING_BALANCE_EQUITY": ({"equity"}, {"equity"}),
}


class AccountMapping(models.Model):
    class Key(models.TextChoices):
        CASH = "CASH", "Kas"
        BANK = "BANK", "Bank"
        AR = "AR", "Piutang usaha"
        AP = "AP", "Utang usaha"
        RAW_MATERIAL_INVENTORY = "RAW_MATERIAL_INVENTORY", "Persediaan bahan baku"
        PRODUCTION_EQUIPMENT = "PRODUCTION_EQUIPMENT", "Mesin dan peralatan produksi"
        WIP_BAGLOG = "WIP_BAGLOG", "WIP baglog"
        FINISHED_BAGLOG = "FINISHED_BAGLOG", "Persediaan baglog siap jual"
        WIP_KUMBUNG = "WIP_KUMBUNG", "WIP kumbung"
        OVERHEAD_CONTROL = "OVERHEAD_CONTROL", "Kendali overhead produksi"
        MUSHROOM_INVENTORY = "MUSHROOM_INVENTORY", "Persediaan jamur segar"
        SALES_REVENUE_BAGLOG = "SALES_REVENUE_BAGLOG", "Penjualan baglog"
        COGS_BAGLOG = "COGS_BAGLOG", "HPP baglog"
        SALES_REVENUE_MUSHROOM = "SALES_REVENUE_MUSHROOM", "Penjualan jamur segar"
        COGS_MUSHROOM = "COGS_MUSHROOM", "HPP jamur segar"
        WRITE_OFF_EXPENSE = "WRITE_OFF_EXPENSE", "Beban write-off"
        PAYROLL_EXPENSE = "PAYROLL_EXPENSE", "Beban tenaga kerja produksi"
        PAYROLL_PAYABLE = "PAYROLL_PAYABLE", "Utang upah"
        DEPRECIATION_EXPENSE = "DEPRECIATION_EXPENSE", "Beban penyusutan"
        ACCUMULATED_DEPRECIATION = "ACCUMULATED_DEPRECIATION", "Akumulasi penyusutan"
        RETAINED_EARNINGS = "RETAINED_EARNINGS", "Laba ditahan"
        CURRENT_YEAR_EARNINGS = "CURRENT_YEAR_EARNINGS", "Laba tahun berjalan"
        OPENING_BALANCE_EQUITY = "OPENING_BALANCE_EQUITY", "Selisih saldo awal"

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_account_mappings")
    key = models.CharField(max_length=40, choices=Key.choices)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="mappings")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_mappings_created")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["key", "-effective_from"]
        constraints = [models.UniqueConstraint(fields=["tenant", "key", "effective_from"], name="uniq_finance_mapping_date")]
        indexes = [models.Index(fields=["tenant", "key", "effective_from"], name="fin_mapping_lookup")]

    def __str__(self):
        return f"{self.key} → {self.account}"

    def clean(self):
        errors = {}
        if self.account_id and self.tenant_id and self.account.tenant_id != self.tenant_id:
            errors["account"] = "Akun mapping harus berasal dari tenant yang sama."
        if self.account_id and not self.account.is_postable:
            errors["account"] = "Mapping tidak boleh menunjuk akun header."
        if self.account_id and not self.account.is_active:
            errors["account"] = "Mapping tidak boleh menunjuk akun nonaktif."
        if self.effective_to and self.effective_from and self.effective_to < self.effective_from:
            errors["effective_to"] = "Tanggal berakhir tidak boleh sebelum tanggal mulai."
        if self.key and self.key not in MAPPING_RULES:
            errors["key"] = "Jenis mapping tidak dikenal."
        elif self.key and self.account_id:
            allowed_types, allowed_groups = MAPPING_RULES[self.key]
            if self.account.account_type not in allowed_types:
                errors["account"] = "Tipe akun tidak cocok untuk mapping ini."
            if self.account.report_group not in allowed_groups:
                errors["account"] = "Grup laporan akun tidak cocok untuk mapping ini."
            if self.key in {self.Key.CASH, self.Key.BANK} and not self.account.is_cash_account:
                errors["account"] = "Akun kas/bank harus ditandai sebagai akun kas."
        if self.tenant_id and self.key and self.effective_from:
            end = self.effective_to or date.max
            for other in AccountMapping.objects.filter(tenant_id=self.tenant_id, key=self.key).exclude(pk=self.pk):
                other_end = other.effective_to or date.max
                if other.effective_from <= end and self.effective_from <= other_end:
                    errors["effective_from"] = "Rentang mapping tumpang tindih dengan mapping lain."
                    break
        if errors:
            raise ValidationError(errors)


class OpeningBalanceBatch(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Disetujui"
        POSTED = "posted", "Terposting"
        LOCKED = "locked", "Terkunci"

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_opening_batches")
    cutover_date = models.DateField(help_text="Tanggal akhir bulan cutover.")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    notes = models.TextField(blank=True)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_openings_prepared")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_openings_approved")
    approved_at = models.DateTimeField(null=True, blank=True)
    locked_at = models.DateTimeField(null=True, blank=True)
    journal = models.OneToOneField("JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="opening_batch")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-cutover_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="uniq_finance_opening_tenant"),
        ]

    def __str__(self):
        return f"Saldo awal {self.tenant} per {self.cutover_date:%d/%m/%Y}"

    @property
    def total_debit(self):
        return sum((line.debit for line in self.lines.all()), Decimal("0"))

    @property
    def total_credit(self):
        return sum((line.credit for line in self.lines.all()), Decimal("0"))

    @property
    def is_balanced(self):
        return self.total_debit == self.total_credit and self.total_debit > 0

    def clean(self):
        errors = {}
        if self.cutover_date:
            last_day = monthrange(self.cutover_date.year, self.cutover_date.month)[1]
            if self.cutover_date.day != last_day:
                errors["cutover_date"] = "Tanggal cutover harus akhir bulan."
        if self.journal_id and self.journal.tenant_id != self.tenant_id:
            errors["journal"] = "Jurnal harus berasal dari tenant yang sama."
        if errors:
            raise ValidationError(errors)

    def delete(self, *args, **kwargs):
        if self.status != self.Status.DRAFT:
            raise ValidationError("Saldo awal yang sudah disetujui tidak boleh dihapus.")
        return super().delete(*args, **kwargs)


class OpeningBalanceLine(models.Model):
    batch = models.ForeignKey(OpeningBalanceBatch, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="opening_lines")
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    memo = models.CharField(max_length=200, blank=True)
    support_reference = models.CharField(max_length=120, help_text="Nomor daftar pendukung, misalnya berita acara cutover.")
    party_type = models.CharField(max_length=20, blank=True)
    party_id = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["batch", "pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(debit__gte=0), name="finance_opening_debit_nonnegative"),
            models.CheckConstraint(condition=models.Q(credit__gte=0), name="finance_opening_credit_nonnegative"),
            models.CheckConstraint(condition=(models.Q(debit__gt=0) & models.Q(credit=0)) | (models.Q(credit__gt=0) & models.Q(debit=0)), name="finance_opening_one_side_positive"),
        ]
        indexes = [models.Index(fields=["account"], name="fin_opening_line_account")]

    def __str__(self):
        return f"{self.account.code} — {self.debit or self.credit}"

    def clean(self):
        errors = {}
        if self.account_id and self.batch_id and self.account.tenant_id != self.batch.tenant_id:
            errors["account"] = "Akun harus berasal dari tenant yang sama."
        if self.account_id:
            if not self.account.is_postable:
                errors["account"] = "Saldo awal tidak boleh memakai akun header."
            elif self.account.account_type not in {Account.Type.ASSET, Account.Type.LIABILITY, Account.Type.EQUITY}:
                errors["account"] = "Saldo awal hanya boleh memakai akun neraca."
        if self.debit < 0 or self.credit < 0:
            errors["debit"] = "Debit dan kredit tidak boleh negatif."
        if (self.debit > 0) == (self.credit > 0):
            errors["debit"] = "Setiap baris harus memiliki tepat satu sisi debit atau kredit."
        if not (self.support_reference or "").strip():
            errors["support_reference"] = "Referensi daftar pendukung wajib diisi."
        if self.batch_id and self.batch.status in {
            OpeningBalanceBatch.Status.APPROVED,
            OpeningBalanceBatch.Status.POSTED,
            OpeningBalanceBatch.Status.LOCKED,
        }:
            errors["batch"] = "Baris saldo awal yang sudah terposting tidak boleh diubah."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class FinanceAuditLog(models.Model):
    class Action(models.TextChoices):
        CREATE = "create", "Buat"
        UPDATE = "update", "Ubah"
        POST = "post", "Posting"
        APPROVE = "approve", "Setujui"
        REVERSE = "reverse", "Pembalik"
        CLOSE = "close", "Tutup"
        LOCK = "lock", "Kunci"
        VOID = "void", "Batalkan"

    tenant = models.ForeignKey("tenancy.Tenant", on_delete=models.CASCADE, related_name="finance_audit_logs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="finance_audit_logs")
    action = models.CharField(max_length=12, choices=Action.choices)
    object_type = models.CharField(max_length=60)
    object_id = models.CharField(max_length=64)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["tenant", "created_at"], name="fin_audit_tenant_time")]

    def __str__(self):
        return f"{self.action} {self.object_type}#{self.object_id}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Audit log bersifat append-only dan tidak boleh diubah.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit log tidak boleh dihapus.")
