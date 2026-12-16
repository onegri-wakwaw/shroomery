"""Stok baglog, rak, kesiapan, dan penjualan."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class BaglogTests(_TenantApplicationTestCase):

    def test_baglog_stock_is_standalone_under_production_with_independent_entitlement(self):
        from ..services import feature_enabled

        stock_feature = Feature.objects.get(code="baglog-stock")
        self.assertIsNone(stock_feature.parent)
        self.assertTrue(self.basic.features.filter(pk=stock_feature.pk).exists())
        self.assertTrue(Plan.objects.get(code=Plan.Code.PRO).features.filter(pk=stock_feature.pk).exists())
        self.assertTrue(Plan.objects.get(code=Plan.Code.PREMIUM).features.filter(pk=stock_feature.pk).exists())
        self.assertTrue(feature_enabled(self.tenant, "baglog-stock"))

        self.client.force_login(self.owner)
        stock_page = self.client.get("/production/baglog/stock/")
        self.assertEqual(stock_page.status_code, 200)
        self.assertContains(stock_page, "Manajemen Baglog")
        self.assertContains(stock_page, "Inkubasi")
        self.assertContains(stock_page, "Kumbung")
        self.assertContains(stock_page, "Penjualan Baglog")
        self.assertContains(stock_page, 'href="/production/baglog/incubation/"', html=False)
        self.assertContains(stock_page, 'href="/production/baglog/kumbung/"', html=False)
        self.assertContains(stock_page, 'href="/production/baglog/sales/"', html=False)
        incubation_page = self.client.get("/production/baglog/incubation/")
        self.assertEqual(incubation_page.status_code, 200)
        self.assertContains(incubation_page, "Lot hasil Inokulasi")
        kumbung_page = self.client.get("/production/baglog/kumbung/")
        self.assertEqual(kumbung_page.status_code, 200)
        self.assertContains(kumbung_page, "Rak Kumbung")
        sales_page = self.client.get("/production/baglog/sales/")
        self.assertEqual(sales_page.status_code, 200)
        self.assertContains(sales_page, "Pesanan Baglog")
        self.assertContains(sales_page, "Belum ada pesanan baglog.")
        self.assertContains(kumbung_page, 'data-modal-open="location-modal"', html=False)
        self.assertNotContains(kumbung_page, "Inkubasi — belum ditempatkan")
        self.assertNotContains(stock_page, "---------")
        self.assertContains(stock_page, "Stok fisik")
        self.assertContains(stock_page, "Siap jual · perkiraan")
        self.assertNotContains(stock_page, "Pesanan dan tagihan belum tersedia")
        self.assertNotContains(stock_page, "Inkubasi — belum ditempatkan")
        self.assertContains(stock_page, 'href="/production/baglog/incubation/"', html=False)
        self.assertEqual(stock_page.content.decode().count(">Produksi</div>"), 1)
        baglog_menu = next(item for item in stock_page.context["nav_features"] if item["feature"].code == "production-baglog")
        self.assertNotIn("baglog-stock", [child["feature"].code for child in baglog_menu["children"]])

        PlanFeature.objects.filter(plan=self.basic, feature=stock_feature).delete()
        self.assertFalse(feature_enabled(self.tenant, "baglog-stock"))
        self.assertEqual(self.client.get("/production/baglog/stock/").status_code, 403)

    def test_baglog_readiness_uses_variety_incubation_days_and_exposes_unconfigured(self):
        from datetime import date
        from types import SimpleNamespace
        from ..domain.inventory.baglog import baglog_readiness

        today = date(2026, 11, 28)
        allocation = SimpleNamespace(
            variety=SimpleNamespace(incubation_days=30),
            run=SimpleNamespace(process_date=date(2026, 11, 25)),
        )
        soon = baglog_readiness(allocation, today=today)
        self.assertEqual(soon["ready_date"], date(2026, 12, 25))
        self.assertEqual(soon["days_until_ready"], 27)
        self.assertEqual(soon["readiness_status"], "incubating")

        allocation.run.process_date = date(2026, 11, 1)
        soon = baglog_readiness(allocation, today=today)
        self.assertEqual(soon["days_until_ready"], 3)
        self.assertEqual(soon["readiness_status"], "soon")

        allocation.run.process_date = date(2026, 10, 1)
        ready = baglog_readiness(allocation, today=today)
        self.assertEqual(ready["days_until_ready"], -28)
        self.assertEqual(ready["readiness_status"], "ready")

        allocation.variety.incubation_days = None
        unconfigured = baglog_readiness(allocation, today=today)
        self.assertIsNone(unconfigured["ready_date"])
        self.assertEqual(unconfigured["readiness_status"], "unconfigured")

    def test_production_baglog_feature_has_mixing_child_and_is_seeded_into_plans(self):
        production = Feature.objects.get(code="production-baglog")
        mixing = Feature.objects.get(code="mixing")
        logging = Feature.objects.get(code="logging")
        sterilization = Feature.objects.get(code="sterilization")
        self.assertEqual(mixing.parent, production)
        self.assertEqual(logging.parent, production)
        self.assertEqual(sterilization.parent, production)
        inoculation = Feature.objects.get(code="inoculation")
        self.assertEqual(inoculation.parent, production)
        for feature in (mixing, logging, sterilization, inoculation):
            self.assertTrue(self.basic.features.filter(pk=feature.pk).exists())
            self.assertTrue(Plan.objects.get(code=Plan.Code.PRO).features.filter(pk=feature.pk).exists())
            self.assertTrue(Plan.objects.get(code=Plan.Code.PREMIUM).features.filter(pk=feature.pk).exists())
        call_command("seed_catalog", verbosity=0)
        mixing.refresh_from_db()
        logging.refresh_from_db()
        sterilization.refresh_from_db()
        self.assertEqual(mixing.parent_id, production.pk)
        self.assertEqual(logging.parent_id, production.pk)
        sterilization.refresh_from_db()
        self.assertEqual(sterilization.parent_id, production.pk)
        inoculation.refresh_from_db()
        self.assertEqual(inoculation.parent_id, production.pk)

    def test_inoculation_run_charges_selected_machine_overhead_by_input_baglog(self):
        from ..domain.production.inoculation import create_inoculation_run

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        seed = create_material(tenant=self.tenant, name="Bibit Mesin", unit=self.unit, material_use=use, phases=[phase])
        support = create_material(tenant=self.tenant, name="Alkohol Mesin", kind=Material.Kind.SUPPORT, unit=self.unit, material_use=use, phases=[phase])
        MaterialBalance.objects.create(material=seed, on_hand=Decimal("100"), average_unit_cost=Decimal("8000"), inventory_value=Decimal("800000"))
        MaterialBalance.objects.create(material=support, on_hand=Decimal("100"), average_unit_cost=Decimal("1000"), inventory_value=Decimal("100000"))
        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Mesin", code="tiram-mesin")
        self._make_logging_lot(number="LG-INOC-MACHINE", baglog_count=1000, mixing_cost="850000", logging_cost="0")
        steamer = self._make_steamer(capacity=1000)
        from ..domain.production.sterilization import create_sterilization_run
        sterilized = create_sterilization_run(tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), machine_id=steamer.pk, reject_count=0)
        machine = ProductionMachine.objects.create(
            tenant=self.tenant, name="Laminar Inokulasi", category=ProductionMachine.Category.INOCULATION,
            energy_type=MachineEnergyRate.EnergyType.ELECTRICITY,
            standard_consumption=Decimal("1"), basis_baglogs=100,
        )
        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/inoculation/")
        self.assertContains(page, f'<option value="{machine.pk}">{machine.name}</option>', html=False)
        self.assertContains(page, f'"{machine.pk}": "0.2000"')
        run = create_inoculation_run(
            tenant=self.tenant, user=self.owner, process_date=timezone.localdate(), source_run_id=sterilized.pk,
            allocations=[{
                "variety_id": variety.pk, "baglog_count": 1000, "reject_count": 20,
                "seed_material_id": seed.pk, "seed_quantity": Decimal("10"),
            }],
            material_lines=[(support, Decimal("40"))], machine_id=machine.pk,
        )
        allocation = run.allocations.get()
        self.assertEqual(run.machine, machine)
        self.assertEqual(run.machine_overhead, Decimal("200.0000"))
        self.assertEqual(allocation.machine_overhead, Decimal("200.0000"))
        self.assertEqual(run.shared_material_cost, Decimal("40000.0000"))
        self.assertEqual(run.total_cost, Decimal("970200.0000"))
        self.assertEqual(allocation.total_cost, Decimal("970200.0000"))
        self.assertEqual(allocation.cost_per_baglog, Decimal("990.0000"))
        self.assertEqual(allocation.reject_memo, Decimal("19404.0000"))

    def test_baglog_sales_order_reserves_kumbung_stock_fulfills_and_calculates_partial_payment(self):
        from datetime import timedelta
        from ..domain.sales.baglog_orders import (
            confirm_baglog_order, create_baglog_order, fulfill_baglog_order,
            invoice_balance, record_baglog_payment,
        )

        variety, allocation, rack = self._make_ready_baglog_stock(count=100)
        customer = Customer.objects.create(name="Pembeli Baglog")
        link = TenantCustomer.objects.create(tenant=self.tenant, customer=customer, is_buyer=True)
        BaglogSalePrice.objects.create(
            tenant=self.tenant, variety=variety, price_per_baglog=Decimal("2500"),
            effective_from=timezone.localdate() - timedelta(days=2),
        )
        BaglogSalePrice.objects.create(
            tenant=self.tenant, variety=variety, customer=link, price_per_baglog=Decimal("2300"),
            effective_from=timezone.localdate(),
        )
        order = create_baglog_order(
            tenant=self.tenant, customer_id=link.pk, user=self.owner,
            order_date=timezone.localdate(), note="Uji penjualan", lines=[(variety.pk, 120)],
        )
        line = order.lines.get()
        self.assertEqual(line.unit_price, Decimal("2300"))
        confirm_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner)
        reservation = line.reservations.get()
        self.assertEqual(reservation.quantity, 100)
        self.assertEqual(sum(BaglogReservationMovement.objects.filter(reservation=reservation).values_list("quantity_delta", flat=True)), 100)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(allocation=allocation, rack=rack).values_list("quantity_delta", flat=True)), 100)
        with self.assertRaisesMessage(ValueError, "melebihi stok pesanan yang sudah dicadangkan"):
            fulfill_baglog_order(
                tenant=self.tenant, order_id=order.pk, user=self.owner,
                quantities={str(line.pk): 101},
            )
        self.assertFalse(BaglogInvoice.objects.filter(order=order).exists())
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(allocation=allocation, rack=rack).values_list("quantity_delta", flat=True)), 100)
        invoice = fulfill_baglog_order(
            tenant=self.tenant, order_id=order.pk, user=self.owner,
            quantities={str(line.pk): 60},
        )
        self.assertEqual(invoice.total, Decimal("138000"))
        invoice_line = invoice.lines.get()
        self.assertEqual(invoice_line.quantity, 60)
        self.assertEqual(invoice_line.line_total, Decimal("138000"))
        order.refresh_from_db()
        self.assertEqual(order.status, BaglogOrder.Status.PARTIAL)
        record_baglog_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=timezone.localdate(), amount=Decimal("40000"),
        )
        record_baglog_payment(
            tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
            payment_date=timezone.localdate(), amount=Decimal("25000"),
        )
        self.assertEqual(invoice_balance(invoice), Decimal("73000"))
        with self.assertRaisesMessage(ValueError, "melebihi sisa tagihan"):
            record_baglog_payment(
                tenant=self.tenant, invoice_id=invoice.pk, user=self.owner,
                payment_date=timezone.localdate(), amount=Decimal("74000"),
            )
        self.assertEqual(BaglogPayment.objects.filter(invoice=invoice).count(), 2)

    def test_baglog_sales_cancellation_releases_reservations_and_cross_tenant_reads_are_blocked(self):
        from ..domain.sales.baglog_orders import confirm_baglog_order, create_baglog_order, reject_or_cancel_baglog_order

        variety, allocation, rack = self._make_ready_baglog_stock(count=10)
        customer = Customer.objects.create(name="Pembeli A")
        link = TenantCustomer.objects.create(tenant=self.tenant, customer=customer, is_buyer=True)
        BaglogSalePrice.objects.create(tenant=self.tenant, variety=variety, price_per_baglog=Decimal("1000"), effective_from=timezone.localdate())
        order = create_baglog_order(tenant=self.tenant, customer_id=link.pk, user=self.owner, order_date=timezone.localdate(), note="", lines=[(variety.pk, 8)])
        confirm_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner)
        reservation = order.lines.get().reservations.get()
        reject_or_cancel_baglog_order(tenant=self.tenant, order_id=order.pk, user=self.owner, cancel=True)
        self.assertEqual(sum(BaglogReservationMovement.objects.filter(reservation=reservation).values_list("quantity_delta", flat=True)), 0)
        self.assertEqual(sum(BaglogRackStockMovement.objects.filter(allocation=allocation, rack=rack).values_list("quantity_delta", flat=True)), 10)

        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/sales/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Penjualan Baglog")
        self.assertContains(page, "Buat Pesanan Baglog")
        self.assertContains(page, "data-angka=\"rupiah\"", html=False)
        self.assertContains(page, 'id="baglog-order-modal"', html=False)
        self.assertContains(page, 'id="baglog-payment-modal"', html=False)
        self.client.force_login(self.other_owner)
        other_page = self.client.get("/production/baglog/sales/")
        self.assertEqual(other_page.status_code, 200)
        self.assertNotContains(other_page, order.order_number)
        self.assertNotContains(other_page, "Pembeli A")
        cross_tenant_post = self.client.post("/production/baglog/sales/", {"action": "confirm_order", "order_id": order.pk})
        self.assertEqual(cross_tenant_post.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.status, BaglogOrder.Status.CANCELLED)

    def test_baglog_sales_rejects_tenant_customer_and_variety_crossing(self):
        from ..domain.sales.baglog_orders import create_baglog_order

        variety = Variety.objects.create(tenant=self.tenant, name="Jenis Harga", code="jenis-harga")
        foreign_variety = Variety.objects.create(tenant=self.other_tenant, name="Jenis Asing Harga", code="jenis-asing-harga")
        customer = Customer.objects.create(name="Customer Tenant A")
        link = TenantCustomer.objects.create(tenant=self.tenant, customer=customer, is_buyer=True)
        BaglogSalePrice.objects.create(tenant=self.tenant, variety=variety, price_per_baglog=Decimal("1000"), effective_from=timezone.localdate())
        with self.assertRaisesMessage(ValueError, "bukan milik tenant"):
            create_baglog_order(tenant=self.tenant, customer_id=link.pk, user=self.owner, order_date=timezone.localdate(), note="", lines=[(foreign_variety.pk, 1)])
        with self.assertRaisesMessage(ValueError, "tidak ditemukan"):
            create_baglog_order(tenant=self.other_tenant, customer_id=link.pk, user=self.other_owner, order_date=timezone.localdate(), note="", lines=[(variety.pk, 1)])
        self.assertFalse(BaglogOrder.objects.exists())
        self.client.force_login(self.owner)
        price_response = self.client.post("/production/baglog/sales/", {
            "action": "save_price", "price-variety": variety.pk, "price-customer": "",
            "price-price_per_baglog": "1.500", "price-effective_from": timezone.localdate().isoformat(),
        })
        self.assertEqual(price_response.status_code, 302)
        self.assertEqual(BaglogSalePrice.objects.filter(tenant=self.tenant, variety=variety).count(), 2)
        order_response = self.client.post("/production/baglog/sales/", {
            "action": "create_order", "order-customer": link.pk,
            "order-order_date": timezone.localdate().isoformat(), "order-note": "",
            "lines-TOTAL_FORMS": "3", "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "10",
            "lines-0-variety": variety.pk, "lines-0-quantity": "5",
            "lines-1-variety": "", "lines-1-quantity": "",
            "lines-2-variety": "", "lines-2-quantity": "",
        })
        self.assertEqual(order_response.status_code, 302)
        self.assertEqual(BaglogOrder.objects.filter(tenant=self.tenant).count(), 1)

    def test_baglog_order_lines_use_shared_contextual_validation(self):
        from ..forms.sales.baglog import BaglogOrderLineFormSet

        variety = Variety.objects.create(tenant=self.tenant, name="Tiram Validasi", code="tiram-validasi")
        base = {
            "lines-TOTAL_FORMS": "2", "lines-INITIAL_FORMS": "0",
            "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "10",
        }

        partial = BaglogOrderLineFormSet({
            **base, "lines-0-variety": str(variety.pk), "lines-0-quantity": "",
            "lines-1-variety": "", "lines-1-quantity": "",
        }, prefix="lines", form_kwargs={"tenant": self.tenant})
        self.assertFalse(partial.is_valid())
        self.assertEqual(
            partial.forms[0].non_field_errors()[0],
            "Baris 1: Lengkapi jenis jamur dan jumlah, atau kosongkan baris ini.",
        )

        duplicate = BaglogOrderLineFormSet({
            **base, "lines-0-variety": str(variety.pk), "lines-0-quantity": "5",
            "lines-1-variety": str(variety.pk), "lines-1-quantity": "3",
        }, prefix="lines", form_kwargs={"tenant": self.tenant})
        self.assertFalse(duplicate.is_valid())
        self.assertEqual(
            duplicate.non_form_errors()[0],
            "Jenis jamur Tiram Validasi hanya boleh muncul satu kali dalam pesanan.",
        )

        empty = BaglogOrderLineFormSet({
            **base, "lines-0-variety": "", "lines-0-quantity": "",
            "lines-1-variety": "", "lines-1-quantity": "",
        }, prefix="lines", form_kwargs={"tenant": self.tenant})
        self.assertFalse(empty.is_valid())
        self.assertEqual(
            empty.non_form_errors()[0],
            "Tambahkan minimal satu jenis jamur dan jumlah baglog dalam pesanan.",
        )

    def test_rack_code_prefix_uses_first_two_letters_consistently(self):
        from ..models import rack_code_prefix

        self.assertEqual(rack_code_prefix(BaglogLocation.Kind.KUMBUNG, "Saya"), "KU-SA")
        self.assertEqual(rack_code_prefix(BaglogLocation.Kind.INCUBATION, "Équipe"), "IN-EQ")
        self.assertEqual(rack_code_prefix(BaglogLocation.Kind.INCUBATION, "Ruang 1"), "IN-RU")

    def test_rack_code_sequence_stops_at_999_without_partial_location(self):
        from ..models import next_rack_number

        BaglogRack.objects.create(
            tenant=self.tenant, location=BaglogLocation.objects.create(
                tenant=self.tenant, name="Teras Lama", kind=BaglogLocation.Kind.KUMBUNG,
            ), name="KU-TE999", code="KU-TE999", capacity=10,
        )
        self.assertEqual(next_rack_number(self.tenant.pk, "KU-TE"), 1000)
        self.client.force_login(self.owner)
        response = self.client.post("/production/baglog/kumbung/", {
            "action": "create_location_and_racks", "name": "Teras Baru", "kind": BaglogLocation.Kind.KUMBUNG,
            "racks-TOTAL_FORMS": "1", "racks-INITIAL_FORMS": "0",
            "racks-MIN_NUM_FORMS": "0", "racks-MAX_NUM_FORMS": "30",
            "racks-0-capacity": "10",
            "racks-0-DELETE": "",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(BaglogLocation.objects.filter(tenant=self.tenant, name="Teras Baru").exists())
        self.assertContains(response, "melebihi batas 999")

    def test_logging_auto_baglog_materials_use_configured_factor(self):
        from ..forms.production.logging import BaglogLoggingForm

        version, _ = self._make_mixing_recipe()
        batch = MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=100,
            total_cost=Decimal("1000"),
        )
        use = self.tenant.material_uses.get_or_create(code="baglog", defaults={"name": "Baglog"})[0]
        phase = self.tenant.material_phases.get_or_create(code="logging", defaults={"name": "Logging"})[0]
        majun = create_material(
            tenant=self.tenant, name="Majun", kind=Material.Kind.RAW, unit=self.unit,
            material_use=use, phases=[phase],
            follows_baglog_count=True, quantity_per_baglog=Decimal("0.005"),
        )
        tali = create_material(
            tenant=self.tenant, name="Tali Pengikat", kind=Material.Kind.RAW, unit=self.unit,
            material_use=use, phases=[phase],
            follows_baglog_count=True, quantity_per_baglog=Decimal("0.25"),
        )
        MaterialBalance.objects.create(
            material=majun, on_hand=Decimal("100"), average_unit_cost=Decimal("100"),
            inventory_value=Decimal("10000"),
        )
        MaterialBalance.objects.create(
            material=tali, on_hand=Decimal("100"), average_unit_cost=Decimal("50"),
            inventory_value=Decimal("5000"),
        )

        submitted = {
            "action": "save_logging", "process_date": timezone.localdate().isoformat(),
            "mixing_batch_id": str(batch.pk), "baglog_count": "40",
            "material_id_1": str(majun.pk), "material_qty_1": "",
            "material_id_2": str(tali.pk), "material_qty_2": "",
        }
        form = BaglogLoggingForm(submitted, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(
            {material.pk: quantity for material, quantity in form.material_lines},
            {majun.pk: Decimal("0.2000"), tali.pk: Decimal("10.0000")},
        )

        self.client.force_login(self.owner)
        page = self.client.get("/production/baglog/logging/")
        options = {item["id"]: item for item in page.context["material_picker_options"]}
        self.assertTrue(options[majun.pk]["follows_baglog_count"])
        self.assertEqual(options[majun.pk]["quantity_per_baglog"], "0.0050")
        self.assertTrue(options[tali.pk]["follows_baglog_count"])
        self.assertEqual(page.context["auto_baglog_materials"], ["Majun", "Tali Pengikat"])
        self.assertContains(page, "Majun, Tali Pengikat")
        self.assertContains(page, 'data-logging-auto-quantity="loggingQuantityLocked(row)', html=False)

        response = self.client.post("/production/baglog/logging/", {
            **submitted, "material_qty_1": "1", "material_qty_2": "2",
        })
        self.assertRedirects(response, "/production/baglog/logging/")
        record = BaglogLogging.objects.get(tenant=self.tenant)
        lines = {line.material_id: line for line in BaglogLoggingMaterial.objects.filter(logging=record)}
        self.assertEqual(lines[majun.pk].quantity, Decimal("0.2000"))
        self.assertEqual(lines[majun.pk].line_cost, Decimal("20.0000"))
        self.assertEqual(lines[tali.pk].quantity, Decimal("10.0000"))
        self.assertEqual(lines[tali.pk].line_cost, Decimal("500.0000"))
        self.assertEqual(record.material_cost, Decimal("520.0000"))
        self.assertEqual(record.cost_per_baglog, Decimal("13.0000"))
        movements = {
            movement.material_id: movement.quantity_delta
            for movement in MaterialMovement.objects.filter(
                kind=MaterialMovement.Kind.CONSUMPTION, note__contains=record.log_number,
            )
        }
        self.assertEqual(movements, {majun.pk: Decimal("-0.2000"), tali.pk: Decimal("-10.0000")})
