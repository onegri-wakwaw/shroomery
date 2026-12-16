"""Jurnal pendapatan dan HPP penjualan baglog ke buku besar keuangan."""

from django.core.exceptions import ValidationError

from .api import _error_text, _is_owner, _ledger_date_with_note, _ledger_gate, _money
from .models import JournalEntry
from .services import create_journal, mapping_account


def post_baglog_invoice(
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
    """Catat piutang, pendapatan, dan HPP saat tagihan penjualan baglog terbit.

    Pemasukan kas tidak dijurnal di sini; pembayaran dicatat terpisah oleh
    :func:`post_baglog_payment`. HPP memakai snapshot per baglog dari baris
    tagihan, sehingga jurnal konsisten dengan laporan margin. Late cost
    penyesuaian overhead belum dijurnal karena nilai finalnya baru diketahui
    saat tutup overhead.
    """
    if not _ledger_gate(tenant, user):
        return None

    amount = _money(total)
    if amount <= 0:
        return None

    invoice_date, recognized_note = _ledger_date_with_note(tenant, invoice_date)

    try:
        receivable = mapping_account(tenant, "AR", invoice_date)
        revenue = mapping_account(tenant, "SALES_REVENUE_BAGLOG", invoice_date)
        cogs = mapping_account(tenant, "COGS_BAGLOG", invoice_date)
        finished = mapping_account(tenant, "FINISHED_BAGLOG", invoice_date)
        lines = [
            {"account": receivable, "debit": amount, "memo": "Piutang penjualan baglog"},
            {"account": revenue, "credit": amount, "memo": "Pendapatan penjualan baglog"},
        ]
        cost_amount = _money(cost_total)
        if cost_amount > 0:
            lines.extend([
                {"account": cogs, "debit": cost_amount, "memo": "HPP baglog terjual"},
                {"account": finished, "credit": cost_amount, "memo": "Persediaan baglog keluar"},
            ])
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        return create_journal(
            tenant=tenant,
            date_value=invoice_date,
            description=((memo or f"Penjualan baglog {invoice_number}") + recognized_note)[:255],
            lines=lines,
            entry_type=JournalEntry.EntryType.SALES,
            source_module="tenancy",
            source_type="baglog_invoice",
            source_id=str(invoice_id),
            source_key=f"baglog_invoice:{invoice_id}",
            party_type="customer" if customer_id else "",
            party_id=str(customer_id or ""),
            party_name=customer_name or "",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal penjualan baglog gagal dibuat: {_error_text(error)}") from error


def post_baglog_payment(*, tenant, payment_id, invoice_number, payment_date, amount, user=None):
    """Catat penerimaan kas dari pelanggan atas tagihan baglog."""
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
            description=f"Pembayaran tagihan {invoice_number}{recognized_note}"[:255],
            lines=[
                {"account": cash, "debit": amount, "memo": "Kas diterima"},
                {"account": receivable, "credit": amount, "memo": "Pelunasan piutang"},
            ],
            entry_type=JournalEntry.EntryType.SALES,
            source_module="tenancy",
            source_type="baglog_payment",
            source_id=str(payment_id),
            source_key=f"baglog_payment:{payment_id}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal pembayaran baglog gagal dibuat: {_error_text(error)}") from error
