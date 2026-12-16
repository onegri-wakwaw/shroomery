"""Tes Portal Pelanggan: akun, persetujuan akses tenant, dan isolasi.

Angka dan aturan utama:

- satu akun global per pelanggan (Django ``User`` + profil ``Customer``);
- pelanggan memilih tenant sendiri, tetapi akses wajib disetujui tenant;
- akun portal tidak boleh masuk ke workspace staf, dan sebaliknya;
- setiap query tenant dibatasi tenant secara eksplisit.
"""

from django.contrib.auth import get_user_model
from django.urls import reverse

from .base import *  # noqa: F401,F403
from .base import _TenantApplicationTestCase

from tenancy.domain.portal.accounts import (
    approve_portal_access,
    portal_account_for_user,
    register_portal_account,
    request_tenant_access,
)
from tenancy.models import (
    Customer,
    Membership,
    Plan,
    PortalAccount,
    PortalTenantAccess,
    Subscription,
    TenantAuditLog,
    TenantCustomer,
)

PASSWORD = "SecurePass123!"


class PortalAccountTestCase(_TenantApplicationTestCase):
    """Fixture bersama: satu pelanggan portal dan paket Premium."""

    def setUp(self):
        super().setUp()
        self.premium = Plan.objects.get(code=Plan.Code.PREMIUM)
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.premium)
        Subscription.objects.filter(tenant=self.other_tenant).update(plan=self.premium)

    def _register(self, *, name="Pelanggan Portal", email="pelanggan@contoh.test"):
        response = self.client.post(reverse("portal-register"), {
            "name": name,
            "email": email,
            "phone": "08123456789",
            "password1": PASSWORD,
            "password2": PASSWORD,
        })
        return response


class PortalRegistrationTests(PortalAccountTestCase):
    """Pendaftaran akun pelanggan portal."""

    def test_registration_creates_account_customer_and_session(self):
        response = self._register()

        self.assertRedirects(response, reverse("portal-tenant-picker"))
        account = PortalAccount.objects.get()
        self.assertEqual(account.customer.name, "Pelanggan Portal")
        self.assertEqual(account.customer.email, "pelanggan@contoh.test")
        self.assertEqual(account.user.username, "pelanggan@contoh.test")
        self.assertTrue(account.user.check_password(PASSWORD))
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.user.pk)

    def test_registration_reuses_existing_customer_profile(self):
        customer = Customer.objects.create(
            name="Toko Jamur", email="pelanggan@contoh.test", phone="0812000000",
        )

        self._register(name="Toko Jamur")

        account = PortalAccount.objects.get()
        self.assertEqual(account.customer_id, customer.pk)
        self.assertEqual(Customer.objects.count(), 1)

    def test_registration_does_not_take_over_profile_with_other_name(self):
        """Email tanpa verifikasi tidak boleh mengambil alih profil orang lain."""
        customer = Customer.objects.create(
            name="Toko Asli", email="pelanggan@contoh.test", phone="0812000000",
        )

        self._register(name="Nama Lain", email="pelanggan@contoh.test")

        account = PortalAccount.objects.get()
        self.assertNotEqual(account.customer_id, customer.pk)
        self.assertEqual(account.customer.name, "Nama Lain")

    def test_registration_rejects_duplicate_email(self):
        self._register()
        self.client.logout()

        response = self._register()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(PortalAccount.objects.count(), 1)
        self.assertContains(response, "sudah terdaftar")

    def test_registration_rejects_weak_password(self):
        response = self.client.post(reverse("portal-register"), {
            "name": "Pelanggan Lemah",
            "email": "lemah@contoh.test",
            "password1": "1234",
            "password2": "1234",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PortalAccount.objects.exists())

    def test_registration_reuses_profile_of_existing_staff_customer(self):
        customer = Customer.objects.create(name="Toko Lama", email="lama@contoh.test")
        TenantCustomer.objects.create(
            tenant=self.tenant, customer=customer, is_buyer=True, is_active=True,
        )

        self._register(name="Toko Lama", email="lama@contoh.test")

        self.assertEqual(PortalAccount.objects.get().customer_id, customer.pk)


class PortalLoginTests(PortalAccountTestCase):
    """Pemisahan akun portal dan akun staf tenant."""

    def test_portal_login_rejects_staff_account(self):
        self.client.force_login(self.owner)
        self.client.logout()

        response = self.client.post(reverse("portal-login"), {
            "username": self.owner.username, "password": PASSWORD,
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "akun pengelola Miselium")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_staff_login_rejects_portal_only_account(self):
        account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )

        response = self.client.post(reverse("login"), {
            "username": account.user.username, "password": PASSWORD,
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Akun ini adalah akun Portal Pelanggan")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_portal_login_succeeds_for_portal_account(self):
        account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )

        response = self.client.post(reverse("portal-login"), {
            "username": account.user.username, "password": PASSWORD,
        })

        self.assertRedirects(response, reverse("portal-home"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.user.pk)

    def test_portal_user_cannot_open_workspace(self):
        account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )
        self.client.force_login(account.user)

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 403)

    def test_portal_user_cannot_open_tenant_management(self):
        account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )
        self.client.force_login(account.user)

        response = self.client.get(reverse("portal-management"))

        self.assertEqual(response.status_code, 403)

    def test_staff_user_is_redirected_from_portal_area(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("portal-home"))

        self.assertRedirects(response, reverse("dashboard"))


class PortalAccessRequestTests(PortalAccountTestCase):
    """Permintaan akses pelanggan dan persetujuan tenant."""

    def setUp(self):
        super().setUp()
        self.account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )
        self.client.force_login(self.account.user)

    def test_customer_requests_access_and_waits_for_approval(self):
        response = self.client.post(reverse("portal-tenant-picker"), {
            "tenant": self.tenant.slug, "note": "Pelanggan grosir",
        })

        self.assertRedirects(response, reverse("portal-tenant-picker"))
        access = PortalTenantAccess.objects.get()
        self.assertEqual(access.tenant_id, self.tenant.pk)
        self.assertEqual(access.customer_id, self.account.customer_id)
        self.assertEqual(access.status, PortalTenantAccess.Status.PENDING)
        self.assertEqual(access.note, "Pelanggan grosir")

    def test_request_rejects_unknown_tenant(self):
        response = self.client.post(reverse("portal-tenant-picker"), {
            "tenant": "tidak-ada", "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PortalTenantAccess.objects.exists())
        self.assertContains(response, "Tenant tidak ditemukan")

    def test_request_for_inactive_tenant_is_rejected(self):
        self.other_tenant.status = "suspended"
        self.other_tenant.save(update_fields=["status"])

        response = self.client.post(reverse("portal-tenant-picker"), {
            "tenant": self.other_tenant.slug, "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PortalTenantAccess.objects.exists())

    def test_customer_can_request_again_after_rejection(self):
        access = request_tenant_access(
            customer=self.account.customer, tenant_slug=self.tenant.slug,
        )
        access.status = PortalTenantAccess.Status.REJECTED
        access.save()

        self.client.post(reverse("portal-tenant-picker"), {
            "tenant": self.tenant.slug, "note": "Permintaan ulang",
        })

        access.refresh_from_db()
        self.assertEqual(access.status, PortalTenantAccess.Status.PENDING)
        self.assertEqual(access.note, "Permintaan ulang")

    def test_portal_home_lists_only_own_accesses(self):
        other_customer = Customer.objects.create(name="Pelanggan lain", email="lain@contoh.test")
        PortalTenantAccess.objects.create(
            tenant=self.tenant, customer=other_customer,
        )

        response = self.client.get(reverse("portal-home"))

        self.assertContains(response, "Pelanggan Portal")
        self.assertNotContains(response, "Pelanggan lain")

    def test_account_lookup_helper_returns_none_for_staff(self):
        self.assertIsNone(portal_account_for_user(self.owner))

    def test_portal_tenant_picker_hides_other_customers_access(self):
        """Isolasi dua lapis: pelanggan tidak melihat akses pelanggan lain."""
        other_customer = Customer.objects.create(name="Pelanggan lain", email="lain@contoh.test")
        PortalTenantAccess.objects.create(
            tenant=self.tenant, customer=other_customer,
        )

        response = self.client.get(reverse("portal-tenant-picker"))

        self.assertContains(response, "Pelanggan Portal")
        self.assertNotContains(response, "Pelanggan lain")


class PortalManagementTests(PortalAccountTestCase):
    """Halaman tenant untuk managing akses pelanggan portal."""

    def setUp(self):
        super().setUp()
        self.url = reverse("portal-management")
        self.customer = Customer.objects.create(
            name="Pelanggan Portal", email="pelanggan@contoh.test",
        )
        self.access = PortalTenantAccess.objects.create(
            tenant=self.tenant, customer=self.customer, note="Minta akses",
        )

    def test_management_page_requires_portal_feature(self):
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.basic)
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_management_page_lists_pending_request(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Pelanggan Portal")
        self.assertContains(response, "Minta akses")

    def test_approve_creates_active_customer_link(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "approve", "access_id": str(self.access.pk), "note": "Selamat datang",
        })

        self.assertRedirects(response, self.url)
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.APPROVED)
        self.assertEqual(self.access.decided_by_id, self.owner.pk)
        link = TenantCustomer.objects.get(tenant=self.tenant, customer=self.customer)
        self.assertTrue(link.is_buyer)
        self.assertTrue(link.is_active)

    def test_access_decision_is_recorded_in_audit_trail(self):
        """Keputusan akses portal tercatat di TenantAuditLog tenant ini."""
        self.client.force_login(self.owner)

        self.client.post(self.url, {
            "action": "approve", "access_id": str(self.access.pk), "note": "",
        })

        log = TenantAuditLog.objects.filter(
            tenant_key=self.tenant.pk,
            object_type="tenancy.portaltenantaccess",
            object_id=str(self.access.pk),
        ).latest("created_at")
        self.assertEqual(log.actor_key, self.owner.pk)
        self.assertEqual(log.source, TenantAuditLog.Source.WEB)

    def test_reject_marks_request_as_rejected(self):
        self.client.force_login(self.owner)

        self.client.post(self.url, {
            "action": "reject", "access_id": str(self.access.pk), "note": "Belum siap",
        })

        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.REJECTED)
        self.assertEqual(self.access.note, "Belum siap")
        self.assertFalse(TenantCustomer.objects.filter(customer=self.customer).exists())

    def test_revoke_and_restore_access(self):
        approve_portal_access(
            tenant=self.tenant, access_id=self.access.pk, user=self.owner,
        )
        self.client.force_login(self.owner)

        self.client.post(self.url, {
            "action": "revoke", "access_id": str(self.access.pk), "note": "Nonaktif",
        })
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.REVOKED)

        self.client.post(self.url, {
            "action": "restore", "access_id": str(self.access.pk), "note": "",
        })
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.APPROVED)

    def test_reject_is_only_allowed_for_pending_request(self):
        """Akses aktif tidak bisa ditolak lewat aksi tolak."""
        approve_portal_access(
            tenant=self.tenant, access_id=self.access.pk, user=self.owner,
        )
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "reject", "access_id": str(self.access.pk), "note": "",
        }, follow=True)

        self.assertContains(response, "tidak dapat diubah")
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.APPROVED)

    def test_restore_is_only_allowed_for_inactive_access(self):
        """Permintaan yang masih menunggu tidak bisa diaktifkan langsung."""
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "restore", "access_id": str(self.access.pk), "note": "",
        }, follow=True)

        self.assertContains(response, "tidak dapat diubah")
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.PENDING)

    def test_other_tenant_cannot_approve_access(self):
        self.client.force_login(self.other_owner)

        response = self.client.post(self.url, {
            "action": "approve", "access_id": str(self.access.pk), "note": "",
        })

        self.assertRedirects(response, self.url)
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.PENDING)

    def test_other_tenant_does_not_see_request(self):
        self.client.force_login(self.other_owner)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Pelanggan Portal")

    def test_operator_role_cannot_decide_access(self):
        operator = get_user_model().objects.create_user("operator", password=PASSWORD)
        Membership.objects.create(
            user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR,
        )
        self.client.force_login(operator)

        response = self.client.post(self.url, {
            "action": "approve", "access_id": str(self.access.pk), "note": "",
        })

        self.assertEqual(response.status_code, 403)
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.PENDING)

    def test_unknown_action_is_rejected(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.url, {
            "action": "hapus", "access_id": str(self.access.pk), "note": "",
        }, follow=True)

        self.assertContains(response, "Aksi Portal Pelanggan tidak dikenal")
        self.access.refresh_from_db()
        self.assertEqual(self.access.status, PortalTenantAccess.Status.PENDING)

    def test_sidebar_shows_portal_menu_for_premium_tenant(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("dashboard"))

        self.assertContains(response, reverse("portal-management"))

    def test_sidebar_hides_portal_menu_without_feature(self):
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.basic)
        self.client.force_login(self.owner)

        response = self.client.get(reverse("dashboard"))

        self.assertNotContains(response, reverse("portal-management"))

    def test_plan_change_refreshes_sidebar_menu(self):
        """Menu Portal Pelanggan muncul tepat setelah paket tenant diubah."""
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.basic)
        self.client.force_login(self.owner)
        self.client.get(reverse("dashboard"))
        self.client.logout()

        self.client.force_login(self.platform)
        self.client.post(reverse("subscription-update", args=[self.tenant.pk]), {
            "plan": self.premium.pk, "subscription_status": Subscription.Status.ACTIVE,
        })
        self.client.logout()

        self.client.force_login(self.owner)
        response = self.client.get(reverse("dashboard"))

        self.assertContains(response, reverse("portal-management"))
