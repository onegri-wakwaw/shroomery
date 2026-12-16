"""Tes Portal Pelanggan PR-2: notifikasi panen, stok per jenis, dan pembelian FIFO.

Angka acuan (hitung tangan):

    Panen  : 50 kg, 10 baglog diafkir @ HPP baglog 1.000, tarif fruiting 500/kg
             → biaya baglog 10.000 + fruiting 25.000 = 35.000 → HPP 700/kg
    Beli   : 12 kg × 25.000/kg          = 300.000
             HPP 12 kg × 700/kg         =   8.400
             sisa stok 50 − 12          =  38 kg

Aturan yang diuji:

- notifikasi panen hanya untuk pelanggan yang aksesnya sudah disetujui tenant;
- stok portal menampilkan kg per jenis (agregat lot), tanpa lot/HPP/reject;
- pembelian menjadi tagihan, alokasi lot FIFO, snapshot harga + HPP;
- jurnal tagihan portal tetap draft karena pelakunya bukan owner tenant;
- isolasi dua lapis: tenant **dan** pelanggan.
"""

from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from .base import *  # noqa: F401,F403
from .base import _TenantApplicationTestCase

from finance.models import JournalEntry
from tenancy.domain.portal.accounts import (
    approve_portal_access,
    register_portal_account,
    request_tenant_access,
    revoke_portal_access,
)
from tenancy.domain.portal.catalog import portal_stock_rows
from tenancy.domain.portal.notifications import (
    mark_notifications_read,
    portal_notifications,
    unread_notification_count,
)
from tenancy.domain.portal.purchases import purchase_portal_mushroom
from tenancy.domain.production.harvest import create_harvest
from tenancy.domain.sales.mushroom_sales import lot_mushroom_stock
from tenancy.models import (
    BaglogLocation,
    BaglogRack,
    Customer,
    InoculationAllocation,
    InoculationRun,
    MushroomInvoice,
    MushroomInvoiceLine,
    MushroomSalePrice,
    Plan,
    PortalNotification,
    ProductionOverheadPeriod,
    SterilizationRun,
    Subscription,
    TenantCustomer,
)

PASSWORD = "SecurePass123!"


class PortalShopTestCase(_TenantApplicationTestCase):
    """Fixture bersama: pelanggan portal disetujui, satu lot, panen 50 kg."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.month_start = self.today.replace(day=1)
        self.premium = Plan.objects.get(code=Plan.Code.PREMIUM)
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.premium)
        Subscription.objects.filter(tenant=self.other_tenant).update(plan=self.premium)

        self.account = register_portal_account(
            name="Pelanggan Portal", email="pelanggan@contoh.test", password=PASSWORD,
        )
        self.access = request_tenant_access(
            customer=self.account.customer, tenant_slug=self.tenant.slug,
        )
        approve_portal_access(
            tenant=self.tenant, access_id=self.access.pk, user=self.owner,
        )
        self.link = TenantCustomer.objects.get(
            tenant=self.tenant, customer=self.account.customer,
        )

        self.variety, self.allocation, self.rack = self._make_ready_baglog_stock(count=100)
        ProductionOverheadPeriod.objects.create(
            tenant=self.tenant,
            period=(self.month_start - timedelta(days=1)).replace(day=1),
            scope=ProductionOverheadPeriod.Scope.FRUITING,
            status=ProductionOverheadPeriod.Status.FINAL,
            total_cost=Decimal("50000.0000"),
            rate_per_kg=Decimal("500.00000000"),
            harvest_kg_total=Decimal("100.0000"),
            finalized_by=self.owner,
        )
        MushroomSalePrice.objects.create(
            tenant=self.tenant, variety=self.variety,
            price_per_kg=Decimal("25000.00"), effective_from=self.today,
        )
        self.harvest = create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=self.allocation.pk, rack_id=self.rack.pk,
            harvest_date=self.today, quantity_kg=Decimal("50"), baglogs_retired=10,
        )

    def _make_steamer_named(self, name):
        """Mesin sterilizer dengan nama unik (dipakai lot tambahan)."""
        from tenancy.models import MachineEnergyRate, ProductionMachine

        MachineEnergyRate.objects.get_or_create(
            tenant=self.tenant,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            effective_from=timezone.localdate(),
            defaults={"rate_per_unit": Decimal("20")},
        )
        return ProductionMachine.objects.create(
            tenant=self.tenant, name=name,
            category=ProductionMachine.Category.STEAMER,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            motor_power=Decimal("1"), standard_consumption=Decimal("10"),
            basis_baglogs=100, steamer_capacity=100,
        )

    def _make_extra_lot(self, *, rack_name, process_date):
        """Buat lot tambahan untuk jenis yang sama (dipakai tes FIFO)."""
        from tenancy.domain.inventory.baglog import move_baglog_to_rack

        use = self.tenant.material_uses.get_or_create(
            code="baglog", defaults={"name": "Baglog"},
        )[0]
        phase = self.tenant.material_phases.get_or_create(
            code="inoculation", defaults={"name": "Inokulasi"},
        )[0]
        seed = create_material(
            tenant=self.tenant, name=f"Bibit {rack_name}", unit=self.unit,
            material_use=use, phases=[phase],
        )
        machine = self._make_steamer_named(f"Steamer {rack_name}")
        sterilized = SterilizationRun.objects.create(
            tenant=self.tenant, process_date=process_date, machine=machine,
            steamer_capacity=100, effective_capacity=100, loaded_count=100,
            good_count=100, total_cost=Decimal("100000"), cost_per_baglog=Decimal("1000"),
        )
        inoculation = InoculationRun.objects.create(
            tenant=self.tenant, process_date=process_date, source_run=sterilized,
            baglog_count=100, good_count=100,
        )
        allocation = InoculationAllocation.objects.create(
            run=inoculation, variety=self.variety, baglog_count=100, reject_count=0,
            good_count=100, seed_material=seed, seed_quantity=Decimal("1"),
            seed_unit_cost=Decimal("0"), seed_cost=Decimal("0"),
            source_cost=Decimal("100000"), shared_material_cost=Decimal("0"),
            total_cost=Decimal("100000"), reject_memo=Decimal("0"),
            cost_per_baglog=Decimal("1000"),
        )
        location = BaglogLocation.objects.get_or_create(
            tenant=self.tenant, name="Kumbung Jual", kind=BaglogLocation.Kind.KUMBUNG,
        )[0]
        rack = BaglogRack.objects.create(
            tenant=self.tenant, location=location, name=rack_name, capacity=100,
        )
        move_baglog_to_rack(
            tenant=self.tenant, user=self.owner, allocation_id=allocation.pk,
            target_rack_id=rack.pk, quantity=100,
        )
        return allocation, rack

    def _other_portal_customer(self, *, name="Pelanggan Dua"):
        """Pelanggan portal lain pada tenant yang sama."""
        account = register_portal_account(
            name=name, email=f"{name.lower().replace(' ', '-')}@contoh.test", password=PASSWORD,
        )
        access = request_tenant_access(
            customer=account.customer, tenant_slug=self.tenant.slug,
        )
        approve_portal_access(
            tenant=self.tenant, access_id=access.pk, user=self.owner,
        )
        return account

    def _purchase(self, *, quantity_kg=Decimal("12"), payment_method="transfer"):
        return purchase_portal_mushroom(
            tenant=self.tenant,
            customer_link=self.link,
            user=self.account.user,
            lines=[{"variety_id": self.variety.pk, "quantity_kg": quantity_kg}],
            payment_method=payment_method,
        )


class PortalNotificationTests(PortalShopTestCase):
    """Notifikasi panen dan keputusan akses untuk pelanggan portal."""

    def test_harvest_creates_notification_for_approved_customer(self):
        notification = PortalNotification.objects.get(kind=PortalNotification.Kind.HARVEST)

        self.assertEqual(notification.tenant_id, self.tenant.pk)
        self.assertEqual(notification.customer_id, self.account.customer_id)
        self.assertEqual(notification.variety_id, self.variety.pk)
        self.assertEqual(notification.harvest_id, self.harvest.pk)
        self.assertEqual(notification.quantity_kg, Decimal("50.0000"))
        self.assertIn(self.variety.name, notification.title)
        self.assertIn("50 kg", notification.body)

    def test_harvest_notification_is_not_created_without_portal_feature(self):
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.basic)
        PortalNotification.objects.all().delete()

        create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=self.allocation.pk, rack_id=self.rack.pk,
            harvest_date=self.today, quantity_kg=Decimal("1"), baglogs_retired=0,
        )

        self.assertFalse(
            PortalNotification.objects.filter(kind=PortalNotification.Kind.HARVEST).exists()
        )

    def test_harvest_notification_skips_customer_without_approved_access(self):
        account = register_portal_account(
            name="Pelanggan Menunggu", email="menunggu@contoh.test", password=PASSWORD,
        )
        request_tenant_access(customer=account.customer, tenant_slug=self.tenant.slug)

        create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=self.allocation.pk, rack_id=self.rack.pk,
            harvest_date=self.today, quantity_kg=Decimal("1"), baglogs_retired=0,
        )

        notifications = PortalNotification.objects.filter(kind=PortalNotification.Kind.HARVEST)
        self.assertNotIn(account.customer_id, notifications.values_list("customer_id", flat=True))

    def test_access_decision_creates_notification(self):
        account = register_portal_account(
            name="Pelangganbaru", email="baru@contoh.test", password=PASSWORD,
        )
        access = request_tenant_access(
            customer=account.customer, tenant_slug=self.other_tenant.slug,
        )

        approve_portal_access(
            tenant=self.other_tenant, access_id=access.pk, user=self.other_owner,
        )

        notification = PortalNotification.objects.get(
            tenant=self.other_tenant, customer=account.customer,
            kind=PortalNotification.Kind.ACCESS_APPROVED,
        )
        self.assertIn("disetujui", notification.title.lower())

    def test_rejected_access_creates_notification(self):
        from tenancy.domain.portal.accounts import reject_portal_access

        account = register_portal_account(
            name="Pelanggan Ditolak", email="ditolak@contoh.test", password=PASSWORD,
        )
        access = request_tenant_access(
            customer=account.customer, tenant_slug=self.other_tenant.slug,
        )

        reject_portal_access(
            tenant=self.other_tenant, access_id=access.pk, user=self.other_owner,
        )

        notification = PortalNotification.objects.get(
            tenant=self.other_tenant, customer=account.customer,
            kind=PortalNotification.Kind.ACCESS_REJECTED,
        )
        self.assertIn("ditolak", notification.title.lower())

    def test_notifications_are_isolated_by_tenant_and_customer(self):
        other = self._other_portal_customer()

        rows = portal_notifications(self.tenant, self.account.customer)

        self.assertTrue(rows.exists())
        self.assertNotIn(
            other.customer_id, rows.values_list("customer_id", flat=True),
        )

    def test_mark_notifications_read_only_touches_own_notifications(self):
        other = self._other_portal_customer()
        other_notification = PortalNotification.objects.filter(
            tenant=self.tenant, customer=other.customer,
        ).first()

        mark_notifications_read(self.tenant, self.account.customer)

        self.assertEqual(unread_notification_count(self.tenant, self.account.customer), 0)
        self.assertIsNone(other_notification.read_at)

    def test_notification_cannot_be_edited_except_read_at(self):
        """Notifikasi append-only; hanya penandaan dibaca yang boleh berubah."""
        notification = PortalNotification.objects.first()

        notification.title = "Judul diubah"
        with self.assertRaisesMessage(ValueError, "tidak dapat diubah"):
            notification.save()

        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)

    def test_notifications_page_lists_only_own_notifications(self):
        other = self._other_portal_customer()
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-notifications"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, other.customer.name)

    def test_notifications_page_can_mark_all_as_read(self):
        self.client.force_login(self.account.user)

        response = self.client.post(reverse("portal-notifications"))

        self.assertRedirects(response, reverse("portal-notifications"))
        self.assertEqual(
            unread_notification_count(self.tenant, self.account.customer), 0,
        )

    def test_portal_switches_between_approved_tenants(self):
        """Pelanggan boleh berganti tenant yang aksesnya sudah disetujui."""
        other_access = request_tenant_access(
            customer=self.account.customer, tenant_slug=self.other_tenant.slug,
        )
        approve_portal_access(
            tenant=self.other_tenant, access_id=other_access.pk, user=self.other_owner,
        )
        self.client.force_login(self.account.user)

        response = self.client.post(reverse("portal-tenant-picker"), {
            "action": "select_tenant", "tenant_id": str(self.other_tenant.pk),
        })

        self.assertRedirects(response, reverse("portal-home"))
        self.assertEqual(self.client.session["portal_tenant_id"], self.other_tenant.pk)

    def test_portal_rejects_switching_to_unapproved_tenant(self):
        """Pelanggan tidak boleh berpindah ke tenant yang belum menyetujui."""
        self.client.force_login(self.account.user)

        response = self.client.post(reverse("portal-tenant-picker"), {
            "action": "select_tenant", "tenant_id": str(self.other_tenant.pk),
        }, follow=True)

        self.assertContains(response, "belum menyetujui akses Anda")
        self.assertNotEqual(
            self.client.session.get("portal_tenant_id"), self.other_tenant.pk,
        )


class PortalStockTests(PortalShopTestCase):
    """Katalog stok portal: kg per jenis tanpa lot, HPP, atau reject."""

    def test_stock_rows_aggregate_kg_per_variety(self):
        rows = portal_stock_rows(tenant=self.tenant, customer_link=self.link)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["variety"].pk, self.variety.pk)
        self.assertEqual(rows[0]["available_kg"], Decimal("50.0000"))
        self.assertEqual(rows[0]["price_per_kg"], Decimal("25000.00"))
        self.assertTrue(rows[0]["can_order"])

    def test_stock_page_shows_kg_and_price_without_lot_or_cost(self):
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-stock"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.variety.name)
        self.assertContains(response, "50")
        self.assertNotContains(response, self.allocation.lot_number)
        self.assertNotContains(response, "HPP")
        self.assertNotContains(response, "35.000")

    def test_stock_page_uses_customer_specific_price(self):
        MushroomSalePrice.objects.create(
            tenant=self.tenant, variety=self.variety, customer=self.link,
            price_per_kg=Decimal("27000.00"), effective_from=self.today,
        )
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-stock"))

        self.assertContains(response, "27.000")

    def test_stock_page_requires_approved_access(self):
        revoke_portal_access(
            tenant=self.tenant, access_id=self.access.pk, user=self.owner,
        )
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-stock"))

        self.assertRedirects(response, reverse("portal-tenant-picker"))


class PortalPurchaseTests(PortalShopTestCase):
    """Pembelian di portal: tagihan langsung, FIFO, snapshot harga dan HPP."""

    def test_purchase_creates_invoice_with_expected_total_and_cost(self):
        invoice = self._purchase()

        self.assertEqual(invoice.total, Decimal("300000.00"))
        self.assertEqual(invoice.source, MushroomInvoice.Source.PORTAL)
        self.assertEqual(invoice.payment_method, MushroomInvoice.PaymentMethod.TRANSFER)
        line = invoice.lines.get()
        self.assertEqual(line.quantity_kg, Decimal("12.0000"))
        self.assertEqual(line.unit_price, Decimal("25000.00"))
        self.assertEqual(line.line_total, Decimal("300000.00"))
        self.assertEqual(line.unit_cost, Decimal("700.00000000"))
        self.assertEqual(line.cost_total, Decimal("8400.0000"))

    def test_purchase_reduces_stock(self):
        self._purchase()

        stock = lot_mushroom_stock(self.allocation)

        self.assertEqual(stock["available_kg"], Decimal("38.0000"))
        self.assertEqual(stock["sold_kg"], Decimal("12.0000"))

    def test_purchase_creates_invoice_notification(self):
        invoice = self._purchase()

        notification = PortalNotification.objects.get(
            kind=PortalNotification.Kind.INVOICE_ISSUED, invoice=invoice,
        )
        self.assertEqual(notification.customer_id, self.account.customer_id)
        self.assertIn(invoice.invoice_number, notification.title)
        self.assertIn("300.000", notification.body)

    def test_purchase_journal_is_draft_because_actor_is_not_owner(self):
        invoice = self._purchase()

        entry = JournalEntry.objects.get(
            tenant=self.tenant, source_type="mushroom_invoice", source_id=str(invoice.pk),
        )
        self.assertEqual(entry.status, JournalEntry.Status.DRAFT)
        lines = {line.account.code: line for line in entry.lines.select_related("account")}
        self.assertEqual(lines["1200"].debit, Decimal("300000.00"))
        self.assertEqual(lines["4200"].credit, Decimal("300000.00"))
        self.assertEqual(lines["5200"].debit, Decimal("8400.00"))
        self.assertEqual(lines["1330"].credit, Decimal("8400.00"))

    def test_purchase_allocates_oldest_harvest_first(self):
        """FIFO: lot panen terlama lebih dulu."""
        older_allocation, older_rack = self._make_extra_lot(
            rack_name="Rak Lama", process_date=self.today - timedelta(days=60),
        )
        create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=older_allocation.pk, rack_id=older_rack.pk,
            harvest_date=self.today - timedelta(days=1), quantity_kg=Decimal("20"),
        )

        invoice = self._purchase(quantity_kg=Decimal("12"))

        line = invoice.lines.get()
        self.assertEqual(line.allocation_id, older_allocation.pk)
        self.assertEqual(line.quantity_kg, Decimal("12.0000"))

    def test_purchase_splits_across_lots_when_first_lot_is_insufficient(self):
        older_allocation, older_rack = self._make_extra_lot(
            rack_name="Rak Lama", process_date=self.today - timedelta(days=60),
        )
        create_harvest(
            tenant=self.tenant, user=self.owner,
            allocation_id=older_allocation.pk, rack_id=older_rack.pk,
            harvest_date=self.today - timedelta(days=1), quantity_kg=Decimal("5"),
        )

        invoice = self._purchase(quantity_kg=Decimal("12"))

        lines = list(invoice.lines.order_by("id"))
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].allocation_id, older_allocation.pk)
        self.assertEqual(lines[0].quantity_kg, Decimal("5.0000"))
        self.assertEqual(lines[1].allocation_id, self.allocation.pk)
        self.assertEqual(lines[1].quantity_kg, Decimal("7.0000"))
        self.assertEqual(invoice.total, Decimal("300000.00"))

    def test_purchase_rejects_quantity_above_stock(self):
        with self.assertRaisesMessage(ValueError, "tidak mencukupi"):
            self._purchase(quantity_kg=Decimal("80"))

        self.assertFalse(MushroomInvoice.objects.filter(tenant=self.tenant).exists())

    def test_purchase_rejects_below_minimum_quantity(self):
        with self.assertRaisesMessage(ValueError, "minimum"):
            self._purchase(quantity_kg=Decimal("0.05"))

        self.assertFalse(MushroomInvoice.objects.filter(tenant=self.tenant).exists())

    def test_purchase_uses_customer_specific_price(self):
        MushroomSalePrice.objects.create(
            tenant=self.tenant, variety=self.variety, customer=self.link,
            price_per_kg=Decimal("27000.00"), effective_from=self.today,
        )

        invoice = self._purchase()

        self.assertEqual(invoice.total, Decimal("324000.00"))
        self.assertEqual(invoice.lines.get().unit_price, Decimal("27000.00"))

    def test_purchase_records_cod_payment_method(self):
        invoice = self._purchase(payment_method=MushroomInvoice.PaymentMethod.COD)

        self.assertEqual(invoice.payment_method, MushroomInvoice.PaymentMethod.COD)

    def test_purchase_rejects_invalid_payment_method(self):
        with self.assertRaisesMessage(ValueError, "Cara bayar"):
            self._purchase(payment_method="ewallet")

    def test_purchase_rejects_customer_link_from_other_tenant(self):
        other_link = TenantCustomer.objects.create(
            tenant=self.other_tenant,
            customer=Customer.objects.create(name="Asing", email="asing@contoh.test"),
            is_buyer=True, is_active=True,
        )

        with self.assertRaisesMessage(ValueError, "tidak ditemukan"):
            purchase_portal_mushroom(
                tenant=self.tenant,
                customer_link=other_link,
                user=self.account.user,
                lines=[{"variety_id": self.variety.pk, "quantity_kg": Decimal("1")}],
                payment_method="transfer",
            )

    def test_purchase_requires_portal_feature(self):
        Subscription.objects.filter(tenant=self.tenant).update(plan=self.basic)

        with self.assertRaisesMessage(ValueError, "belum aktif"):
            self._purchase()

    def test_purchase_view_creates_invoice_and_redirects_to_detail(self):
        self.client.force_login(self.account.user)

        response = self.client.post(reverse("portal-stock"), {
            f"kg_{self.variety.pk}": "12",
            "payment_method": "transfer",
            "note": "Mohon dikirim pagi",
        })

        invoice = MushroomInvoice.objects.get(tenant=self.tenant)
        self.assertRedirects(
            response, reverse("portal-invoice-detail", args=[invoice.pk]),
        )
        self.assertEqual(invoice.total, Decimal("300000.00"))
        self.assertEqual(invoice.note, "Mohon dikirim pagi")

    def test_purchase_view_rejects_quantity_above_stock(self):
        self.client.force_login(self.account.user)

        response = self.client.post(reverse("portal-stock"), {
            f"kg_{self.variety.pk}": "80",
            "payment_method": "transfer",
            "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(MushroomInvoice.objects.filter(tenant=self.tenant).exists())
        self.assertContains(response, "hanya 50 kg")

    def test_purchase_view_requires_at_least_one_variety(self):
        self.client.force_login(self.account.user)

        response = self.client.post(reverse("portal-stock"), {
            "payment_method": "transfer",
            "note": "",
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(MushroomInvoice.objects.filter(tenant=self.tenant).exists())
        self.assertContains(response, "minimal satu jenis")


class PortalInvoiceIsolationTests(PortalShopTestCase):
    """Isolasi dua lapis pada daftar dan detail tagihan portal."""

    def setUp(self):
        super().setUp()
        self.invoice = self._purchase()
        self.other = self._other_portal_customer()

    def test_invoice_list_shows_only_own_invoices(self):
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-invoices"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.invoice.invoice_number)

    def test_customer_cannot_open_invoice_of_other_customer(self):
        self.client.force_login(self.other.user)

        response = self.client.get(
            reverse("portal-invoice-detail", args=[self.invoice.pk]),
        )

        self.assertRedirects(response, reverse("portal-invoices"))

    def test_invoice_detail_hides_cost_information(self):
        self.client.force_login(self.account.user)

        response = self.client.get(
            reverse("portal-invoice-detail", args=[self.invoice.pk]),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.invoice.invoice_number)
        self.assertNotContains(response, "8.400")
        self.assertNotContains(response, "HPP")

    def test_invoice_list_is_empty_for_other_tenant_customer(self):
        """Pelanggan tanpa akses pada tenant ini tidak melihat tagihan."""
        outsider = register_portal_account(
            name="Pelanggan Luar", email="luar@contoh.test", password=PASSWORD,
        )
        self.client.force_login(outsider.user)

        response = self.client.get(reverse("portal-invoices"))

        self.assertRedirects(response, reverse("portal-tenant-picker"))

    def test_tenant_management_lists_portal_invoices(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("portal-management"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.invoice.invoice_number)

    def test_tenant_management_hides_other_tenant_invoices(self):
        self.client.force_login(self.other_owner)

        response = self.client.get(reverse("portal-management"))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.invoice.invoice_number)

    def test_portal_source_is_not_mixed_with_tenant_invoice_list(self):
        """Tagihan dari workspace tenant tidak muncul di daftar portal."""
        from tenancy.domain.sales.mushroom_sales import create_mushroom_invoice

        tenant_invoice = create_mushroom_invoice(
            tenant=self.tenant, user=self.owner, customer_id=self.link.pk,
            invoice_date=self.today,
            lines=[{"allocation_id": self.allocation.pk, "quantity_kg": Decimal("1")}],
        )
        self.client.force_login(self.account.user)

        response = self.client.get(reverse("portal-invoices"))

        self.assertContains(response, self.invoice.invoice_number)
        self.assertNotContains(response, tenant_invoice.invoice_number)
        self.assertEqual(
            MushroomInvoiceLine.objects.filter(invoice=tenant_invoice).count(), 1,
        )
