from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    Account,
    AccountingPeriod,
    AccountMapping,
    MAPPING_RULES,
    DocumentSequence,
    FinanceAuditLog,
    FinanceSetting,
    FiscalYear,
    JournalEntry,
    JournalLine,
    OpeningBalanceBatch,
    OpeningBalanceLine,
)


COA_TEMPLATE = [
    {"code": "1000", "name": "Aset", "type": "asset", "parent": None, "postable": False, "group": "", "cash": False},
    {"code": "1100", "name": "Kas", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": True},
    {"code": "1110", "name": "Bank", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": True},
    {"code": "1200", "name": "Piutang Usaha", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1300", "name": "Persediaan Bahan Baku", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1310", "name": "WIP Baglog", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1320", "name": "Persediaan Baglog Siap Jual", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1330", "name": "Persediaan Jamur Segar", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1340", "name": "Kendali Overhead Produksi", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1400", "name": "Beban Dibayar Dimuka", "type": "asset", "parent": "1000", "postable": True, "group": "current_asset", "cash": False},
    {"code": "1500", "name": "Aset Tetap", "type": "asset", "parent": "1000", "postable": True, "group": "fixed_asset", "cash": False},
    {"code": "1510", "name": "Akumulasi Penyusutan", "type": "asset", "parent": "1000", "postable": True, "group": "fixed_asset", "cash": False},
    {"code": "2000", "name": "Liabilitas", "type": "liability", "parent": None, "postable": False, "group": "", "cash": False},
    {"code": "2100", "name": "Utang Usaha", "type": "liability", "parent": "2000", "postable": True, "group": "current_liability", "cash": False},
    {"code": "2110", "name": "Beban Masih Harus Dibayar", "type": "liability", "parent": "2000", "postable": True, "group": "current_liability", "cash": False},
    {"code": "2120", "name": "Utang Upah", "type": "liability", "parent": "2000", "postable": True, "group": "current_liability", "cash": False},
    {"code": "2130", "name": "Utang Pajak", "type": "liability", "parent": "2000", "postable": True, "group": "current_liability", "cash": False},
    {"code": "3000", "name": "Ekuitas", "type": "equity", "parent": None, "postable": False, "group": "", "cash": False},
    {"code": "3100", "name": "Modal Pemilik", "type": "equity", "parent": "3000", "postable": True, "group": "equity", "cash": False},
    {"code": "3200", "name": "Laba Ditahan", "type": "equity", "parent": "3000", "postable": True, "group": "equity", "cash": False},
    {"code": "3290", "name": "Selisih Saldo Awal", "type": "equity", "parent": "3000", "postable": True, "group": "equity", "cash": False},
    {"code": "3300", "name": "Laba Tahun Berjalan", "type": "equity", "parent": "3000", "postable": True, "group": "equity", "cash": False},
    {"code": "4000", "name": "Pendapatan", "type": "revenue", "parent": None, "postable": False, "group": "", "cash": False},
    {"code": "4100", "name": "Penjualan Baglog", "type": "revenue", "parent": "4000", "postable": True, "group": "revenue", "cash": False},
    {"code": "4200", "name": "Penjualan Jamur Segar", "type": "revenue", "parent": "4000", "postable": True, "group": "revenue", "cash": False},
    {"code": "5000", "name": "Harga Pokok Penjualan", "type": "cogs", "parent": None, "postable": False, "group": "", "cash": False},
    {"code": "5100", "name": "HPP Baglog", "type": "cogs", "parent": "5000", "postable": True, "group": "cogs", "cash": False},
    {"code": "5200", "name": "HPP Jamur Segar", "type": "cogs", "parent": "5000", "postable": True, "group": "cogs", "cash": False},
    {"code": "6000", "name": "Beban Usaha", "type": "expense", "parent": None, "postable": False, "group": "", "cash": False},
    {"code": "6100", "name": "Sewa", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6110", "name": "Listrik", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6120", "name": "Air", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6130", "name": "Internet", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6140", "name": "Tenaga Kerja Produksi", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6150", "name": "Gaji Administrasi", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6160", "name": "Penyusutan", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6170", "name": "Perlengkapan", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
    {"code": "6180", "name": "Beban Lain-lain", "type": "expense", "parent": "6000", "postable": True, "group": "operating_expense", "cash": False},
]

MAPPING_TEMPLATE = {
    "CASH": "1100",
    "BANK": "1110",
    "AR": "1200",
    "AP": "2100",
    "RAW_MATERIAL_INVENTORY": "1300",
    "PRODUCTION_EQUIPMENT": "1500",
    "WIP_BAGLOG": "1310",
    "FINISHED_BAGLOG": "1320",
    "WIP_KUMBUNG": "1330",
    "OVERHEAD_CONTROL": "1340",
    "MUSHROOM_INVENTORY": "1330",
    "SALES_REVENUE_BAGLOG": "4100",
    "COGS_BAGLOG": "5100",
    "SALES_REVENUE_MUSHROOM": "4200",
    "COGS_MUSHROOM": "5200",
    "WRITE_OFF_EXPENSE": "6180",
    "PAYROLL_EXPENSE": "6140",
    "PAYROLL_PAYABLE": "2120",
    "DEPRECIATION_EXPENSE": "6160",
    "ACCUMULATED_DEPRECIATION": "1510",
    "RETAINED_EARNINGS": "3200",
    "OPENING_BALANCE_EQUITY": "3290",
    "CURRENT_YEAR_EARNINGS": "3300",
}

DOC_PREFIX = {
    "journal": "JU",
    "bill": "BIL",
    "payment": "PAY",
    "transfer": "TRF",
    "opening": "OB",
    "asset": "AST",
    "depreciation": "DEP",
}


def require_owner(tenant, user):
    """Aksi finance yang sensitif hanya untuk owner tenant.

    Superuser platform ikut diterima agar konsisten dengan ``views._is_owner``
    dan ``api._is_owner`` yang sudah memperlakukan superuser sebagai owner.
    """
    if user is None:
        return
    if getattr(user, "is_superuser", False):
        return
    from tenancy.models import Membership

    if not Membership.objects.filter(tenant=tenant, user=user, role=Membership.Role.OWNER, is_active=True).exists():
        raise PermissionError("Hanya owner yang boleh melakukan aksi keuangan ini.")


def get_setting(tenant):
    return FinanceSetting.objects.filter(tenant=tenant).first()


def ensure_fiscal_year(tenant, year, *, user=None):
    start = date(year, 1, 1)
    end = date(year, 12, 31)
    fiscal_year = FiscalYear.objects.filter(tenant=tenant, year=year).first()
    if fiscal_year is None:
        fiscal_year = FiscalYear(tenant=tenant, year=year, start_date=start, end_date=end)
        fiscal_year.full_clean()
        fiscal_year.save()
    for month in range(1, 13):
        period_date = date(year, month, 1)
        if not AccountingPeriod.objects.filter(tenant=tenant, period=period_date).exists():
            period = AccountingPeriod(tenant=tenant, fiscal_year=fiscal_year, period=period_date)
            period.full_clean()
            period.save()
    return fiscal_year


@transaction.atomic
def initialize_tenant(tenant, *, user=None, year=None, start_date=None, system=False):
    """Seed COA, mapping, dan 12 periode untuk satu tenant. Idempoten.

    ``system=True`` menandakan inisialisasi struktural otomatis (bukan aksi
    owner); pengguna pemicu tetap dicatat pada ``updated_by``/``created_by``
    dan audit log.
    """
    if not system:
        require_owner(tenant, user)
    start_date = start_date or timezone.localdate()
    year = year or start_date.year
    setting, created = FinanceSetting.objects.get_or_create(
        tenant=tenant,
        defaults={"finance_start_date": start_date, "updated_by": user},
    )
    if created:
        setting.full_clean()
        setting.save()
    elif setting.finance_start_date is None:
        setting.finance_start_date = start_date
        setting.updated_by = user or setting.updated_by
        setting.full_clean()
        setting.save()
    accounts = {}
    for row in COA_TEMPLATE:
        existing = Account.objects.filter(tenant=tenant, code=row["code"]).first()
        if existing is not None:
            accounts[row["code"]] = existing
            continue
        account = Account(
            tenant=tenant,
            code=row["code"],
            name=row["name"],
            account_type=row["type"],
            normal_balance=Account.NormalBalance.DEBIT if row["type"] in Account.DEBIT_TYPES else Account.NormalBalance.CREDIT,
            report_group=row["group"],
            parent=accounts.get(row["parent"]),
            is_postable=row["postable"],
            is_cash_account=row["cash"],
        )
        account.full_clean()
        account.save()
        accounts[row["code"]] = account
    effective_from = date(year, 1, 1)
    for key, code in MAPPING_TEMPLATE.items():
        if AccountMapping.objects.filter(tenant=tenant, key=key, effective_from=effective_from).exists():
            continue
        mapping = AccountMapping(
            tenant=tenant,
            key=key,
            account=accounts[code],
            effective_from=effective_from,
            created_by=user,
        )
        mapping.full_clean()
        mapping.save()
    ensure_fiscal_year(tenant, year, user=user)
    return setting


def ensure_ledger(tenant, *, user=None):
    """Siapkan buku besar otomatis saat pertama kali fitur finance dipakai.

    Idempoten dan murah bila ledger sudah siap. Hanya menambahkan komponen
    template yang hilang; akun yang sudah ada tidak ditimpa sehingga
    kustomisasi owner tetap dihormati. Bila setelah disiapkan ledger tetap
    tidak siap (mis. akun template diubah atau dinonaktifkan owner),
    ``ValueError`` berisi komponen yang kurang dilempar ke pemanggil agar
    alur tulis gagal dengan pesan yang jelas, bukan jurnal hilang diam-diam.
    """
    from tenancy.services import feature_enabled

    if not feature_enabled(tenant, "finance"):
        return ledger_setup_status(tenant)
    status = ledger_setup_status(tenant)
    if status["ready"]:
        return status
    seeded = True
    try:
        setting = initialize_tenant(tenant, user=user, system=True)
    except IntegrityError:
        # Request lain sedang/ baru selesai menyiapkan ledger yang sama.
        seeded = False
        setting = get_setting(tenant)
    if seeded and setting is not None:
        _log(
            tenant, user, FinanceAuditLog.Action.CREATE, setting,
            after={"auto": True, "missing_before": status["missing"]},
            reason="Buku besar disiapkan otomatis saat fitur keuangan pertama kali dipakai.",
        )
    status = ledger_setup_status(tenant)
    if not status["ready"]:
        raise ValueError("Buku besar belum siap: " + "; ".join(status["missing"]))
    return status


@transaction.atomic
def next_document_number(tenant, doc_type, year=None):
    year = year or timezone.localdate().year
    sequence, _ = DocumentSequence.objects.select_for_update(of=("self",)).get_or_create(
        tenant=tenant,
        doc_type=doc_type,
        year=year,
        defaults={"last_number": 0},
    )
    sequence.last_number += 1
    sequence.save(update_fields=["last_number", "updated_at"])
    prefix = DOC_PREFIX.get(doc_type, doc_type.upper()[:3])
    return f"{prefix}-{year}-{sequence.last_number:06d}"


def get_open_period(tenant, on_date, *, lock=False):
    period_date = date(on_date.year, on_date.month, 1)
    queryset = AccountingPeriod.objects.select_related("fiscal_year").filter(tenant=tenant, period=period_date)
    if lock:
        queryset = queryset.select_for_update(of=("self",))
    period = queryset.first()
    if period is None:
        raise ValidationError(f"Periode {period_date:%m/%Y} belum dibuat.")
    if period.status != AccountingPeriod.Status.OPEN:
        raise ValidationError(f"Periode {period_date:%m/%Y} sudah ditutup.")
    if period.fiscal_year.status != FiscalYear.Status.OPEN:
        raise ValidationError(f"Tahun fiskal {period.fiscal_year.year} sudah ditutup.")
    return period


def mapping_account(tenant, key, on_date):
    mapping = AccountMapping.objects.filter(
        tenant=tenant,
        key=key,
        effective_from__lte=on_date,
    ).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=on_date),
    ).order_by("-effective_from").select_related("account").first()
    if mapping is None:
        raise ValidationError(f"Mapping akun {key} belum tersedia untuk tanggal {on_date}.")
    return mapping.account


def ledger_setup_status(tenant, *, on_date=None):
    """Periksa komponen dasar buku besar yang diperlukan jurnal operasional."""
    on_date = on_date or timezone.localdate()
    missing = []
    setting = FinanceSetting.objects.filter(tenant=tenant).first()
    if setting is None:
        missing.append("Pengaturan keuangan belum dibuat")
    elif (
        setting.accounting_basis != FinanceSetting.AccountingBasis.ACCRUAL
        or setting.fiscal_year_start_month != 1
        or setting.finance_start_date is None
    ):
        missing.append("Pengaturan keuangan belum valid")

    accounts = {
        account.code: account
        for account in Account.objects.filter(tenant=tenant).select_related("parent")
    }
    invalid_accounts = []
    for row in COA_TEMPLATE:
        account = accounts.get(row["code"])
        expected_parent = accounts.get(row["parent"]) if row["parent"] else None
        expected_balance = (
            Account.NormalBalance.DEBIT
            if row["type"] in Account.DEBIT_TYPES
            else Account.NormalBalance.CREDIT
        )
        if (
            account is None or account.is_postable != row["postable"]
            or account.account_type != row["type"]
            or account.report_group != row["group"]
            or account.is_cash_account != row["cash"]
            or account.normal_balance != expected_balance
            or account.parent_id != getattr(expected_parent, "pk", None)
            or not account.is_active
        ):
            invalid_accounts.append(row["code"])
    if invalid_accounts:
        missing.append(f"COA standar belum lengkap/valid ({len(invalid_accounts)} akun)")

    mappings = {}
    for mapping in AccountMapping.objects.filter(
        tenant=tenant, key__in=MAPPING_TEMPLATE, effective_from__lte=on_date,
    ).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=on_date),
    ).select_related("account").order_by("key", "-effective_from"):
        mappings.setdefault(mapping.key, mapping.account)

    invalid_mappings = []
    for key in MAPPING_TEMPLATE:
        account = mappings.get(key)
        allowed_types, allowed_groups = MAPPING_RULES[key]
        if (
            account is None or account.tenant_id != tenant.pk or not account.is_active
            or not account.is_postable or account.account_type not in allowed_types
            or account.report_group not in allowed_groups
            or key in {"CASH", "BANK"} and not account.is_cash_account
        ):
            invalid_mappings.append(key)
    if invalid_mappings:
        missing.append(f"Mapping akun belum lengkap/valid ({len(invalid_mappings)} mapping)")

    fiscal_year = FiscalYear.objects.filter(tenant=tenant, year=on_date.year).first()
    expected_periods = {date(on_date.year, month, 1) for month in range(1, 13)}
    actual_periods = set()
    if fiscal_year:
        actual_periods = set(AccountingPeriod.objects.filter(
            tenant=tenant, fiscal_year=fiscal_year,
        ).values_list("period", flat=True))
    if (
        fiscal_year is None
        or fiscal_year.start_date != date(on_date.year, 1, 1)
        or fiscal_year.end_date != date(on_date.year, 12, 31)
        or actual_periods != expected_periods
    ):
        missing.append(f"Tahun fiskal {on_date.year} belum memiliki 12 periode yang lengkap")

    return {"ready": not missing, "missing": missing}


def _decimal(value, field):
    try:
        amount = Decimal(str(value or 0))
    except (InvalidOperation, TypeError):
        raise ValidationError(f"Nilai {field} tidak valid.")
    if amount != amount.quantize(Decimal("0.01")):
        raise ValidationError(f"Nilai {field} maksimal dua angka desimal.")
    return amount


def _resolve_account(tenant, value):
    if isinstance(value, Account):
        account = value
    elif isinstance(value, int):
        account = Account.objects.filter(tenant=tenant, pk=value).first()
    else:
        account = Account.objects.filter(tenant=tenant, code=str(value)).first()
    if account is None:
        raise ValidationError("Akun tidak ditemukan untuk tenant ini.")
    if account.tenant_id != tenant.pk:
        raise ValidationError("Akun harus berasal dari tenant yang sama.")
    if not account.is_postable:
        raise ValidationError(f"Akun {account.code} adalah header dan tidak boleh diposting.")
    if not account.is_active:
        raise ValidationError(f"Akun {account.code} nonaktif.")
    return account


def _normalize_lines(tenant, lines):
    if not lines or len(lines) < 2:
        raise ValidationError("Jurnal minimal memiliki dua baris.")
    normalized = []
    for raw in lines:
        account = _resolve_account(tenant, raw.get("account"))
        debit = _decimal(raw.get("debit", 0), "debit")
        credit = _decimal(raw.get("credit", 0), "kredit")
        if debit < 0 or credit < 0:
            raise ValidationError("Debit dan kredit tidak boleh negatif.")
        if (debit > 0) == (credit > 0):
            raise ValidationError("Setiap baris harus memiliki tepat satu sisi debit atau kredit.")
        cost_center = raw.get("cost_center", "") or ""
        if cost_center not in {"", *JournalLine.CostCenter.values}:
            raise ValidationError("Cost center tidak valid.")
        normalized.append({
            "account": account,
            "debit": debit,
            "credit": credit,
            "memo": raw.get("memo", "") or "",
            "cost_center": cost_center,
        })
    total_debit = sum(line["debit"] for line in normalized)
    total_credit = sum(line["credit"] for line in normalized)
    if total_debit != total_credit:
        raise ValidationError("Total debit dan kredit harus sama.")
    if total_debit <= 0:
        raise ValidationError("Nilai jurnal harus lebih dari nol.")
    return normalized


def _lines_signature(lines):
    return [
        (line["account"].pk, line["debit"], line["credit"], line["memo"], line["cost_center"])
        for line in lines
    ]


def _entry_matches(entry, *, entry_type, date_value, description, source_module, source_type, source_id, party_type, party_id, party_name, source_period, lines):
    if entry.entry_type != entry_type or entry.date != date_value or entry.description != description:
        return False
    if (entry.source_module, entry.source_type, entry.source_id) != (source_module, source_type, source_id):
        return False
    if (entry.party_type, entry.party_id, entry.party_name) != (party_type, party_id, party_name):
        return False
    if entry.source_period_id != (source_period.pk if source_period else None):
        return False
    existing_lines = [
        (line.account_id, line.debit, line.credit, line.memo, line.cost_center)
        for line in entry.lines.all().order_by("pk")
    ]
    return existing_lines == _lines_signature(lines)


@transaction.atomic
def create_journal(
    *,
    tenant,
    date=None,
    date_value=None,
    description,
    lines,
    entry_type=JournalEntry.EntryType.MANUAL,
    source_module="",
    source_type="",
    source_id="",
    source_key="",
    source_period=None,
    party_type="",
    party_id="",
    party_name="",
    user=None,
    status=JournalEntry.Status.DRAFT,
    period=None,
):
    date_value = date_value or date
    if date_value is None:
        raise ValidationError("Tanggal jurnal wajib diisi.")
    normalized = _normalize_lines(tenant, lines)
    entry_type = str(entry_type)
    requested_status = str(status)
    if entry_type != JournalEntry.EntryType.OPENING:
        opening = OpeningBalanceBatch.objects.filter(tenant=tenant).first()
        if opening is not None and opening.status != OpeningBalanceBatch.Status.LOCKED:
            raise ValidationError("Saldo awal harus disetujui, diposting, dan dikunci sebelum jurnal operasional.")
    def _reconcile_existing():
        existing = JournalEntry.objects.filter(tenant=tenant, source_key=source_key).prefetch_related("lines").first()
        if existing is None:
            return None
        if not _entry_matches(
            existing,
            entry_type=entry_type,
            date_value=date_value,
            description=description,
            source_module=source_module,
            source_type=source_type,
            source_id=source_id,
            party_type=party_type,
            party_id=party_id,
            party_name=party_name,
            source_period=source_period,
            lines=normalized,
        ):
            raise ValidationError("source_key sudah dipakai dengan payload berbeda.")
        if requested_status == JournalEntry.Status.POSTED and existing.status == JournalEntry.Status.DRAFT:
            post_journal(existing, user=user)
        return existing

    if source_key:
        existing = _reconcile_existing()
        if existing is not None:
            return existing
    if period is None:
        period = get_open_period(tenant, date_value)
    else:
        if period.tenant_id != tenant.pk:
            raise ValidationError("Periode harus berasal dari tenant yang sama.")
        if period.period.year != date_value.year or period.period.month != date_value.month:
            raise ValidationError("Tanggal jurnal harus berada di periode yang sama.")
    try:
        # Savepoint: bila insert gagal karena balapan source_key, hanya
        # savepoint ini yang rollback dan transaksi induk tetap dipakai.
        with transaction.atomic():
            entry = JournalEntry(
                tenant=tenant,
                number=next_document_number(tenant, "journal", date_value.year),
                date=date_value,
                period=period,
                description=description,
                entry_type=entry_type,
                source_module=source_module,
                source_type=source_type,
                source_id=source_id,
                source_key=source_key,
                source_period=source_period,
                party_type=party_type,
                party_id=party_id,
                party_name=party_name,
                created_by=user,
            )
            entry.full_clean()
            entry.save()
            for line in normalized:
                journal_line = JournalLine(entry=entry, **line)
                journal_line.full_clean()
                journal_line.save()
    except IntegrityError:
        # Request lain membuat jurnal dengan source_key sama lebih dulu;
        # samakan hasil lewat jalur idempoten, bukan IntegrityError mentah.
        existing = _reconcile_existing() if source_key else None
        if existing is None:
            raise
        return existing
    if requested_status == JournalEntry.Status.POSTED:
        post_journal(entry, user=user)
        entry.refresh_from_db()
    return entry


@transaction.atomic
def post_journal(entry, *, user=None):
    require_owner(entry.tenant, user)
    entry = JournalEntry.objects.select_for_update(of=("self",)).select_related("period", "period__fiscal_year").get(pk=entry.pk)
    if entry.status == JournalEntry.Status.POSTED:
        return entry
    if entry.status != JournalEntry.Status.DRAFT:
        raise ValidationError("Hanya jurnal draft yang bisa diposting.")
    if entry.entry_type != JournalEntry.EntryType.OPENING:
        opening = OpeningBalanceBatch.objects.filter(tenant=entry.tenant).first()
        if opening is not None and opening.status != OpeningBalanceBatch.Status.LOCKED:
            raise ValidationError("Saldo awal harus disetujui, diposting, dan dikunci sebelum jurnal operasional.")
    period = AccountingPeriod.objects.select_for_update(of=("self",)).select_related("fiscal_year").get(pk=entry.period_id)
    if period.status != AccountingPeriod.Status.OPEN:
        raise ValidationError("Periode sudah ditutup; jurnal tidak bisa diposting.")
    if period.fiscal_year.status != FiscalYear.Status.OPEN:
        raise ValidationError("Tahun fiskal sudah ditutup; jurnal tidak bisa diposting.")
    lines = list(entry.lines.select_related("account"))
    if len(lines) < 2:
        raise ValidationError("Jurnal minimal memiliki dua baris.")
    total_debit = sum((line.debit for line in lines), Decimal("0"))
    total_credit = sum((line.credit for line in lines), Decimal("0"))
    if total_debit != total_credit:
        raise ValidationError("Total debit dan kredit harus sama.")
    if total_debit <= 0:
        raise ValidationError("Nilai jurnal harus lebih dari nol.")
    entry.status = JournalEntry.Status.POSTED
    entry.posted_by = user
    entry.posted_at = timezone.now()
    entry.save(update_fields=["status", "posted_by", "posted_at", "updated_at"])
    _log(entry.tenant, user, FinanceAuditLog.Action.POST, entry, before={"status": "draft"}, after={"status": "posted"})
    return entry


@transaction.atomic
def reverse_journal(entry, *, user=None, reason, date_value=None, date=None):
    date_value = date_value or date
    require_owner(entry.tenant, user)
    if not reason.strip():
        raise ValidationError("Alasan pembalik wajib diisi.")
    original = JournalEntry.objects.select_for_update(of=("self",)).select_related("period").get(pk=entry.pk)
    if original.entry_type == JournalEntry.EntryType.OPENING:
        raise ValidationError("Saldo awal tidak bisa dibalik; buat jurnal penyesuaian.")
    if original.status == JournalEntry.Status.REVERSED:
        existing = JournalEntry.objects.filter(tenant=original.tenant, reversal_of=original).first()
        if existing is not None:
            return existing
    if original.status != JournalEntry.Status.POSTED:
        raise ValidationError("Hanya jurnal posted yang bisa dibalik.")
    date_value = date_value or timezone.localdate()
    reversed_lines = [
        {
            "account": line.account,
            "debit": line.credit,
            "credit": line.debit,
            "memo": f"Pembalik: {line.memo}" if line.memo else f"Pembalik {original.number}",
            "cost_center": line.cost_center,
        }
        for line in original.lines.select_related("account").all()
    ]
    reversal = create_journal(
        tenant=original.tenant,
        date_value=date_value,
        description=f"Pembalik {original.number}: {reason}",
        lines=reversed_lines,
        entry_type=JournalEntry.EntryType.REVERSAL,
        source_module=original.source_module,
        source_type=original.source_type,
        source_id=original.source_id,
        source_key=f"reversal:{original.number}",
        source_period=original.period,
        party_type=original.party_type,
        party_id=original.party_id,
        party_name=original.party_name,
        user=user,
        status=JournalEntry.Status.POSTED,
    )
    reversal.reversal_of = original
    reversal.save(update_fields=["reversal_of", "updated_at"])
    original.status = JournalEntry.Status.REVERSED
    original.save(update_fields=["status", "updated_at"])
    _log(original.tenant, user, FinanceAuditLog.Action.REVERSE, original, before={"status": "posted"}, after={"status": "reversed", "reversal": reversal.number}, reason=reason)
    return reversal


@transaction.atomic
def close_period(period, *, user=None):
    require_owner(period.tenant, user)
    period = AccountingPeriod.objects.select_for_update(of=("self",)).select_related("fiscal_year").get(pk=period.pk)
    if period.status == AccountingPeriod.Status.CLOSED:
        return period
    if period.fiscal_year.status != FiscalYear.Status.OPEN:
        raise ValidationError("Tahun fiskal sudah ditutup.")
    if period.journals.filter(status=JournalEntry.Status.DRAFT).exists():
        raise ValidationError("Masih ada jurnal draft pada periode ini.")
    period.status = AccountingPeriod.Status.CLOSED
    period.closed_by = user
    period.closed_at = timezone.now()
    period.save(update_fields=["status", "closed_by", "closed_at"])
    _log(period.tenant, user, FinanceAuditLog.Action.CLOSE, period, before={"status": "open"}, after={"status": "closed"})
    return period


@transaction.atomic
def set_mapping(tenant, key, account, *, effective_from, user=None, effective_to=None):
    require_owner(tenant, user)
    # Kunci baris tenant agar dua perubahan mapping bersamaan untuk kunci
    # yang sama tidak saling melewati validasi tumpang tindih.
    from tenancy.models import Tenant

    Tenant.objects.select_for_update(of=("self",)).get(pk=tenant.pk)
    current = AccountMapping.objects.filter(tenant=tenant, key=key, effective_to__isnull=True).order_by("-effective_from").first()
    if current is not None and current.effective_from < effective_from:
        current.effective_to = effective_from - timedelta(days=1)
        current.full_clean()
        current.save(update_fields=["effective_to"])
    mapping = AccountMapping(
        tenant=tenant,
        key=key,
        account=account,
        effective_from=effective_from,
        effective_to=effective_to,
        created_by=user,
    )
    mapping.full_clean()
    mapping.save()
    _log(tenant, user, FinanceAuditLog.Action.CREATE, mapping, after={"key": key, "account": account.code, "effective_from": str(effective_from)})
    return mapping


def _normalize_opening_lines(tenant, lines):
    if not lines or len(lines) < 2:
        raise ValidationError("Saldo awal minimal memiliki dua baris.")
    normalized = []
    balance_types = {Account.Type.ASSET, Account.Type.LIABILITY, Account.Type.EQUITY}
    for raw in lines:
        account = _resolve_account(tenant, raw.get("account"))
        if account.account_type not in balance_types:
            raise ValidationError(f"Akun {account.code} bukan akun neraca; saldo awal tidak boleh memakai akun laba rugi.")
        debit = _decimal(raw.get("debit", 0), "debit")
        credit = _decimal(raw.get("credit", 0), "kredit")
        if debit < 0 or credit < 0:
            raise ValidationError("Debit dan kredit tidak boleh negatif.")
        if (debit > 0) == (credit > 0):
            raise ValidationError("Setiap baris harus memiliki tepat satu sisi debit atau kredit.")
        support_reference = (raw.get("support_reference") or "").strip()
        if not support_reference:
            raise ValidationError(f"Akun {account.code} wajib memiliki referensi daftar pendukung.")
        normalized.append({
            "account": account,
            "debit": debit,
            "credit": credit,
            "memo": raw.get("memo", "") or "",
            "support_reference": support_reference,
            "party_type": raw.get("party_type", "") or "",
            "party_id": raw.get("party_id", "") or "",
        })
    total_debit = sum(line["debit"] for line in normalized)
    total_credit = sum(line["credit"] for line in normalized)
    if total_debit != total_credit:
        raise ValidationError("Total debit dan kredit saldo awal harus sama.")
    if total_debit <= 0:
        raise ValidationError("Nilai saldo awal harus lebih dari nol.")
    return normalized


@transaction.atomic
def create_opening_batch(tenant, *, cutover_date, lines, user=None, notes=""):
    require_owner(tenant, user)
    if OpeningBalanceBatch.objects.filter(tenant=tenant).exists():
        raise ValidationError("Tenant ini sudah memiliki batch saldo awal. Koreksi memakai jurnal penyesuaian.")
    normalized = _normalize_opening_lines(tenant, lines)
    batch = OpeningBalanceBatch(
        tenant=tenant,
        cutover_date=cutover_date,
        notes=notes,
        prepared_by=user,
    )
    batch.full_clean()
    batch.save()
    for line in normalized:
        item = OpeningBalanceLine(batch=batch, **line)
        item.full_clean()
        item.save()
    _log(tenant, user, FinanceAuditLog.Action.CREATE, batch, after={"cutover_date": str(cutover_date), "lines": len(normalized)})
    return batch


@transaction.atomic
def approve_opening_batch(batch, *, user=None):
    require_owner(batch.tenant, user)
    batch = OpeningBalanceBatch.objects.select_for_update(of=("self",)).get(pk=batch.pk)
    if batch.status == OpeningBalanceBatch.Status.APPROVED:
        return batch
    if batch.status != OpeningBalanceBatch.Status.DRAFT:
        raise ValidationError("Hanya saldo awal draft yang bisa disetujui.")
    if not batch.is_balanced:
        raise ValidationError("Saldo awal belum seimbang.")
    batch.status = OpeningBalanceBatch.Status.APPROVED
    batch.approved_by = user
    batch.approved_at = timezone.now()
    batch.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    _log(batch.tenant, user, FinanceAuditLog.Action.APPROVE, batch, before={"status": "draft"}, after={"status": "approved"})
    return batch


@transaction.atomic
def post_opening_batch(batch, *, user=None):
    require_owner(batch.tenant, user)
    batch = OpeningBalanceBatch.objects.select_for_update(of=("self",)).get(pk=batch.pk)
    if batch.status == OpeningBalanceBatch.Status.LOCKED:
        return batch
    if batch.status == OpeningBalanceBatch.Status.POSTED:
        if not batch.journal_id:
            raise ValidationError("Saldo awal berstatus posted tetapi belum memiliki jurnal.")
        batch.status = OpeningBalanceBatch.Status.LOCKED
        batch.locked_at = timezone.now()
        batch.save(update_fields=["status", "locked_at", "updated_at"])
        _log(batch.tenant, user, FinanceAuditLog.Action.LOCK, batch, before={"status": "posted"}, after={"status": "locked"})
        return batch
    if batch.status != OpeningBalanceBatch.Status.APPROVED:
        raise ValidationError("Saldo awal harus disetujui owner sebelum diposting.")
    if not batch.approved_by_id:
        raise ValidationError("Saldo awal belum memiliki persetujuan owner.")
    if not batch.is_balanced:
        raise ValidationError("Saldo awal belum seimbang.")
    journal_lines = [
        {
            "account": line.account,
            "debit": line.debit,
            "credit": line.credit,
            "memo": line.memo or line.support_reference,
        }
        for line in batch.lines.select_related("account").all()
    ]
    entry = create_journal(
        tenant=batch.tenant,
        date_value=batch.cutover_date,
        description=f"Saldo awal per {batch.cutover_date:%d/%m/%Y}",
        lines=journal_lines,
        entry_type=JournalEntry.EntryType.OPENING,
        source_module="finance",
        source_type="opening",
        source_id=str(batch.pk),
        source_key=f"opening:{batch.pk}",
        user=user,
        status=JournalEntry.Status.POSTED,
    )
    batch.journal = entry
    batch.status = OpeningBalanceBatch.Status.LOCKED
    batch.locked_at = timezone.now()
    batch.save(update_fields=["journal", "status", "locked_at", "updated_at"])
    _log(batch.tenant, user, FinanceAuditLog.Action.POST, batch, before={"status": "approved"}, after={"status": "posted", "journal": entry.number})
    _log(batch.tenant, user, FinanceAuditLog.Action.LOCK, batch, before={"status": "posted"}, after={"status": "locked"})
    return batch


@transaction.atomic
def delete_opening_batch(batch, *, user=None):
    require_owner(batch.tenant, user)
    batch = OpeningBalanceBatch.objects.select_for_update(of=("self",)).get(pk=batch.pk)
    if batch.status != OpeningBalanceBatch.Status.DRAFT:
        raise ValidationError("Hanya saldo awal draft yang boleh dihapus.")
    _log(batch.tenant, user, FinanceAuditLog.Action.VOID, batch, before={"status": "draft"}, after={"status": "dihapus"})
    batch.delete()


@transaction.atomic
def lock_opening_batch(batch, *, user=None):
    require_owner(batch.tenant, user)
    batch = OpeningBalanceBatch.objects.select_for_update(of=("self",)).get(pk=batch.pk)
    if batch.status == OpeningBalanceBatch.Status.LOCKED:
        return batch
    if batch.status != OpeningBalanceBatch.Status.POSTED:
        raise ValidationError("Saldo awal harus diposting sebelum dikunci.")
    batch.status = OpeningBalanceBatch.Status.LOCKED
    batch.locked_at = timezone.now()
    batch.save(update_fields=["status", "locked_at", "updated_at"])
    _log(batch.tenant, user, FinanceAuditLog.Action.LOCK, batch, before={"status": "posted"}, after={"status": "locked"})
    return batch


def _log(tenant, user, action, obj, *, before=None, after=None, reason=""):
    FinanceAuditLog.objects.create(
        tenant=tenant,
        user=user,
        action=action,
        object_type=obj.__class__.__name__,
        object_id=str(obj.pk),
        before=before,
        after=after,
        reason=reason,
    )
