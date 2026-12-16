"""Tes audit perubahan model tenant dan pembatasan akses riwayat."""

from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from .base import *  # noqa: F401,F403
from .base import _TenantApplicationTestCase


class TenantAuditTrailTests(_TenantApplicationTestCase):
    def test_member_update_records_actor_timestamp_and_before_after(self):
        from ..models import TenantAuditLog

        user = self.User.objects.create_user("audit-target", password="SecurePass123!")
        membership = Membership.objects.create(
            user=user, tenant=self.tenant, role=Membership.Role.VIEWER,
        )
        self.client.force_login(self.owner)
        response = self.client.post(reverse("member-update", args=[membership.pk]), {
            "role": Membership.Role.MANAGER, "is_active": "1",
        })
        self.assertEqual(response.status_code, 302)

        log = TenantAuditLog.objects.filter(
            tenant_key=self.tenant.pk, object_type="tenancy.membership",
            object_id=str(membership.pk), action=TenantAuditLog.Action.UPDATE,
        ).latest("created_at")
        self.assertEqual(log.actor_key, self.owner.pk)
        self.assertEqual(log.actor_label, self.owner.get_username())
        self.assertEqual(log.source, TenantAuditLog.Source.WEB)
        self.assertEqual(log.request_path, f"/settings/users/{membership.pk}/")
        self.assertEqual(log.before, {"role": Membership.Role.VIEWER})
        self.assertEqual(log.after, {"role": Membership.Role.MANAGER})
        self.assertIsNotNone(log.created_at)

    def test_model_create_update_delete_are_logged_with_tenant_scope(self):
        from ..models import TenantAuditLog

        marker = TenantAuditLog.objects.order_by("-id").values_list("id", flat=True).first() or 0
        material = Material.objects.create(
            tenant=self.tenant, name="Bahan audit", unit=self.unit,
        )
        material.name = "Bahan audit diperbarui"
        material.save(update_fields=["name", "updated_at"])
        material_id = material.pk
        material.delete()

        entries = TenantAuditLog.objects.filter(
            id__gt=marker, tenant_key=self.tenant.pk,
            object_type="tenancy.material", object_id=str(material_id),
        ).order_by("created_at", "id")
        self.assertEqual(list(entries.values_list("action", flat=True)), ["create", "update", "delete"])
        update = entries[1]
        self.assertEqual(update.before["name"], "Bahan audit")
        self.assertEqual(update.after["name"], "Bahan audit diperbarui")
        self.assertEqual(entries[0].actor_label, "Sistem")
        self.assertTrue(all(entry.tenant_key == self.tenant.pk for entry in entries))

    def test_many_to_many_changes_are_recorded_once_without_duplicate_snapshot(self):
        from ..models import MaterialPhase, TenantAuditLog

        phase = MaterialPhase.objects.create(tenant=self.tenant, code="audit", name="Audit")
        marker = TenantAuditLog.objects.order_by("-id").values_list("id", flat=True).first() or 0
        self.material.production_phases.add(phase)
        entries = TenantAuditLog.objects.filter(
            id__gt=marker, tenant_key=self.tenant.pk,
            object_type="tenancy.material", object_id=str(self.material.pk),
        )
        self.assertEqual(entries.count(), 1)
        entry = entries.get()
        self.assertEqual(entry.action, TenantAuditLog.Action.UPDATE)
        self.assertEqual(entry.before, {"production_phases": []})
        self.assertEqual(entry.after, {"production_phases": [phase.pk]})

    def test_tenant_deletion_keeps_its_audit_log(self):
        from ..models import TenantAuditLog

        tenant = Tenant.objects.create(name="Tenant Audit Hapus", slug="tenant-audit-hapus")
        tenant_pk = tenant.pk
        tenant.delete()
        entry = TenantAuditLog.objects.get(
            tenant_key=tenant_pk, object_type="tenancy.tenant",
            object_id=str(tenant_pk), action=TenantAuditLog.Action.DELETE,
        )
        self.assertEqual(entry.tenant_name, "Tenant Audit Hapus")

    def test_related_finance_objects_resolve_tenant_from_parent_and_log_m2m(self):
        from datetime import date
        from ..models import TenantAuditLog
        from finance.models import Account, AccountingPeriod, FiscalYear, JournalEntry, JournalLine

        year = FiscalYear.objects.create(
            tenant=self.tenant, year=date.today().year,
            start_date=date(date.today().year, 1, 1), end_date=date(date.today().year, 12, 31),
        )
        period = AccountingPeriod.objects.create(
            tenant=self.tenant, fiscal_year=year,
            period=date(date.today().year, date.today().month, 1),
        )
        first = Account.objects.create(
            tenant=self.tenant, code="9901", name="Audit A",
            account_type=Account.Type.ASSET, normal_balance=Account.NormalBalance.DEBIT,
            report_group=Account.ReportGroup.CURRENT_ASSET,
        )
        second = Account.objects.create(
            tenant=self.tenant, code="9902", name="Audit B",
            account_type=Account.Type.ASSET, normal_balance=Account.NormalBalance.DEBIT,
            report_group=Account.ReportGroup.CURRENT_ASSET,
        )
        entry = JournalEntry.objects.create(
            tenant=self.tenant, number="AUDIT-1", date=date.today(), period=period,
            description="Jurnal uji audit",
        )
        line = JournalLine.objects.create(entry=entry, account=first, debit="10", credit="0")
        marker = TenantAuditLog.objects.order_by("-id").values_list("id", flat=True).first() or 0
        line.account = second
        line.save(update_fields=["account"])

        log = TenantAuditLog.objects.filter(
            id__gt=marker, tenant_key=self.tenant.pk,
            object_type="finance.journalline", object_id=str(line.pk), action="update",
        ).get()
        self.assertEqual(log.before["account"], first.pk)
        self.assertEqual(log.after["account"], second.pk)

    def test_audit_page_is_tenant_scoped_and_manager_only(self):
        from ..models import TenantAuditLog

        TenantAuditLog.objects.create(
            tenant_key=self.tenant.pk, tenant_name=self.tenant.name,
            action=TenantAuditLog.Action.UPDATE, object_type="tenancy.material",
            object_id="1", object_label="Nama rahasia tenant A",
            before={"name": "lama"}, after={"name": "baru"},
        )
        TenantAuditLog.objects.create(
            tenant_key=self.other_tenant.pk, tenant_name=self.other_tenant.name,
            action=TenantAuditLog.Action.UPDATE, object_type="tenancy.material",
            object_id="2", object_label="Rahasia tenant B",
        )
        self.client.force_login(self.owner)
        page = self.client.get(reverse("audit-trail"))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Nama rahasia tenant A")
        self.assertNotContains(page, "Rahasia tenant B")
        self.assertContains(page, "Nilai sensitif seperti kata sandi dan token tidak disimpan.")

        operator = self.User.objects.create_user("audit-operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        self.client.force_login(operator)
        denied = self.client.get(reverse("audit-trail"))
        self.assertEqual(denied.status_code, 403)

    def test_audit_entries_cannot_be_updated_or_deleted_through_model_or_queryset(self):
        from ..models import TenantAuditLog

        log = TenantAuditLog.objects.create(
            tenant_key=self.tenant.pk, tenant_name=self.tenant.name,
            action=TenantAuditLog.Action.CREATE, object_type="tenancy.material",
            object_id="1", after={"name": "A"},
        )
        log.object_label = "diubah"
        with self.assertRaises(ValidationError):
            log.save()
        with self.assertRaises(ValidationError):
            log.delete()
        with self.assertRaises(ValidationError):
            TenantAuditLog.objects.filter(pk=log.pk).update(object_label="diubah")
        with self.assertRaises(ValidationError):
            TenantAuditLog.objects.filter(pk=log.pk).delete()
        with self.assertRaises(ValidationError):
            TenantAuditLog.objects.bulk_create([
                TenantAuditLog(
                    tenant_key=self.tenant.pk, tenant_name=self.tenant.name,
                    action=TenantAuditLog.Action.CREATE, object_type="tenancy.material", object_id="2",
                ),
            ])

    def test_sensitive_fields_are_omitted_from_audit_snapshots(self):
        from ..audit_trail import _snapshot

        user = self.User.objects.create_user("sensitive-audit", password="SecretPass123!")
        snapshot = _snapshot(user)
        self.assertNotIn("password", snapshot)

    def test_api_read_uses_selected_member_tenant_and_records_actor(self):
        from ..models import TenantAuditLog

        token, _ = Token.objects.get_or_create(user=self.owner)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = api.get(reverse("api-tenant-info"), HTTP_X_TENANT_ID=str(self.tenant.pk))
        self.assertEqual(response.status_code, 200)
        log = TenantAuditLog.objects.filter(
            tenant_key=self.tenant.pk, action=TenantAuditLog.Action.READ,
            object_type="system.apirequest", request_path="/api/tenant/",
        ).latest("created_at")
        self.assertEqual(log.actor_key, self.owner.pk)
        self.assertEqual(log.source, TenantAuditLog.Source.API)
