"""Pembayaran Portal Pelanggan: bukti transfer, verifikasi, dan COD.

Aturan main (desain portal §4.5):

- pelanggan mengunggah bukti transfer untuk tagihannya sendiri; berkas
  menunggu verifikasi tenant;
- tenant memverifikasi bukti → sistem mencatat ``MushroomPayment`` (jurnal
  kas) lalu mengabari pelanggan;
- bukti yang ditolak tidak pernah membukukan kas;
- COD tidak butuh berkas; pembayaran dicatat tenant saat penyerahan.

Semua query dibatasi **tenant dan pelanggan** (dua lapis) secara eksplisit.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from core.angka import format_angka

from ...models import (
    MushroomInvoice,
    MushroomPaymentProof,
    PAYMENT_PROOF_EXTENSIONS,
    PAYMENT_PROOF_MAX_BYTES,
)
from ..sales.mushroom_sales import invoice_balance, record_mushroom_payment
from .notifications import (
    notify_payment_recorded,
    notify_proof_rejected,
    notify_proof_verified,
)

REVIEW_VERIFY = "verify"
REVIEW_REJECT = "reject"


def validate_payment_proof_file(uploaded):
    """Pastikan berkas bukti transfer boleh diunggah.

    Mengembalikan pesan galat dalam Bahasa Indonesia; ``None`` bila berkas
    valid. Format: jpg/jpeg/png/pdf, maksimal 5 MB.
    """
    name = getattr(uploaded, "name", "") or ""
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in PAYMENT_PROOF_EXTENSIONS:
        return "Format berkas harus JPG, PNG, atau PDF."
    size = getattr(uploaded, "size", 0) or 0
    if size > PAYMENT_PROOF_MAX_BYTES:
        return "Ukuran berkas maksimal 5 MB."
    return None


def payment_proofs_for_tenant(tenant, *, status=None):
    """Bukti transfer milik satu tenant (untuk halaman verifikasi staf)."""
    queryset = (
        MushroomPaymentProof.objects.filter(tenant=tenant)
        .select_related("invoice__customer__customer", "uploaded_by", "reviewed_by")
        .order_by("-uploaded_at", "-id")
    )
    if status:
        queryset = queryset.filter(status=status)
    return queryset


def pending_proof_count(tenant):
    """Jumlah bukti transfer yang menunggu verifikasi tenant."""
    return MushroomPaymentProof.objects.filter(
        tenant=tenant, status=MushroomPaymentProof.Status.PENDING,
    ).count()


@transaction.atomic
def upload_payment_proof(*, tenant, customer_link, invoice, user, file, amount, note=""):
    """Unggah bukti transfer pelanggan untuk satu tagihan portal.

    Bukti baru selalu berstatus ``pending``; tenant yang memverifikasi.
    """
    if invoice.tenant_id != tenant.pk:
        raise ValueError("Tagihan tidak ditemukan pada tenant ini.")
    if invoice.source != MushroomInvoice.Source.PORTAL:
        raise ValueError("Bukti transfer hanya untuk tagihan portal.")
    if invoice.customer_id != customer_link.pk:
        raise ValueError("Tagihan ini bukan milik Anda.")
    # Kunci tagihan supaya sisa tagihan tidak berubah di tengah proses
    # (mis. tenant memverifikasi bukti lain secara bersamaan).
    invoice = (
        MushroomInvoice.objects.select_for_update(of=("self",))
        .filter(pk=invoice.pk, tenant=tenant)
        .first()
    )
    if invoice is None:
        raise ValueError("Tagihan tidak ditemukan pada tenant ini.")
    balance = invoice_balance(invoice)
    if balance <= 0:
        raise ValueError("Tagihan ini sudah lunas.")
    amount = Decimal(amount or 0).quantize(Decimal("0.01"))
    if amount <= 0:
        raise ValueError("Nominal bukti transfer harus lebih besar dari nol.")
    if amount > balance:
        raise ValueError(
            f"Nominal bukti transfer melebihi sisa tagihan ({format_angka(balance)})."
        )
    error = validate_payment_proof_file(file)
    if error:
        raise ValueError(error)
    if MushroomPaymentProof.objects.filter(
        tenant=tenant, invoice=invoice, status=MushroomPaymentProof.Status.PENDING,
    ).exists():
        raise ValueError("Sudah ada bukti transfer yang menunggu verifikasi.")
    return MushroomPaymentProof.objects.create(
        tenant=tenant,
        invoice=invoice,
        file=file,
        amount=amount,
        uploaded_by=user,
        note=(note or "")[:240],
    )


@transaction.atomic
def review_payment_proof(*, tenant, proof_id, user, action, note=""):
    """Verifikasi atau tolak bukti transfer; verifikasi mencatat pembayaran."""
    proof = (
        MushroomPaymentProof.objects.select_for_update(of=("self",))
        .filter(pk=proof_id, tenant=tenant)
        .select_related("invoice__customer__customer")
        .first()
    )
    if proof is None:
        raise ValueError("Bukti transfer tidak ditemukan.")
    if proof.status != MushroomPaymentProof.Status.PENDING:
        raise ValueError("Bukti transfer ini sudah diproses.")
    if action not in {REVIEW_VERIFY, REVIEW_REJECT}:
        raise ValueError("Aksi verifikasi bukti transfer tidak dikenal.")

    invoice = proof.invoice
    customer = invoice.customer.customer
    if action == REVIEW_VERIFY:
        record_mushroom_payment(
            tenant=tenant,
            invoice_id=invoice.pk,
            user=user,
            payment_date=timezone.localdate(),
            amount=proof.amount,
            reference=f"Bukti transfer #{proof.pk}",
            note=(note or "")[:240] or f"Bukti transfer #{proof.pk}",
        )
        proof.status = MushroomPaymentProof.Status.VERIFIED
        notify_proof_verified(tenant, customer, proof)
    else:
        proof.status = MushroomPaymentProof.Status.REJECTED
        notify_proof_rejected(tenant, customer, proof)
    proof.reviewed_by = user
    proof.reviewed_at = timezone.now()
    if note:
        proof.note = note[:240]
    proof.save()
    return proof


@transaction.atomic
def record_portal_payment(*, tenant, invoice, user, payment_date, amount, reference="", note=""):
    """Catat pembayaran tagihan portal (COD) tanpa berkas bukti."""
    if invoice.tenant_id != tenant.pk:
        raise ValueError("Tagihan tidak ditemukan pada tenant ini.")
    if invoice.source != MushroomInvoice.Source.PORTAL:
        raise ValueError("Pembayaran portal hanya untuk tagihan portal.")
    payment = record_mushroom_payment(
        tenant=tenant,
        invoice_id=invoice.pk,
        user=user,
        payment_date=payment_date,
        amount=amount,
        reference=reference,
        note=note,
    )
    notify_payment_recorded(tenant, invoice.customer.customer, invoice, payment)
    return payment


def portal_transaction_rows(tenant, customer):
    """Histori transaksi pelanggan: tagihan, pembayaran, dan bukti transfer.

    Setiap baris memuat tagihan beserta pembayaran dan bukti transfer-nya.
    HPP, margin, lot, dan biaya internal tidak pernah ikut.
    """
    invoices = (
        MushroomInvoice.objects.filter(
            tenant=tenant, customer__customer=customer,
            source=MushroomInvoice.Source.PORTAL,
        )
        .select_related("customer")
        .prefetch_related("payments", "payment_proofs")
        .order_by("-invoice_date", "-id")
    )
    rows = []
    for invoice in invoices:
        payments = list(invoice.payments.all())
        paid = sum((payment.amount for payment in payments), Decimal("0"))
        rows.append({
            "invoice": invoice,
            "balance": invoice_balance(invoice),
            "paid": paid,
            "payments": payments,
            "proofs": list(invoice.payment_proofs.all()),
        })
    return rows


def payment_summary(invoice):
    """Ringkasan pembayaran tagihan untuk ditampilkan ke pelanggan."""
    paid = sum((payment.amount for payment in invoice.payments.all()), Decimal("0"))
    balance = Decimal(invoice.total) - paid
    if balance <= 0:
        status = "lunas"
    elif paid > 0:
        status = "sebagian"
    else:
        status = "belum"
    return {
        "paid": paid,
        "balance": balance,
        "status": status,
        "label": {
            "lunas": "Lunas",
            "sebagian": "Dibayar sebagian",
            "belum": "Belum dibayar",
        }[status],
        "total_text": format_angka(invoice.total),
    }
