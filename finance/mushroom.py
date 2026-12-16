"""Jurnal panen jamur segar ke buku besar keuangan."""
from decimal import Decimal

from django.core.exceptions import ValidationError

from .api import _error_text, _is_owner, _ledger_date_with_note, _ledger_gate, _money
from .models import JournalEntry
from .services import create_journal, mapping_account


def post_harvest_journal(*, tenant, harvest, user=None):
    """Kapitalisasi biaya panen: persediaan jamur lawan baglog dan kendali overhead.

    ``baglog_cost_converted`` keluar dari persediaan baglog siap jual (1320)
    dan porsi overhead fruiting masuk akun kendali overhead (1340); keduanya
    menjadi persediaan jamur segar (1330) sampai terjual/busuk. Mengembalikan
    ``None`` hanya bila fitur keuangan tidak aktif; bila aktif, buku besar
    disiapkan otomatis pada pemakaian pertama.
    """
    if not _ledger_gate(tenant, user):
        return None

    baglog_cost = _money(harvest.baglog_cost_converted)
    fruiting_cost = _money(Decimal(harvest.quantity_kg) * Decimal(harvest.oh_per_kg))
    total = baglog_cost + fruiting_cost
    if total <= 0:
        return None

    date_value, recognized_note = _ledger_date_with_note(tenant, harvest.harvest_date)

    try:
        inventory = mapping_account(tenant, "MUSHROOM_INVENTORY", date_value)
        status = JournalEntry.Status.POSTED if _is_owner(tenant, user) else JournalEntry.Status.DRAFT
        lines = [{"account": inventory, "debit": total, "memo": "Panen jamur segar"}]
        if baglog_cost > 0:
            finished = mapping_account(tenant, "FINISHED_BAGLOG", date_value)
            lines.append({
                "account": finished,
                "credit": baglog_cost,
                "memo": "Baglog diafkir saat panen",
            })
        if fruiting_cost > 0:
            control = mapping_account(tenant, "OVERHEAD_CONTROL", date_value)
            lines.append({
                "account": control,
                "credit": fruiting_cost,
                "memo": "Overhead fruiting teralokasi",
            })
        lot_label = harvest.allocation.lot_number or f"#{harvest.allocation_id}"
        description = (
            f"Panen jamur {harvest.harvest_date:%d/%m/%Y} — lot {lot_label}{recognized_note}"
        )[:255]
        return create_journal(
            tenant=tenant,
            date_value=date_value,
            description=description,
            lines=lines,
            entry_type=JournalEntry.EntryType.HARVEST,
            source_module="tenancy",
            source_type="mushroom_harvest",
            source_id=str(harvest.pk),
            source_key=f"mushroom_harvest:{harvest.pk}",
            user=user,
            status=status,
        )
    except ValidationError as error:
        raise ValueError(f"Jurnal panen jamur gagal dibuat: {_error_text(error)}") from error