"""Regresi domain multi-tenant yang direkonstruksi dari kontrak aplikasi."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from ..models import (
    Feature, Material, MaterialBalance, MaterialMovement, MaterialPhase,
    MaterialUse, Membership, Plan, Subscription, Tenant, TenantAuditLog,
    TenantFeatureAddon, TenantPurgeLog, UnitOfMeasure,
)
from finance.models import Account
from core.angka import parse_angka

from ..forms.angka import AngkaDecimalField, AngkaInput
from ..view_modules.common import DEFAULT_UNITS
from ..domain.inventory.material_purchases import allocate_extra_cost, create_purchase_draft, receive_purchase


class AngkaInputRegressionTests(TestCase):
    def test_preview_parser_matches_server_for_decimal_dot_and_comma(self):
        from pathlib import Path

        source = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        parser = source.split("window.Angka={", 1)[1].split("multiplyRounded(left,right)", 1)[0]
        self.assertIn("canonical=text", parser)
        self.assertIn("replace(',','.')", parser)
        self.assertIn("?canonical:null", parser)
        self.assertIn("window.Angka.multiplyRounded(row.quantity,material.unit_cost)", source)

    def test_parser_accepts_decimal_point_or_comma_with_indonesian_thousands(self):
        cases = [
            ("1.234.567,89", Decimal("1234567.89")),
            ("1.234", Decimal("1234")),
            ("0.5", Decimal("0.5")),
            ("0,5", Decimal("0.5")),
            (".5", Decimal("0.5")),
            (",5", Decimal("0.5")),
            ("-0.5", Decimal("-0.5")),
            ("-1.500", Decimal("-1500")),
            # Indonesian format: koma untuk desimal
            ("12,5", Decimal("12.5")),
            ("1234,5", Decimal("1234.5")),
            ("3,5", Decimal("3.5")),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(parse_angka(raw), expected)
        # Format ambigu yang DITOLAK: titik bukan ribuan 3-digit, bukan awalan nol
        for invalid in ("1.23.456", "1,234.5", "1e3", "12.34.56", "12.5", "1234.5"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_angka(invalid)

    def test_purchase_amount_fields_share_decimal_point_and_comma_parser(self):
        field = AngkaDecimalField(max_digits=12, decimal_places=4, widget=AngkaInput(preset="qty"))
        self.assertEqual(field.clean("1.234,5"), Decimal("1234.5000"))
        self.assertEqual(field.clean("0.5"), Decimal("0.5000"))
        self.assertEqual(field.clean("0,5"), Decimal("0.5000"))
        self.assertEqual(field.widget.attrs["data-angka"], "qty")


class TenantRegressionTests(TestCase):
    def setUp(self):
        call_command("seed_catalog", verbosity=0)
        user_model = get_user_model()
        self.owner = user_model.objects.create_user("regression-owner", password="SecurePass123!")
        self.other_owner = user_model.objects.create_user("regression-other", password="SecurePass123!")
        self.operator = user_model.objects.create_user("regression-operator", password="SecurePass123!")
        self.viewer = user_model.objects.create_user("regression-viewer", password="SecurePass123!")
        self.platform = user_model.objects.create_superuser("regression-platform", "platform-regression@example.test", "SecurePass123!")
        self.tenant = Tenant.objects.create(name="Tenant Regresi", slug="tenant-regresi", status=Tenant.Status.ACTIVE)
        self.other_tenant = Tenant.objects.create(name="Tenant Tetangga", slug="tenant-tetangga", status=Tenant.Status.ACTIVE)
        self.owner_membership = Membership.objects.create(user=self.owner, tenant=self.tenant, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.other_owner, tenant=self.other_tenant, role=Membership.Role.OWNER)
        Membership.objects.create(user=self.operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        Membership.objects.create(user=self.viewer, tenant=self.tenant, role=Membership.Role.VIEWER)
        self.basic = Plan.objects.get(code=Plan.Code.BASIC)
        self.pro = Plan.objects.get(code=Plan.Code.PRO)
        Subscription.objects.create(tenant=self.tenant, plan=self.basic, status=Subscription.Status.ACTIVE)
        Subscription.objects.create(tenant=self.other_tenant, plan=self.basic, status=Subscription.Status.ACTIVE)
        self.unit = UnitOfMeasure.objects.create(tenant=self.tenant, code="kg", name="Kilogram")
        self.other_unit = UnitOfMeasure.objects.create(tenant=self.other_tenant, code="kg", name="Kilogram")
        self.material = Material.objects.create(tenant=self.tenant, name="Dedak regresi", unit=self.unit)
        self.other_material = Material.objects.create(tenant=self.other_tenant, name="Dedak tetangga", unit=self.other_unit)
        MaterialBalance.objects.create(material=self.material, on_hand=Decimal("4"), average_unit_cost=Decimal("1250"), inventory_value=Decimal("5000"))
        MaterialBalance.objects.create(material=self.other_material, on_hand=Decimal("9"), average_unit_cost=Decimal("2100"), inventory_value=Decimal("18900"))

    def test_purchase_extra_cost_allocation_and_receipt_are_atomic_and_idempotence_guarded(self):
        allocation = allocate_extra_cost([
            {"quantity": Decimal("10"), "unit_cost": Decimal("100")},
            {"quantity": Decimal("5"), "unit_cost": Decimal("200")},
        ], Decimal("300"))
        self.assertEqual([line["extra_cost"] for line in allocation], [Decimal("150.00000000")] * 2)
        self.assertEqual([line["effective_unit_cost"] for line in allocation], [Decimal("115.00000000"), Decimal("230.00000000")])
        purchase = create_purchase_draft(
            tenant=self.tenant, user=self.owner, purchase_date=timezone.localdate(),
            supplier=None, payment_type="cash", extra_cost=Decimal("300"), note="",
            line_data=[
                {"material": self.material, "quantity": Decimal("10"), "unit_cost": Decimal("100")},
                {"material": self.material, "quantity": Decimal("5"), "unit_cost": Decimal("200")},
            ],
        )
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("4"))
        self.assertIsNone(purchase.received_date)
        self.assertFalse(MaterialMovement.objects.filter(material=self.material).exists())
        receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("19"))
        self.assertEqual(self.material.balance.inventory_value, Decimal("7300.00000000"))
        self.assertEqual(self.material.balance.average_unit_cost, Decimal("384.21052632"))
        self.assertEqual(MaterialMovement.objects.filter(material=self.material, kind=MaterialMovement.Kind.PURCHASE).count(), 2)
        purchase.refresh_from_db()
        self.assertEqual(purchase.received_date, timezone.localdate())
        with self.assertRaises(ValueError):
            receive_purchase(tenant=self.tenant, purchase_id=purchase.pk, user=self.owner)

    def test_purchase_rejects_cross_tenant_materials(self):
        with self.assertRaises(ValueError):
            create_purchase_draft(
                tenant=self.tenant, user=self.owner, purchase_date=timezone.localdate(),
                supplier=None, payment_type="cash", extra_cost=Decimal("0"), note="",
                line_data=[{"material": self.other_material, "quantity": Decimal("1"), "unit_cost": Decimal("1")}],
            )

    def test_purchase_views_are_tenant_scoped_and_operator_cannot_create(self):
        self.client.force_login(self.owner)
        page = self.client.get("/stock/materials/purchases/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Pembelian Bahan")
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get("/stock/materials/purchases/").status_code, 200)
        operator = get_user_model().objects.create_user("purchase-operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)
        self.assertEqual(self.client.post("/stock/materials/purchases/new/", {}).status_code, 403)

    def test_purchase_form_validation_keeps_modal_open_and_draft_does_not_change_stock(self):
        self.client.force_login(self.owner)
        invalid = self.client.post("/stock/materials/purchases/new/", {
            "purchase_date": timezone.localdate().isoformat(), "payment_type": "cash",
            "lines-0-material": str(self.material.pk), "lines-0-quantity": "1,5", "lines-0-unit_cost": "",
        })
        self.assertEqual(invalid.status_code, 200)
        self.assertTrue(invalid.context["purchase_modal_open"])
        self.assertContains(invalid, "Baris 1: Lengkapi material, jumlah, dan harga, atau kosongkan baris ini.")
        self.assertEqual(self.tenant.material_purchases.count(), 0)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("4"))

        empty = self.client.post("/stock/materials/purchases/new/", {
            "purchase_date": timezone.localdate().isoformat(), "payment_type": "cash",
        })
        self.assertEqual(empty.status_code, 200)
        self.assertContains(empty, "Tambahkan minimal satu baris material dalam pembelian.")

        response = self.client.post("/stock/materials/purchases/new/", {
            "purchase_date": "2026-11-20", "payment_type": "cash",
            "extra_cost": "0", "lines-0-material": str(self.material.pk),
            "lines-0-quantity": "1,5", "lines-0-unit_cost": "1.000",
        })
        self.assertEqual(response.status_code, 302)
        purchase = self.tenant.material_purchases.get()
        self.assertEqual(purchase.reference, f"PB-20261120-{purchase.pk:06d}")
        self.assertEqual(purchase.purchase_date.isoformat(), "2026-11-20")
        self.assertFalse(MaterialMovement.objects.filter(material=self.material).exists())
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("4"))

    def test_purchase_form_accepts_more_than_five_lines_and_enforces_server_limit(self):
        self.client.force_login(self.owner)
        data = {"purchase_date": "2026-11-20", "payment_type": "cash", "extra_cost": "0"}
        for index in range(6):
            data.update({
                f"lines-{index}-material": str(self.material.pk),
                f"lines-{index}-quantity": "1",
                f"lines-{index}-unit_cost": "1.000",
            })
        response = self.client.post("/stock/materials/purchases/new/", data)
        self.assertEqual(response.status_code, 302)
        purchase = self.tenant.material_purchases.get()
        self.assertEqual(purchase.reference, f"PB-20261120-{purchase.pk:06d}")
        self.assertEqual(purchase.lines.count(), 6)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("4"))

        overflow = {"purchase_date": "2026-11-20", "payment_type": "cash", "extra_cost": "0"}
        for index in range(21):
            overflow.update({
                f"lines-{index}-material": str(self.material.pk),
                f"lines-{index}-quantity": "1",
                f"lines-{index}-unit_cost": "1",
            })
        response = self.client.post("/stock/materials/purchases/new/", overflow)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "maksimal memiliki 20 baris")
        self.assertEqual(self.tenant.material_purchases.count(), 1)

    def test_other_tenant_cannot_receive_purchase_or_change_its_stock(self):
        purchase = create_purchase_draft(
            tenant=self.tenant, user=self.owner, purchase_date=timezone.localdate(),
            supplier=None, payment_type="cash", extra_cost=Decimal("0"), note="",
            line_data=[{"material": self.material, "quantity": Decimal("1"), "unit_cost": Decimal("100")}],
        )
        self.client.force_login(self.other_owner)
        page = self.client.get("/stock/materials/purchases/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "PO-PRIVATE")
        response = self.client.post(f"/stock/materials/purchases/{purchase.pk}/receive/")
        self.assertEqual(response.status_code, 302)
        purchase.refresh_from_db()
        self.assertEqual(purchase.status, "draft")
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("4"))
        self.assertFalse(MaterialMovement.objects.filter(purchase_line__purchase=purchase).exists())

    def test_catalog_seed_is_idempotent_and_has_three_plans(self):
        feature_count = Feature.objects.count()
        plan_count = Plan.objects.count()
        call_command("seed_catalog", verbosity=0)
        self.assertEqual(Feature.objects.count(), feature_count)
        self.assertEqual(Plan.objects.count(), plan_count)
        self.assertEqual(set(Plan.objects.values_list("code", flat=True)), {"basic", "pro", "premium"})

    def test_basic_and_pro_entitlements_are_resolved_from_plan(self):
        from ..services import feature_enabled
        self.assertTrue(feature_enabled(self.tenant, "stock-material"))
        self.assertFalse(feature_enabled(self.tenant, "customer"))
        self.tenant.subscriptions.update(plan=self.pro)
        self.assertTrue(feature_enabled(self.tenant, "customer"))
        self.assertTrue(feature_enabled(self.tenant, "seed-production"))

    def test_addon_grant_expires_and_can_enable_non_plan_feature(self):
        from datetime import timedelta
        from django.utils import timezone
        from ..services import feature_enabled
        feature = Feature.objects.get(code="customer")
        grant = TenantFeatureAddon.objects.create(
            tenant=self.tenant, feature=feature, is_enabled=True,
            starts_at=timezone.now() - timedelta(minutes=1),
            ends_at=timezone.now() + timedelta(minutes=1),
        )
        self.assertTrue(feature_enabled(self.tenant, "customer"))
        grant.ends_at = timezone.now() - timedelta(seconds=1)
        grant.save(update_fields=["ends_at"])
        self.assertFalse(feature_enabled(self.tenant, "customer"))

    def test_unknown_or_inactive_feature_is_not_enabled(self):
        from ..services import feature_enabled
        self.assertFalse(feature_enabled(self.tenant, "does-not-exist"))
        Feature.objects.filter(code="stock-material").update(is_active=False)
        self.assertFalse(feature_enabled(self.tenant, "stock-material"))

    def test_tenant_view_cannot_read_another_tenants_materials(self):
        self.client.force_login(self.owner)
        self.client.session["tenant_id"] = self.tenant.pk
        self.client.session.save()
        response = self.client.get("/stock/materials/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.material.name)
        self.assertNotContains(response, self.other_material.name)

    def test_user_without_membership_cannot_open_tenant_stock_pages(self):
        outsider = get_user_model().objects.create_user("regression-outsider", password="SecurePass123!")
        self.client.force_login(outsider)
        response = self.client.get("/stock/materials/")
        self.assertEqual(response.status_code, 403)

    def test_only_manager_roles_can_post_stock_adjustments(self):
        self.client.force_login(self.operator)
        response = self.client.post("/stock/materials/movement/", {
            "material": self.material.pk, "kind": "purchase", "quantity_delta": "1", "unit_cost": "1000",
        })
        self.assertEqual(response.status_code, 403)
        self.client.force_login(self.viewer)
        response = self.client.post("/stock/materials/movement/", {
            "material": self.material.pk, "kind": "purchase", "quantity_delta": "1", "unit_cost": "1000",
        })
        self.assertEqual(response.status_code, 403)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("4"))

    def test_material_lookup_and_edit_are_tenant_scoped(self):
        self.client.force_login(self.owner)
        response = self.client.get(f"/stock/materials/{self.other_material.pk}/edit/")
        self.assertEqual(response.status_code, 404)

    def test_customer_module_requires_entitlement(self):
        self.client.force_login(self.owner)
        response = self.client.get("/customers/")
        self.assertEqual(response.status_code, 403)
        self.tenant.subscriptions.update(plan=self.pro)
        response = self.client.get("/customers/")
        self.assertEqual(response.status_code, 200)

    def test_platform_admin_is_not_available_to_regular_tenant_user(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get("/platform/tenants/").status_code, 302)
        self.client.force_login(self.platform)
        self.assertEqual(self.client.get("/platform/tenants/").status_code, 200)

    def test_platform_admin_pages_render_forms_as_modals(self):
        self.client.force_login(self.platform)
        cases = [
            ("/platform/features/", f'feature-edit-modal-{Feature.objects.get(code="dashboard").pk}'),
            ("/platform/plans/", f'plan-edit-modal-{self.basic.pk}'),
            ("/platform/tenants/", f'tenant-edit-modal-{self.tenant.pk}'),
        ]
        for url, dialog_id in cases:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'id="{dialog_id}"')
                self.assertContains(response, f'data-modal-open="{dialog_id}"')

    def test_plan_form_groups_features_by_module(self):
        from ..forms import PlanForm

        groups = PlanForm().grouped_features()
        production = next(group for group in groups if group["module"].code == "production-baglog")
        codes = [item["feature"].code for item in production["features"]]
        self.assertEqual(codes[0], "production-baglog")
        self.assertIn("mixing", codes)
        self.assertIn("inoculation", codes)

        self.client.force_login(self.platform)
        response = self.client.get("/platform/plans/")
        self.assertContains(response, "Modul dan subfitur")
        self.assertContains(response, "Produksi Baglog")
        self.assertContains(response, f'id="plan-edit-modal-{self.basic.pk}"')

    def test_invalid_platform_feature_form_reopens_modal_with_tooltip(self):
        self.client.force_login(self.platform)
        response = self.client.post("/platform/features/new/", {
            "code": "", "name": "", "sort_order": "0",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-open-on-load="true"')
        self.assertContains(response, 'class="field-error-tooltip" role="alert"')

    def test_platform_modal_forms_save_from_list_routes(self):
        self.client.force_login(self.platform)
        dashboard = Feature.objects.get(code="dashboard")
        mixing = Feature.objects.get(code="mixing")

        feature_response = self.client.post("/platform/features/new/", {
            "code": "promo-feature", "name": "Fitur Promo", "description": "",
            "sort_order": "95", "is_active": "on",
        })
        self.assertRedirects(feature_response, "/platform/features/")
        self.assertTrue(Feature.objects.filter(code="promo-feature").exists())

        plan_response = self.client.post("/platform/plans/new/", {
            "code": "promo-plan", "name": "Promo Plan", "description": "Paket uji",
            "monthly_price": "100000", "yearly_price": "1000000",
            "max_users": "3", "sort_order": "99", "is_active": "on",
            "features": [str(dashboard.pk), str(mixing.pk)],
        })
        self.assertRedirects(plan_response, "/platform/plans/")
        plan = Plan.objects.get(code="promo-plan")
        self.assertEqual(set(plan.features.values_list("code", flat=True)), {"dashboard", "mixing"})

        tenant_response = self.client.post(f"/platform/tenants/{self.tenant.pk}/edit/", {
            "name": "Kebun Satu Baru", "slug": self.tenant.slug,
            "email": "kebun@example.test", "phone": "08123", "address": "Alamat baru",
        })
        self.assertRedirects(tenant_response, "/platform/tenants/")
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.name, "Kebun Satu Baru")

    def test_old_platform_form_pages_redirect_to_their_lists(self):
        self.client.force_login(self.platform)
        self.assertRedirects(self.client.get("/platform/features/new/"), "/platform/features/")
        self.assertRedirects(self.client.get("/platform/plans/new/"), "/platform/plans/")
        self.assertRedirects(
            self.client.get(f"/platform/tenants/{self.tenant.pk}/edit/"), "/platform/tenants/",
        )

    def test_platform_admin_can_open_review_modal_for_pending_tenant(self):
        pending = Tenant.objects.create(
            name="Menunggu Tinjauan", slug="menunggu-tinjauan", status=Tenant.Status.PENDING,
        )
        self.client.force_login(self.platform)
        response = self.client.get("/platform/tenants/")
        self.assertContains(response, f'id="tenant-review-modal-{pending.pk}"')
        self.assertContains(response, f'data-modal-open="tenant-review-modal-{pending.pk}"')
        self.assertContains(response, "Arsipkan")
        self.assertContains(response, "mp-form-dialog__scroll-body")
        self.assertContains(response, "data-modal-footer")
        self.assertNotContains(response, f'id="subscription-modal-{pending.pk}"')

    def test_registration_creates_pending_tenant_owner_and_tenant_basics(self):
        response = self.client.post("/register/", {
            "tenant_name": "Kebun Baru Regresi", "tenant_slug": "kebun-baru-regresi",
            "username": "new-regression-owner", "email": "new-regression@example.test",
            "password1": "SecurePass123!", "password2": "SecurePass123!",
            "phone": "", "address": "",
        })
        self.assertEqual(response.status_code, 302)
        tenant = Tenant.objects.get(slug="kebun-baru-regresi")
        user = get_user_model().objects.get(username="new-regression-owner")
        self.assertEqual(tenant.status, Tenant.Status.PENDING)
        self.assertTrue(Membership.objects.filter(user=user, tenant=tenant, role=Membership.Role.OWNER, is_active=True).exists())
        self.assertEqual(
            list(tenant.units.order_by("id").values_list("code", flat=True)),
            [code for code, _ in DEFAULT_UNITS],
        )
        self.assertIn("Kg", tenant.units.values_list("code", flat=True))
        self.assertIn("Botol", tenant.units.values_list("code", flat=True))
        self.assertIn("Roll", tenant.units.values_list("code", flat=True))
        self.assertFalse(tenant.units.filter(code__in=["g", "ml", "baglog"]).exists())
        self.assertTrue(tenant.material_uses.exists())
        self.assertTrue(tenant.material_phases.exists())

    def test_registration_rejects_duplicate_slug_and_email(self):
        get_user_model().objects.create_user("existing-registration", email="exists@example.test", password="SecurePass123!")
        response = self.client.post("/register/", {
            "tenant_name": "Nama lain", "tenant_slug": self.tenant.slug,
            "username": "another-registration", "email": "exists@example.test",
            "password1": "SecurePass123!", "password2": "SecurePass123!",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="field-error-tooltip" role="alert"')
        self.assertNotContains(response, 'class="errorlist"')
        self.assertFalse(Tenant.objects.filter(name="Nama lain").exists())

    def test_staff_approval_assigns_plan_and_activates_tenant(self):
        pending = Tenant.objects.create(name="Pending", slug="pending-regression", status=Tenant.Status.PENDING)
        response = self.client.post(f"/platform/tenants/{pending.pk}/review/", {
            "status": Tenant.Status.ACTIVE, "plan": self.basic.pk, "review_note": "Disetujui",
        })
        self.assertEqual(response.status_code, 302)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Tenant.Status.PENDING)
        self.client.force_login(self.platform)
        response = self.client.post(f"/platform/tenants/{pending.pk}/review/", {
            "status": Tenant.Status.ACTIVE, "plan": self.pro.pk, "review_note": "Disetujui",
        })
        self.assertEqual(response.status_code, 302)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Tenant.Status.ACTIVE)
        self.assertEqual(pending.current_subscription.plan, self.pro)

    @override_settings(REGISTRATION_EMAIL_VERIFICATION_REQUIRED=True)
    def test_tenant_cannot_be_approved_before_owner_email_is_verified(self):
        pending = Tenant.objects.create(name="Belum Verifikasi", slug="belum-verifikasi", status=Tenant.Status.PENDING)
        Membership.objects.create(user=self.owner, tenant=pending, role=Membership.Role.OWNER)
        self.client.force_login(self.platform)
        response = self.client.post(f"/platform/tenants/{pending.pk}/review/", {
            "status": Tenant.Status.ACTIVE, "plan": self.basic.pk, "review_note": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Email pemilik belum diverifikasi")
        self.assertContains(response, 'data-open-on-load="true"')
        pending.refresh_from_db()
        self.assertEqual(pending.status, Tenant.Status.PENDING)
        self.assertFalse(pending.subscriptions.exists())

    def test_superuser_is_not_added_as_tenant_member_and_api_requires_membership(self):
        token, _ = Token.objects.get_or_create(user=self.platform)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}", HTTP_X_TENANT_ID=str(self.tenant.pk))
        response = api.get("/api/tenant/")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Membership.objects.filter(user=self.platform, tenant=self.tenant).exists())

    def test_login_required_for_stock_page_and_api_token_endpoint(self):
        self.assertEqual(self.client.get("/stock/materials/").status_code, 302)
        response = self.client.post("/api/auth/token/", {"username": self.owner.username, "password": "SecurePass123!"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("token", response.json())


    def test_tenant_can_be_archived_without_false_validation_error(self):
        self.client.force_login(self.platform)
        tenant = Tenant.objects.create(name="Tenant Arsip", slug="tenant-arsip", status=Tenant.Status.ACTIVE)
        Subscription.objects.create(tenant=tenant, plan=self.basic, status=Subscription.Status.ACTIVE)
        response = self.client.post(
            f"/platform/tenants/{tenant.pk}/review/",
            {"status": Tenant.Status.ARCHIVED, "plan": self.basic.pk, "review_note": "Berhenti berlangganan"},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        tenant.refresh_from_db()
        self.assertEqual(tenant.status, Tenant.Status.ARCHIVED)
        self.assertContains(response, "diperbarui: Arsip")
        self.assertNotContains(response, "Keputusan tidak valid")

    def test_review_rejects_active_without_plan_and_reopens_modal(self):
        self.client.force_login(self.platform)
        pending = Tenant.objects.create(name="Pending Tanpa Paket", slug="pending-tanpa-paket", status=Tenant.Status.PENDING)
        response = self.client.post(f"/platform/tenants/{pending.pk}/review/", {
            "status": Tenant.Status.ACTIVE, "review_note": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-open-on-load="true"')
        self.assertContains(response, "Pilih paket saat menyetujui tenant.")
        pending.refresh_from_db()
        self.assertEqual(pending.status, Tenant.Status.PENDING)

    def test_reactivating_archived_tenant_repairs_stale_subscription(self):
        self.client.force_login(self.platform)
        archived = Tenant.objects.create(name="Arsip Lama", slug="arsip-lama", status=Tenant.Status.ARCHIVED)
        Subscription.objects.create(tenant=archived, plan=self.basic, status=Subscription.Status.CANCELLED)
        response = self.client.post(f"/platform/tenants/{archived.pk}/review/", {
            "status": Tenant.Status.ACTIVE, "plan": self.pro.pk, "review_note": "Aktif kembali",
        })
        self.assertEqual(response.status_code, 302)
        archived.refresh_from_db()
        self.assertEqual(archived.status, Tenant.Status.ACTIVE)
        self.assertIsNotNone(archived.current_subscription)
        self.assertEqual(archived.current_subscription.plan, self.pro)
        self.assertEqual(archived.current_subscription.status, Subscription.Status.TRIALING)

    def test_dashboard_stays_up_when_active_tenant_has_no_subscription(self):
        Subscription.objects.filter(tenant=self.tenant).delete()
        self.client.force_login(self.owner)
        response = self.client.get("/workspace/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Belum berlangganan")
    def test_purge_requires_archive_and_exact_name(self):
        self.client.force_login(self.platform)
        active = Tenant.objects.create(name="Tenant Aktif Hapus", slug="tenant-aktif-hapus", status=Tenant.Status.ACTIVE)
        blocked = self.client.post(f"/platform/tenants/{active.pk}/purge/", {"confirm_name": active.name}, follow=True)
        self.assertContains(blocked, "Arsipkan tenant terlebih dahulu")
        self.assertTrue(Tenant.objects.filter(pk=active.pk).exists())

        active.status = Tenant.Status.ARCHIVED
        active.save(update_fields=["status"])
        wrong = self.client.post(f"/platform/tenants/{active.pk}/purge/", {"confirm_name": "salah"})
        self.assertEqual(wrong.status_code, 200)
        self.assertContains(wrong, 'data-open-on-load="true"')
        self.assertContains(wrong, "Nama tenant tidak cocok")
        self.assertTrue(Tenant.objects.filter(pk=active.pk).exists())
        self.assertFalse(TenantPurgeLog.objects.filter(tenant_id=active.pk).exists())

    def test_purge_deletes_tenant_data_and_keeps_minimal_audit_log(self):
        self.client.force_login(self.platform)
        archived = Tenant.objects.create(name="Tenant Dibuang", slug="tenant-dibuang", status=Tenant.Status.ARCHIVED)
        Membership.objects.create(user=self.other_owner, tenant=archived, role=Membership.Role.OWNER)
        unit = UnitOfMeasure.objects.create(tenant=archived, code="Kg", name="Kilogram")
        material = Material.objects.create(tenant=archived, name="Bahan dibuang", unit=unit)
        MaterialBalance.objects.create(material=material, on_hand=Decimal("3"), average_unit_cost=Decimal("1000"), inventory_value=Decimal("3000"))
        parent_account = Account.objects.create(
            tenant=archived, code="1000", name="Kas", account_type=Account.Type.ASSET,
            normal_balance=Account.NormalBalance.DEBIT, report_group=Account.ReportGroup.CURRENT_ASSET,
        )
        child_account = Account.objects.create(
            tenant=archived, code="1001", name="Kas kecil", account_type=Account.Type.ASSET,
            normal_balance=Account.NormalBalance.DEBIT, report_group=Account.ReportGroup.CURRENT_ASSET,
            parent=parent_account,
        )
        page = self.client.get(f"/platform/tenants/?status=archived")
        self.assertContains(page, f"tenant-purge-modal-{archived.pk}")
        self.assertContains(page, f"/platform/tenants/{archived.pk}/export/")
        # Peringatan statis bukan error validasi; role="alert" akan diubah
        # app.js menjadi tooltip absolut dan menimpa blok ekspor di bawahnya.
        self.assertContains(page, 'role="note"')
        exported = self.client.get(f"/platform/tenants/{archived.pk}/export/")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("attachment", exported["Content-Disposition"])
        self.assertEqual(exported.json()["tenant"]["slug"], "tenant-dibuang")
        self.assertGreaterEqual(exported.json()["counts"]["tenancy.material"], 1)
        self.assertGreaterEqual(len(exported.json()["objects"]), 4)

        response = self.client.post(f"/platform/tenants/{archived.pk}/purge/", {"confirm_name": archived.name}, follow=True)
        self.assertContains(response, "dihapus permanen")
        self.assertFalse(Tenant.objects.filter(pk=archived.pk).exists())
        self.assertFalse(Material.objects.filter(pk=material.pk).exists())
        self.assertFalse(UnitOfMeasure.objects.filter(pk=unit.pk).exists())
        self.assertFalse(Membership.objects.filter(tenant_id=archived.pk).exists())
        self.assertFalse(Account.objects.filter(pk__in=[parent_account.pk, child_account.pk]).exists())
        log = TenantPurgeLog.objects.get(tenant_id=archived.pk)
        self.assertEqual(log.tenant_name, "Tenant Dibuang")
        self.assertEqual(log.purged_by, self.platform)
        self.assertEqual(log.summary["tenancy.material"], 1)
        self.assertTrue(Tenant.objects.filter(pk=self.tenant.pk).exists())

    def test_purge_deletes_orphaned_account_but_keeps_platform_staff(self):
        self.client.force_login(self.platform)
        archived = Tenant.objects.create(name="Tenant Akun Lama", slug="tenant-akun-lama", status=Tenant.Status.ARCHIVED)
        orphan = get_user_model().objects.create_user(
            "pemilik-lama", email="pemilik-lama@example.test", password="SecurePass123!",
        )
        Membership.objects.create(user=orphan, tenant=archived, role=Membership.Role.OWNER)
        staff = get_user_model().objects.create_user(
            "staf-lama", password="SecurePass123!", is_staff=True,
        )
        Membership.objects.create(user=staff, tenant=archived, role=Membership.Role.ADMIN)

        response = self.client.post(f"/platform/tenants/{archived.pk}/purge/", {"confirm_name": archived.name}, follow=True)
        self.assertContains(response, "dihapus permanen")
        self.assertFalse(get_user_model().objects.filter(pk=orphan.pk).exists())
        self.assertTrue(get_user_model().objects.filter(pk=staff.pk).exists())

        self.client.logout()
        registration = self.client.post("/register/", {
            "tenant_name": "Kebun Baru Lagi", "tenant_slug": "kebun-baru-lagi",
            "username": "pemilik-lama", "email": "pemilik-lama@example.test",
            "password1": "SecurePass123!", "password2": "SecurePass123!",
            "phone": "", "address": "",
        })
        self.assertEqual(registration.status_code, 302)
        self.assertTrue(Tenant.objects.filter(slug="kebun-baru-lagi").exists())
        self.assertTrue(get_user_model().objects.filter(username="pemilik-lama").exists())

    def test_purge_keeps_account_with_another_tenant(self):
        self.client.force_login(self.platform)
        archived = Tenant.objects.create(name="Tenant Bercabang", slug="tenant-bercabang", status=Tenant.Status.ARCHIVED)
        Membership.objects.create(user=self.other_owner, tenant=archived, role=Membership.Role.OWNER)
        response = self.client.post(f"/platform/tenants/{archived.pk}/purge/", {"confirm_name": archived.name}, follow=True)
        self.assertContains(response, "dihapus permanen")
        self.assertTrue(get_user_model().objects.filter(pk=self.other_owner.pk).exists())
        self.assertTrue(Membership.objects.filter(user=self.other_owner, tenant=self.other_tenant).exists())

    def test_purge_view_requires_superuser_and_post(self):
        archived = Tenant.objects.create(name="Tenant Rahasia", slug="tenant-rahasia", status=Tenant.Status.ARCHIVED)
        staff = get_user_model().objects.create_user("purge-staff", password="SecurePass123!", is_staff=True)
        self.client.force_login(staff)
        blocked = self.client.post(f"/platform/tenants/{archived.pk}/purge/", {"confirm_name": archived.name})
        self.assertEqual(blocked.status_code, 403)
        self.assertTrue(Tenant.objects.filter(pk=archived.pk).exists())
        self.client.force_login(self.platform)
        response = self.client.get(f"/platform/tenants/{archived.pk}/purge/")
        self.assertEqual(response.status_code, 405)
        self.assertTrue(Tenant.objects.filter(pk=archived.pk).exists())

    def test_export_requires_superuser_and_writes_audit_log(self):
        archived = Tenant.objects.create(name="Tenant Diekspor", slug="tenant-diekspor", status=Tenant.Status.ARCHIVED)
        staff = get_user_model().objects.create_user("export-staff", password="SecurePass123!", is_staff=True)
        self.client.force_login(staff)
        blocked = self.client.get(f"/platform/tenants/{archived.pk}/export/")
        self.assertEqual(blocked.status_code, 403)
        self.assertFalse(TenantAuditLog.objects.filter(
            tenant_key=archived.pk, action=TenantAuditLog.Action.READ,
        ).exists())

        self.client.force_login(self.platform)
        response = self.client.get(f"/platform/tenants/{archived.pk}/export/")
        self.assertEqual(response.status_code, 200)
        log = TenantAuditLog.objects.filter(
            tenant_key=archived.pk, action=TenantAuditLog.Action.READ,
        ).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.after, {"scope": "tenant_export"})


class TenantApiRegressionTests(TestCase):
    def setUp(self):
        TenantRegressionTests.setUp(self)

    def api_for(self, user, tenant=None):
        token, _ = Token.objects.get_or_create(user=user)
        client = APIClient()
        client.credentials(
            HTTP_AUTHORIZATION=f"Token {token.key}",
            HTTP_X_TENANT_ID=str((tenant or self.tenant).pk),
        )
        return client

    def test_tenant_info_endpoint_returns_membership_and_plan(self):
        response = self.api_for(self.owner).get("/api/tenant/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], self.tenant.pk)
        self.assertEqual(response.json()["role"], Membership.Role.OWNER)
        self.assertEqual(response.json()["subscription"], Plan.Code.BASIC)

    def test_api_rejects_tenant_header_without_membership(self):
        response = self.api_for(self.owner, tenant=self.other_tenant).get("/api/tenant/")
        self.assertEqual(response.status_code, 403)

    def test_material_api_lists_only_selected_tenant_data(self):
        response = self.api_for(self.owner).get("/api/materials/")
        self.assertEqual(response.status_code, 200)
        names = [item["name"] for item in response.json()["results"]]
        self.assertIn(self.material.name, names)
        self.assertNotIn(self.other_material.name, names)
        response = self.api_for(self.owner, tenant=self.other_tenant).get("/api/materials/")
        self.assertEqual(response.status_code, 403)

    def test_material_api_write_requires_manager_role(self):
        response = self.api_for(self.operator).post("/api/materials/", {
            "name": "Material operator", "kind": Material.Kind.RAW,
            "unit": self.unit.pk, "minimum_stock": "0", "unit_price": "0",
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Material.objects.filter(tenant=self.tenant, name="Material operator").exists())

    def test_material_api_owner_create_and_delete_are_tenant_scoped(self):
        response = self.api_for(self.owner).post("/api/materials/", {
            "name": "Material API", "kind": Material.Kind.RAW,
            "unit": self.unit.pk, "minimum_stock": "0", "unit_price": "0",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        material_id = response.json()["id"]
        created = Material.objects.get(pk=material_id, tenant=self.tenant)
        self.assertTrue(MaterialBalance.objects.filter(material=created).exists())
        cross_tenant = self.api_for(self.other_owner).delete(f"/api/materials/{material_id}/")
        self.assertIn(cross_tenant.status_code, {403, 404})
        self.assertTrue(Material.objects.filter(pk=material_id, tenant=self.tenant, is_active=True).exists())
        deleted = self.api_for(self.owner).delete(f"/api/materials/{material_id}/")
        self.assertEqual(deleted.status_code, 204)
        created.refresh_from_db()
        self.assertFalse(created.is_active)

    def test_material_api_accepts_multiple_phases_and_rejects_foreign_phase(self):
        use = MaterialUse.objects.create(tenant=self.tenant, code=MaterialUse.Kind.BOTH, name="Keduanya")
        inoculation = MaterialPhase.objects.create(tenant=self.tenant, code=MaterialPhase.Code.INOCULATION, name="Inokulasi")
        logging = MaterialPhase.objects.create(tenant=self.tenant, code=MaterialPhase.Code.LOGGING, name="Logging")
        response = self.api_for(self.owner).post("/api/materials/", {
            "name": "Majun API", "kind": Material.Kind.SUPPORT, "unit": self.unit.pk,
            "material_use": use.pk, "production_phases": [inoculation.pk, logging.pk],
            "minimum_stock": "0", "unit_price": "0",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        created = Material.objects.get(pk=response.json()["id"], tenant=self.tenant)
        self.assertEqual(created.production_phase_codes, {"inoculation", "logging"})

        foreign_phase = MaterialPhase.objects.create(tenant=self.other_tenant, code=MaterialPhase.Code.LOGGING, name="Logging tetangga")
        rejected = self.api_for(self.owner).post("/api/materials/", {
            "name": "Majun API asing", "kind": Material.Kind.SUPPORT, "unit": self.unit.pk,
            "material_use": use.pk, "production_phases": [foreign_phase.pk],
            "minimum_stock": "0", "unit_price": "0",
        }, format="json")
        self.assertEqual(rejected.status_code, 400, rejected.content)
        self.assertFalse(Material.objects.filter(tenant=self.tenant, name="Majun API asing").exists())

class LoginThrottleTests(TestCase):
    def setUp(self):
        cache.clear()
        TenantRegressionTests.setUp(self)

    def tearDown(self):
        cache.clear()

    def test_five_failures_lock_login_even_with_correct_password(self):
        for _ in range(5):
            response = self.client.post("/accounts/login/", {"username": self.owner.username, "password": "salah"})
            self.assertEqual(response.status_code, 200)
        response = self.client.post("/accounts/login/", {"username": self.owner.username, "password": "SecurePass123!"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Terlalu banyak percobaan")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_successful_login_resets_counter(self):
        for _ in range(4):
            self.client.post("/accounts/login/", {"username": self.owner.username, "password": "salah"})
        response = self.client.post("/accounts/login/", {"username": self.owner.username, "password": "SecurePass123!"})
        self.assertEqual(response.status_code, 302)
        self.client.logout()
        for _ in range(4):
            self.client.post("/accounts/login/", {"username": self.owner.username, "password": "salah"})
        response = self.client.post("/accounts/login/", {"username": self.owner.username, "password": "SecurePass123!"})
        self.assertEqual(response.status_code, 302)


class ApiTokenExpiryTests(TestCase):
    def setUp(self):
        TenantRegressionTests.setUp(self)

    def test_fresh_token_is_accepted(self):
        token, _ = Token.objects.get_or_create(user=self.owner)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = api.get("/api/tenant/", HTTP_X_TENANT_ID=str(self.tenant.pk))
        self.assertEqual(response.status_code, 200)

    def test_expired_token_is_rejected_and_login_rotates_it(self):
        token, _ = Token.objects.get_or_create(user=self.owner)
        Token.objects.filter(pk=token.pk).update(created=timezone.now() - timedelta(days=31))
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = api.get("/api/tenant/", HTTP_X_TENANT_ID=str(self.tenant.pk))
        self.assertEqual(response.status_code, 401)
        fresh = self.client.post("/api/auth/token/", {"username": self.owner.username, "password": "SecurePass123!"})
        self.assertEqual(fresh.status_code, 200)
        self.assertNotEqual(fresh.json()["token"], token.key)
        api.credentials(HTTP_AUTHORIZATION=f"Token {fresh.json()['token']}")
        response = api.get("/api/tenant/", HTTP_X_TENANT_ID=str(self.tenant.pk))
        self.assertEqual(response.status_code, 200)
