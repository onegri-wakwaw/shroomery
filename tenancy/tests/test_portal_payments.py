"""Tes Portal Pelanggan PR-3: bukti transfer, COD, dan histori transaksi.

Angka acuan (hitung tangan):

    Beli  : 12 kg × 25.000/kg            = 300.000 (tagihan portal)
    Bukti : pelanggan unggah bukti 300.000
    Verifikasi tenant → pembayaran 300.000, sisa 0 (lunas)
    Jurnal kas: Dr 1100 Kas 300.000 / Cr 1200 AR 300.000

Aturan yang diuji:

- hanya pemilik tagihan yang boleh mengunggah bukti transfer;
- berkas hanya JPG/PNG/PDF maksimal 5 MB dan tidak bisa diubah/hapus;
- verifikasi bukti mencatat pembayaran + jurnal kas, penolakan tidak;
- COD dicatat tenant tanpa berkas bukti;
- histori transaksi hanya memuat tagihan pelanggan sendiri;
- isolasi dua lapis: tenant **dan** pelanggan.
"""

import os
import shutil
import tempfile
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from .base import _TenantApplicationTestCase
from .portal_fixtures import PortalShopMixin

from finance.models import JournalEntry
from tenancy.models import (
    MushroomInvoice,
    MushroomPayment,
    MushroomPaymentProof,
    PortalNotification,
    TenantCustomer,
)

MEDIA_ROOT = tempfile.mkdtemp(prefix="miselium-portal-media-")


@override_settings(MEDIA_ROOT=MEDIA_ROOT)
class PortalPaymentTestCase(PortalShopMixin, _TenantApplicationTestCase):
    """Pelanggan mengunggah bukti, tenant memverifikasi atau mencatat COD."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Folder media dipakai bersama seluruh kelas tes; dipakai ulang karena
        # tiap kelas menghapus foldernya sendiri saat selesai.
        os.makedirs(MEDIA_ROOT, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA_ROOT, ignore_errors=True)

    def _upload_file(self, *, name="bukti.png", content=b"bukti-transfer", size=None):
        payload = content if size is None else b"x" * size
        return SimpleUploadedFile(name, payload, content_type="image/png")

    def _upload_proof(self, *, amount="300.000", file=None, invoice=None):
        invoice = invoice or self._invoice
        return self.client.post(
            reverse("portal-invoice-detail", args=[invoice.pk]),
            {
                "amount": amount,
                "file": file or self._upload_file(),
                "note": "Transfer tanggal hari ini",
            },
        )

    def setUp(self):
        super().setUp()
        self._invoice = self._purchase()
        self.client.force_login(self.account.user)


class PortalProofUploadTests(PortalPaymentTestCase):
    """Pelanggan mengunggah bukti transfer untuk tagihannya sendiri."""

    def test_upload_creates_pending_proof(self):
        response = self._upload_proof()

        self.assertRedirects(
            response, reverse("portal-invoice-detail", args=[self._invoice.pk]),
        )
        proof = MushroomPaymentProof.objects.get(invoice=self._invoice)
        self.assertEqual(proof.tenant_id, self.tenant.pk)
        self.assertEqual(proof.amount, Decimal("300000.00"))
        self.assertEqual(proof.status, MushroomPaymentProof.Status.PENDING)
        self.assertTrue(proof.file.name.endswith(".png"))

    def test_upload_does_not_record_payment(self):
        self._upload_proof()

        self.assertFalse(MushroomPayment.objects.filter(invoice=self._invoice).exists())

    def test_upload_rejects_unsupported_extension(self):
        response = self._upload_proof(file=self._upload_file(name="bukti.txt"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "JPG, PNG, atau PDF")
        self.assertFalse(MushroomPaymentProof.objects.exists())

    def test_upload_rejects_file_too_large(self):
        response = self._upload_proof(file=self._upload_file(size=5 * 1024 * 1024 + 1))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "maksimal 5 MB")
        self.assertFalse(MushroomPaymentProof.objects.exists())

    def test_upload_rejects_amount_above_balance(self):
        response = self._upload_proof(amount="400.000")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "melebihi sisa tagihan")
        self.assertFalse(MushroomPaymentProof.objects.exists())

    def test_second_pending_proof_is_rejected(self):
        self._upload_proof()

        response = self._upload_proof()

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "menunggu verifikasi")
        self.assertEqual(MushroomPaymentProof.objects.count(), 1)

    def test_customer_cannot_upload_for_other_customer_invoice(self):
        other = self._other_portal_customer()
        self.client.force_login(other.user)

        response = self._upload_proof()

        self.assertRedirects(response, reverse("portal-invoices"))
        self.assertFalse(MushroomPaymentProof.objects.exists())

    def test_customer_cannot_open_workspace_invoice(self):
        from tenancy.domain.sales.mushroom_sales import create_mushroom_invoice

        workspace_invoice = create_mushroom_invoice(
            tenant=self.tenant, user=self.owner, customer_id=self.link.pk,
            invoice_date=self.today,
            lines=[{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("1")}],
        )

        response = self.client.get(
            reverse("portal-invoice-detail", args=[workspace_invoice.pk]),
        )

        self.assertRedirects(response, reverse("portal-invoices"))

    def test_proof_file_cannot_be_deleted(self):
        self._upload_proof()
        proof = MushroomPaymentProof.objects.get()

        with self.assertRaisesMessage(ValueError, "tidak dapat dihapus"):
            proof.delete()


class PortalProofFileAccessTests(PortalPaymentTestCase):
    """Berkas bukti hanya boleh dibaca pemilik tagihan atau staf tenant."""

    def setUp(self):
        super().setUp()
        self._upload_proof()
        self.proof = MushroomPaymentProof.objects.get()

    def test_owner_can_download_own_proof(self):
        response = self.client.get(
            reverse("portal-payment-proof-file", args=[self.proof.pk]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("inline", response["Content-Disposition"])

    def test_other_customer_cannot_download_proof(self):
        other = self._other_portal_customer()
        self.client.force_login(other.user)

        response = self.client.get(
            reverse("portal-payment-proof-file", args=[self.proof.pk]),
        )

        self.assertEqual(response.status_code, 404)

    def test_tenant_staff_can_download_proof(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("portal-proof-file", args=[self.proof.pk]),
        )

        self.assertEqual(response.status_code, 200)

    def test_other_tenant_staff_cannot_download_proof(self):
        self.client.force_login(self.other_owner)

        response = self.client.get(
            reverse("portal-proof-file", args=[self.proof.pk]),
        )

        self.assertEqual(response.status_code, 404)

    def test_portal_customer_cannot_use_staff_file_url(self):
        response = self.client.get(
            reverse("portal-proof-file", args=[self.proof.pk]),
        )

        self.assertEqual(response.status_code, 403)

    def test_raw_media_url_is_not_served(self):
        response = self.client.get(self.proof.file.url)

        self.assertEqual(response.status_code, 404)


class PortalProofReviewTests(PortalPaymentTestCase):
    """Tenant memverifikasi atau menolak bukti transfer."""

    def setUp(self):
        super().setUp()
        self._upload_proof()
        self.proof = MushroomPaymentProof.objects.get()

    def test_verify_records_payment_and_cash_journal(self):
        self.client.force_login(self.owner)

        response = self.client.post(reverse("portal-management"), {
            "action": "verify_proof",
            "proof_id": str(self.proof.pk),
            "note": "Transfer diterima",
        })

        self.assertRedirects(response, reverse("portal-management"))
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, MushroomPaymentProof.Status.VERIFIED)
        self.assertEqual(self.proof.reviewed_by_id, self.owner.pk)
        payment = MushroomPayment.objects.get(invoice=self._invoice)
        self.assertEqual(payment.amount, Decimal("300000.00"))
        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_payment", source_id=str(payment.pk),
        )
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1100"].debit, Decimal("300000.00"))
        self.assertEqual(lines["1200"].credit, Decimal("300000.00"))

    def test_verify_creates_customer_notification(self):
        self.client.force_login(self.owner)

        self.client.post(reverse("portal-management"), {
            "action": "verify_proof", "proof_id": str(self.proof.pk), "note": "",
        })

        notification = PortalNotification.objects.get(
            kind=PortalNotification.Kind.PROOF_VERIFIED,
            tenant=self.tenant, customer=self.account.customer,
        )
        self.assertIn(self._invoice.invoice_number, notification.body)

    def test_reject_does_not_record_payment(self):
        self.client.force_login(self.owner)

        response = self.client.post(reverse("portal-management"), {
            "action": "reject_proof",
            "proof_id": str(self.proof.pk),
            "note": "Bukti tidak terbaca",
        })

        self.assertRedirects(response, reverse("portal-management"))
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, MushroomPaymentProof.Status.REJECTED)
        self.assertEqual(self.proof.note, "Bukti tidak terbaca")
        self.assertFalse(MushroomPayment.objects.filter(invoice=self._invoice).exists())
        notification = PortalNotification.objects.get(
            kind=PortalNotification.Kind.PROOF_REJECTED,
            tenant=self.tenant, customer=self.account.customer,
        )
        self.assertTrue(notification.title)

    def test_proof_cannot_be_reviewed_twice(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("portal-management"), {
            "action": "verify_proof", "proof_id": str(self.proof.pk), "note": "",
        })

        response = self.client.post(reverse("portal-management"), {
            "action": "reject_proof", "proof_id": str(self.proof.pk), "note": "",
        })

        self.assertRedirects(response, reverse("portal-management"))
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, MushroomPaymentProof.Status.VERIFIED)
        self.assertEqual(MushroomPayment.objects.filter(invoice=self._invoice).count(), 1)

    def test_other_tenant_cannot_review_proof(self):
        self.client.force_login(self.other_owner)

        self.client.post(reverse("portal-management"), {
            "action": "verify_proof", "proof_id": str(self.proof.pk), "note": "",
        })

        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, MushroomPaymentProof.Status.PENDING)
        self.assertFalse(MushroomPayment.objects.filter(invoice=self._invoice).exists())

    def test_member_without_manager_role_cannot_review_proof(self):
        from tenancy.models import Membership

        member = self.User.objects.create_user("staff", password="SecurePass123!")
        Membership.objects.create(
            user=member, tenant=self.tenant, role=Membership.Role.OPERATOR,
        )
        self.client.force_login(member)

        response = self.client.post(reverse("portal-management"), {
            "action": "verify_proof", "proof_id": str(self.proof.pk), "note": "",
        })

        self.assertEqual(response.status_code, 403)
        self.proof.refresh_from_db()
        self.assertEqual(self.proof.status, MushroomPaymentProof.Status.PENDING)

    def test_tenant_management_lists_pending_proof(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("portal-management"))

        self.assertContains(response, self._invoice.invoice_number)
        self.assertContains(response, "300.000")

    def test_other_tenant_does_not_see_proof(self):
        self.client.force_login(self.other_owner)

        response = self.client.get(reverse("portal-management"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self._invoice.invoice_number)


class PortalCodPaymentTests(PortalPaymentTestCase):
    """COD: tenant mencatat pembayaran tanpa berkas bukti."""

    def setUp(self):
        super().setUp()
        self.cod_invoice = self._purchase(quantity_kg=Decimal("5"), payment_method="cod")

    def test_tenant_records_cod_payment(self):
        self.client.force_login(self.owner)

        response = self.client.post(reverse("portal-management"), {
            "action": "record_portal_payment",
            "invoice_id": str(self.cod_invoice.pk),
            "payment_date": self.today.isoformat(),
            "amount": "125.000",
            "reference": "",
            "note": "Dibayar saat pengiriman",
        })

        self.assertRedirects(response, reverse("portal-management"))
        payment = MushroomPayment.objects.get(invoice=self.cod_invoice)
        self.assertEqual(payment.amount, Decimal("125000.00"))
        notification = PortalNotification.objects.get(
            kind=PortalNotification.Kind.PAYMENT_RECORDED,
            tenant=self.tenant, customer=self.account.customer,
        )
        self.assertIn("125.000", notification.body)

    def test_payment_above_balance_is_rejected(self):
        self.client.force_login(self.owner)

        self.client.post(reverse("portal-management"), {
            "action": "record_portal_payment",
            "invoice_id": str(self.cod_invoice.pk),
            "payment_date": self.today.isoformat(),
            "amount": "500.000",
            "reference": "",
            "note": "",
        })

        self.assertFalse(MushroomPayment.objects.filter(invoice=self.cod_invoice).exists())

    def test_payment_for_workspace_invoice_is_rejected(self):
        from tenancy.domain.sales.mushroom_sales import create_mushroom_invoice

        workspace_invoice = create_mushroom_invoice(
            tenant=self.tenant, user=self.owner, customer_id=self.link.pk,
            invoice_date=self.today,
            lines=[{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("1")}],
        )
        self.client.force_login(self.owner)

        self.client.post(reverse("portal-management"), {
            "action": "record_portal_payment",
            "invoice_id": str(workspace_invoice.pk),
            "payment_date": self.today.isoformat(),
            "amount": "25.000",
            "reference": "",
            "note": "",
        })

        self.assertFalse(
            MushroomPayment.objects.filter(invoice=workspace_invoice).exists()
        )

    def test_other_tenant_cannot_record_portal_payment(self):
        self.client.force_login(self.other_owner)

        self.client.post(reverse("portal-management"), {
            "action": "record_portal_payment",
            "invoice_id": str(self.cod_invoice.pk),
            "payment_date": self.today.isoformat(),
            "amount": "125.000",
            "reference": "",
            "note": "",
        })

        self.assertFalse(
            MushroomPayment.objects.filter(invoice=self.cod_invoice).exists()
        )

    def test_operator_role_cannot_record_portal_payment(self):
        from tenancy.models import Membership

        member = self.User.objects.create_user("staf", password="SecurePass123!")
        Membership.objects.create(
            user=member, tenant=self.tenant, role=Membership.Role.OPERATOR,
        )
        self.client.force_login(member)

        response = self.client.post(reverse("portal-management"), {
            "action": "record_portal_payment",
            "invoice_id": str(self.cod_invoice.pk),
            "payment_date": self.today.isoformat(),
            "amount": "125.000",
            "reference": "",
            "note": "",
        })

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            MushroomPayment.objects.filter(invoice=self.cod_invoice).exists()
        )


class PortalHistoryTests(PortalPaymentTestCase):
    """Histori transaksi portal hanya berisi tagihan pelanggan sendiri."""

    def test_history_lists_own_invoice(self):
        response = self.client.get(reverse("portal-history"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self._invoice.invoice_number)

    def test_history_hides_other_customer_invoice(self):
        other = self._other_portal_customer()
        other_link = TenantCustomer.objects.get(
            tenant=self.tenant, customer=other.customer,
        )
        other_invoice = self._purchase(
            quantity_kg=Decimal("1"), customer_link=other_link, user=other.user,
        )
        self.client.force_login(other.user)

        response = self.client.get(reverse("portal-history"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self._invoice.invoice_number)
        self.assertContains(response, other_invoice.invoice_number)

    def test_history_requires_approved_access(self):
        from tenancy.domain.portal.accounts import revoke_portal_access

        revoke_portal_access(
            tenant=self.tenant, access_id=self.access.pk, user=self.owner,
        )

        response = self.client.get(reverse("portal-history"))

        self.assertRedirects(response, reverse("portal-tenant-picker"))

    def test_history_shows_payment_status(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("portal-management"), {
            "action": "record_portal_payment",
            "invoice_id": str(self._invoice.pk),
            "payment_date": self.today.isoformat(),
            "amount": "300.000",
            "reference": "",
            "note": "",
        })
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-history"))

        self.assertContains(response, "Lunas")
