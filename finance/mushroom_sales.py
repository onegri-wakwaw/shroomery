"""Jurnal penjualan jamur segar: tagihan, pembayaran, dan write-off."""

from django.core.exceptions import ValidationError

from .api import _error_text, _is_owner, _ledger_date_with_note, _ledger_gate, _money
from .models import JournalEntry
from .services import create_journal, mapping_account


def post_mushroom_invoice(
    *,
    tenant,
    invoice_id,
    invoice_number,
    invoice_date,
    total,
    cost_total,
    memo=None,
    customer_id="",
    customer_name="",
    user=None,
):
    """Catat piutang, pendapatan, dan HPP saat tagihan jamur segar terbit.

    COGS memakai snapshot HPP rata-rata lot per baris tagihan, sehingga jurnal
    konsisten dengan laporan margin. Late cost penyesuaian tarif fruiting
    belum dijurnal karena nilai finalnya baru diketahui saat tutup bulan
    pool fruiting.
    """
    if not _ledger_gate(tenant, user):
        return None

    amount = _money(total)
    if amount <= 0:
        return None

    invoice_date, recognized_note = _ledger_date_with_note(tenant, invoice_date)

    try:
        receivable = mapping_account(tenant, "AR", invoice_date)
        revenue = mapping_account(tenant, "SALES_REVENUE_MUSHROOM", invoice_date)
        cogs = mapping_account(tenant, "COGS_MUSHROOM", invoice_date)
        inventory = mapping_account(tenant, "MUSHROOM_INVENTORY", invoice_date)
        lines = [
            {"account": receivable, "debit": amount, "memo": "Piutang penjualan jamur segar"},
            {"account": revenue, "credit": amount, "memo": "Pendapatan penjualan jamur segar"},
        ]
        cost_amount = _money(cost_total)
        if cost_amount > 0:
            lines.extend([
                {"account": cogs, "debit": cost_amount, "memo": "HPP jamur segar terjual"},
                {"account": inventory, "credit": cost_amount, "memo": "Persediaan jamur segar keluar"},
            ])
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        return create_journal(
            tenant=tenant,
            date_value=invoice_date,
            description=((memo or f"Penjualan jamur segar {invoice_number}") + recognized_note)[:255],
            lines=lines,
            entry_type=JournalEntry.EntryType.SALES,
            source_module="tenancy",
            source_type="mushroom_invoice",
            source_id=str(invoice_id),
            source_key=f"mushroom_invoice:{invoice_id}",
            party_type="customer" if customer_id else "",
            party_id=str(customer_id or ""),
            party_name=customer_name or "",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal penjualan jamur segar gagal dibuat: {_error_text(error)}") from error


def post_mushroom_payment(*, tenant, payment_id, invoice_number, payment_date, amount, user=None):
    """Catat penerimaan kas dari pelanggan atas tagihan jamur segar."""
    if not _ledger_gate(tenant, user):
        return None

    amount = _money(amount)
    if amount <= 0:
        return None

    payment_date, recognized_note = _ledger_date_with_note(tenant, payment_date)

    try:
        cash = mapping_account(tenant, "CASH", payment_date)
        receivable = mapping_account(tenant, "AR", payment_date)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        return create_journal(
            tenant=tenant,
            date_value=payment_date,
            description=f"Pembayaran tagihan jamur {invoice_number}{recognized_note}"[:255],
            lines=[
                {"account": cash, "debit": amount, "memo": "Kas diterima"},
                {"account": receivable, "credit": amount, "memo": "Pelunasan piutang"},
            ],
            entry_type=JournalEntry.EntryType.SALES,
            source_module="tenancy",
            source_type="mushroom_payment",
            source_id=str(payment_id),
            source_key=f"mushroom_payment:{payment_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal pembayaran jamur segar gagal dibuat: {_error_text(error)}") from error


def post_mushroom_write_off(
    *,
    tenant,
    write_off_id,
    write_off_date,
    category,
    book_value,
    lot_label="",
    note="",
    user=None,
):
    """Catat nilai buku jamur yang keluar: busuk (1330) atau afkir baglog (1320).

    ``category`` memakai nilai ``"spoiled"`` untuk jamur busuk dan
    ``"baglog_retired"`` untuk afkir baglog akhir siklus.
    """
    if not _ledger_gate(tenant, user):
        return None

    amount = _money(book_value)
    if amount <= 0:
        return None

    write_off_date, recognized_note = _ledger_date_with_note(tenant, write_off_date)

    try:
        expense = mapping_account(tenant, "WRITE_OFF_EXPENSE", write_off_date)
        if category == "baglog_retired":
            inventory = mapping_account(tenant, "FINISHED_BAGLOG", write_off_date)
            memo = "Afkir baglog akhir siklus"
        else:
            inventory = mapping_account(tenant, "MUSHROOM_INVENTORY", write_off_date)
            memo = "Jamur busuk keluar dari persediaan"
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        description = f"{memo} {write_off_date:%d/%m/%Y} — lot {lot_label}".strip()
        if note:
            description = f"{description} · {note}"
        return create_journal(
            tenant=tenant,
            date_value=write_off_date,
            description=f"{description}{recognized_note}"[:255],
            lines=[
                {"account": expense, "debit": amount, "memo": memo},
                {"account": inventory, "credit": amount, "memo": memo},
            ],
            entry_type=JournalEntry.EntryType.EXPENSE,
            source_module="tenancy",
            source_type="mushroom_write_off",
            source_id=str(write_off_id),
            source_key=f"mushroom_write_off:{write_off_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal write-off jamur gagal dibuat: {_error_text(error)}") from error
