"""Kontrak posting dokumen sumber ke buku besar keuangan."""
from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError

from .models import FinanceSetting, JournalEntry
from .services import create_journal, mapping_account


MONEY = Decimal("0.01")


def _money(value):
    return Decimal(value or 0).quantize(MONEY, rounding=ROUND_HALF_UP)


def _is_owner(tenant, user):
    if not user or not user.is_authenticated:
        return False
    # Konsisten dengan views._is_owner dan services.require_owner:
    # superuser platform diperlakukan sebagai owner.
    if user.is_superuser:
        return True
    from tenancy.models import Membership

    return Membership.objects.filter(
        tenant=tenant, user=user, role=Membership.Role.OWNER, is_active=True,
    ).exists()


def _error_text(error):
    messages = getattr(error, "messages", None)
    return "; ".join(messages) if messages else str(error)


def _posted_balance(tenant, account, as_of):
    from .reports import account_balances

    for row in account_balances(tenant, None, as_of):
        if row.account.pk == account.pk:
            return row.closing
    return Decimal("0")


def _finance_enabled(tenant):
    from tenancy.services import feature_enabled

    return feature_enabled(tenant, "finance")


def _ledger_ready(tenant):
    return (
        _finance_enabled(tenant)
        and FinanceSetting.objects.filter(tenant=tenant).exists()
    )


def _floor_date_to_ledger(tenant, date_value):
    """Batasi tanggal jurnal agar tidak sebelum mulai buku besar tenant."""
    setting = FinanceSetting.objects.filter(tenant=tenant).first()
    if setting is None or setting.finance_start_date is None:
        return date_value
    return max(date_value, setting.finance_start_date)


def _ledger_date_with_note(tenant, date_value):
    """Clamp tanggal dokumen ke tanggal paling awal ledger + catatan bila clamp.

    Dokumen sumber yang lebih lama dari ledger (mis. pembelian/sales yang
    mundurnya sebelum keuangan aktif, atau mesin yang baru didaftarkan)
    diakui pada tanggal paling awal ledger; tanggal dokumen aslinya tetap
    tersimpan di catatan sumbernya, dan deskripsi jurnal menambahkan
    keterangan pengakuan pada tanggal ledger.
    """
    floored = _floor_date_to_ledger(tenant, date_value)
    note = "" if floored == date_value else " (diakui saat mulai buku besar)"
    return floored, note


def _ledger_gate(tenant, user=None):
    """Gerbang posting jurnal untuk dokumen sumber.

    Mengembalikan ``False`` bila fitur finance tidak aktif (jurnal dilewati).
    Bila aktif tetapi ledger belum siap, buku besar disiapkan otomatis lebih
    dulu; bila tetap tidak siap setelah disiapkan, ``ValueError`` dengan
    pesan jelas dilempar agar dokumen sumber ikut rollback (jurnal tidak
    boleh hilang diam-diam untuk tenant yang memakai modul keuangan).
    """
    if not _finance_enabled(tenant):
        return False
    if not _ledger_ready(tenant):
        from .services import ensure_ledger

        ensure_ledger(tenant, user=user)
    return True


def material_opening_setup_error(tenant, date_value, user=None):
    """Pesan validasi saldo awal bila ledger tetap belum siap setelah auto-siap."""
    if not _finance_enabled(tenant):
        return None
    from .services import ensure_ledger, ledger_setup_status

    try:
        status = ensure_ledger(tenant, user=user)
    except ValueError:
        status = ledger_setup_status(tenant, on_date=date_value)
    if status["ready"]:
        return None
    return "Saldo awal bahan tidak dapat dicatat karena buku besar belum siap: " + "; ".join(status["missing"]) + "."


def post_material_receipt(
    *,
    tenant,
    purchase_id,
    reference,
    date_value,
    total,
    payment_type,
    supplier_id="",
    supplier_name="",
    user=None,
):
    """Catat penerimaan bahan ke persediaan dan kas/utang usaha.

    Mengembalikan ``None`` hanya bila fitur keuangan tidak aktif. Bila aktif,
    buku besar disiapkan otomatis pada pemakaian pertama sehingga penerimaan
    stok selalu terekam jurnal untuk tenant yang memakai modul keuangan.
    """
    if not _ledger_gate(tenant, user):
        return None

    payment_type = str(payment_type or "")
    credit_key = {
        "cash": "CASH",
        "credit": "AP",
    }.get(payment_type)
    if credit_key is None:
        raise ValueError("Jenis pembayaran pembelian harus tunai atau kredit.")

    amount = _money(total)
    if amount <= 0:
        return None

    date_value, recognized_note = _ledger_date_with_note(tenant, date_value)

    try:
        inventory = mapping_account(tenant, "RAW_MATERIAL_INVENTORY", date_value)
        credit_account = mapping_account(tenant, credit_key, date_value)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        memo_credit = "Utang usaha" if credit_key == "AP" else "Kas"
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=f"Pembelian bahan {reference or '#' + str(purchase_id)}{recognized_note}"[:255],
            lines=[
                {"account": inventory, "debit": amount, "memo": "Persediaan bahan"},
                {"account": credit_account, "credit": amount, "memo": memo_credit},
            ],
            entry_type=JournalEntry.EntryType.PURCHASE,
            source_module="tenancy",
            source_type="material_purchase",
            source_id=str(purchase_id),
            source_key=f"purchase:{purchase_id}",
            party_type="supplier" if supplier_id else "",
            party_id=str(supplier_id or ""),
            party_name=supplier_name or "",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal pembelian gagal dibuat: {_error_text(error)}") from error


def post_material_opening(
    *,
    tenant,
    movement_id,
    material_name,
    date_value,
    total,
    note="",
    user=None,
):
    """Catat saldo awal bahan ke persediaan dan ekuitas saldo awal.

    Dipakai oleh input material manual, impor Excel, dan formulir mutasi stok
    yang membuat mutasi ``opening``. Saldo awal tidak mengubah kas karena tidak
    ada transaksi pembayaran yang diketahui pada saat pencatatan.
    """
    if not _finance_enabled(tenant):
        return None
    setup_error = material_opening_setup_error(tenant, date_value, user=user)
    if setup_error:
        raise ValueError(setup_error)

    amount = _money(total)
    if amount <= 0:
        return None

    date_value, recognized_note = _ledger_date_with_note(tenant, date_value)

    try:
        inventory = mapping_account(tenant, "RAW_MATERIAL_INVENTORY", date_value)
        equity = mapping_account(tenant, "OPENING_BALANCE_EQUITY", date_value)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        description = f"Saldo awal bahan {material_name}{recognized_note}"
        if note:
            description = f"{description} — {note}"[:255]
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=description,
            lines=[
                {"account": inventory, "debit": amount, "memo": "Persediaan bahan awal"},
                {"account": equity, "credit": amount, "memo": "Selisih saldo awal"},
            ],
            entry_type=JournalEntry.EntryType.OPENING,
            source_module="tenancy",
            source_type="material_opening",
            source_id=str(movement_id),
            source_key=f"material_opening:{movement_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal saldo awal bahan gagal dibuat: {_error_text(error)}") from error

def post_machine_acquisition(
    *,
    tenant,
    machine_id,
    machine_name,
    date_value,
    total,
    payment_type,
    user=None,
):
    """Catat perolehan mesin sebagai aset tetap dan kas/utang usaha.

    Nilai perolehan menjadi debit ``1500 Aset Tetap``. Pembayaran tunai
    mengurangi kas, sedangkan pembelian kredit menambah utang usaha. Ledger
    keuangan disiapkan otomatis saat pertama dipakai.
    """
    if not _ledger_gate(tenant, user):
        return None

    payment_type = str(payment_type or "")
    credit_key = {
        "cash": "CASH",
        "credit": "AP",
    }.get(payment_type)
    if credit_key is None:
        raise ValueError("Pembayaran perolehan mesin harus tunai atau kredit.")

    amount = _money(total)
    if amount <= 0:
        return None

    # Mesin lama boleh didaftarkan setelah buku besar mulai; jurnal diakui
    # pada tanggal ledger paling awal, tanggal aslinya tetap di catatan mesin.
    date_value, recognized_note = _ledger_date_with_note(tenant, date_value)

    try:
        equipment = mapping_account(tenant, "PRODUCTION_EQUIPMENT", date_value)
        credit_account = mapping_account(tenant, credit_key, date_value)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        memo_credit = "Utang usaha" if credit_key == "AP" else "Kas"
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=f"Perolehan mesin {machine_name}{recognized_note}"[:255],
            lines=[
                {"account": equipment, "debit": amount, "memo": "Mesin dan peralatan produksi"},
                {"account": credit_account, "credit": amount, "memo": memo_credit},
            ],
            entry_type=JournalEntry.EntryType.PURCHASE,
            source_module="tenancy",
            source_type="production_machine",
            source_id=str(machine_id),
            source_key=f"machine_acquisition:{machine_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal perolehan mesin gagal dibuat: {_error_text(error)}") from error

def post_purchase_payment(
    *,
    tenant,
    payment_id,
    purchase_id,
    reference,
    date_value,
    amount,
    supplier_id="",
    supplier_name="",
    user=None,
):
    """Catat pelunasan utang pembelian bahan dari kas.

    Utang usaha diakui saat barang diterima, sehingga pembayaran hanya
    memindahkan ``2100 Utang Usaha`` ke ``1100 Kas``. Mengembalikan ``None``
    hanya bila fitur keuangan tidak aktif; ledger disiapkan otomatis saat
    pertama dipakai.
    """
    if not _ledger_gate(tenant, user):
        return None

    amount = _money(amount)
    if amount <= 0:
        return None

    date_value, recognized_note = _ledger_date_with_note(tenant, date_value)

    try:
        payable = mapping_account(tenant, "AP", date_value)
        cash = mapping_account(tenant, "CASH", date_value)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=f"Pembayaran pembelian {reference or '#' + str(purchase_id)}{recognized_note}"[:255],
            lines=[
                {"account": payable, "debit": amount, "memo": "Pelunasan utang usaha"},
                {"account": cash, "credit": amount, "memo": "Pembayaran pembelian"},
            ],
            entry_type=JournalEntry.EntryType.PURCHASE_PAYMENT,
            source_module="tenancy",
            source_type="material_purchase_payment",
            source_id=str(payment_id),
            source_key=f"purchase_payment:{payment_id}",
            party_type="supplier" if supplier_id else "",
            party_id=str(supplier_id or ""),
            party_name=supplier_name or "",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal pembayaran pembelian gagal dibuat: {_error_text(error)}") from error


def post_material_consumption(
    *,
    tenant,
    movement_id,
    date_value,
    total,
    note="",
    user=None,
):
    """Catat pemakaian bahan ke WIP baglog dan kurangi persediaan.

    Nilai berasal dari biaya rata-rata yang sudah dibekukan pada
    ``MaterialMovement.unit_cost``. Ledger keuangan disiapkan otomatis saat
    pertama dipakai.
    """
    if not _ledger_gate(tenant, user):
        return None

    amount = _money(total)
    if amount <= 0:
        return None

    date_value, recognized_note = _ledger_date_with_note(tenant, date_value)

    try:
        wip = mapping_account(tenant, "WIP_BAGLOG", date_value)
        inventory = mapping_account(tenant, "RAW_MATERIAL_INVENTORY", date_value)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        description = ((note or f"Pemakaian bahan #{movement_id}") + recognized_note)[:255]
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=description,
            lines=[
                {"account": wip, "debit": amount, "memo": "WIP baglog"},
                {"account": inventory, "credit": amount, "memo": "Persediaan bahan"},
            ],
            entry_type=JournalEntry.EntryType.MATERIAL_USAGE,
            source_module="tenancy",
            source_type="material_consumption",
            source_id=str(movement_id),
            source_key=f"material_usage:{movement_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal pemakaian bahan gagal dibuat: {_error_text(error)}") from error


def post_baglog_transfer(
    *,
    tenant,
    transfer_id,
    date_value,
    quantity,
    remaining_quantity,
    note="",
    user=None,
):
    """Pindahkan biaya WIP ke persediaan baglog siap jual saat transfer Kumbung.

    ``quantity`` adalah baglog baik + reject yang keluar dari inkubasi. Nilai
    reject ikut masuk ke baglog baik, sesuai aturan biaya yang sudah keluar tidak
    hilang. Jurnal hanya dibuat bila tidak ada jurnal pemakaian/transfer draft
    yang belum diposting agar urutan biaya WIP tetap benar.
    """
    if not _ledger_gate(tenant, user):
        return None

    try:
        quantity = int(quantity)
        remaining_quantity = int(remaining_quantity)
    except (TypeError, ValueError):
        return None
    if quantity <= 0 or remaining_quantity <= 0:
        return None

    date_value, recognized_note = _ledger_date_with_note(tenant, date_value)

    drafts = JournalEntry.objects.filter(
        tenant=tenant,
        status=JournalEntry.Status.DRAFT,
        entry_type__in=(
            JournalEntry.EntryType.MATERIAL_USAGE,
            JournalEntry.EntryType.WIP_TRANSFER,
        ),
    ).values_list("number", flat=True)
    draft_numbers = sorted(drafts)
    if draft_numbers:
        raise ValueError(
            "Masih ada jurnal pemakaian atau transfer baglog draft: "
            f"{', '.join(draft_numbers)}. Posting dulu jurnal tersebut sebelum transfer berikutnya."
        )

    try:
        finished = mapping_account(tenant, "FINISHED_BAGLOG", date_value)
        wip = mapping_account(tenant, "WIP_BAGLOG", date_value)
        wip_balance = _posted_balance(tenant, wip, date_value)
        if wip_balance <= 0:
            return None
        if quantity >= remaining_quantity:
            amount = _money(wip_balance)
        else:
            amount = _money(wip_balance * Decimal(quantity) / Decimal(remaining_quantity))
        amount = min(amount, _money(wip_balance))
        if amount <= 0:
            return None
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        description = ((note or f"Transfer baglog #{transfer_id}") + recognized_note)[:255]
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=description,
            lines=[
                {"account": finished, "debit": amount, "memo": f"Baglog siap jual {quantity} baglog"},
                {"account": wip, "credit": amount, "memo": "WIP baglog selesai"},
            ],
            entry_type=JournalEntry.EntryType.WIP_TRANSFER,
            source_module="tenancy",
            source_type="baglog_transfer",
            source_id=str(transfer_id),
            source_key=f"baglog_transfer:{transfer_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal transfer baglog gagal dibuat: {_error_text(error)}") from error
