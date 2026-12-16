"""Bahan, stok, pembelian, dan impor bahan."""

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class MaterialTests(_TenantApplicationTestCase):

    def test_material_use_options_are_tenant_scoped_and_material_form_omits_active(self):
        from ..forms import MaterialForm
        for code, name in MaterialUse.Kind.choices:
            MaterialUse.objects.create(tenant=self.tenant, code=code, name=name)
        for code, name in MaterialPhase.Code.choices:
            MaterialPhase.objects.create(tenant=self.tenant, code=code, name=name)
        other_use = MaterialUse.objects.create(tenant=self.other_tenant, code="baglog", name="Baglog")
        form = MaterialForm(tenant=self.tenant)
        self.assertEqual(set(form.fields["material_use"].queryset.values_list("code", flat=True)), {"baglog", "seed", "both"})
        self.assertNotIn("is_active", form.fields)
        self.assertFalse(form.fields["material_use"].required)
        self.assertEqual(set(form.fields["production_phases"].queryset.values_list("code", flat=True)), {"mixing", "logging", "sterilization", "inoculation"})
        self.assertFalse(form.fields["production_phases"].required)
        self.assertNotIn(other_use, form.fields["material_use"].queryset)

    def test_material_form_accepts_per_baglog_rule_only_for_logging_raw_material(self):
        from ..forms import MaterialForm

        use = MaterialUse.objects.create(tenant=self.tenant, code="baglog", name="Baglog")
        logging_phase = MaterialPhase.objects.create(tenant=self.tenant, code="logging", name="Logging")
        mixing_phase = MaterialPhase.objects.create(tenant=self.tenant, code="mixing", name="Mixing")
        data = {
            "name": "Tali Baglog", "kind": Material.Kind.RAW, "unit": str(self.unit.pk),
            "material_use": str(use.pk), "production_phases": [str(logging_phase.pk)],
            "follows_baglog_count": "on", "quantity_per_baglog": "0,25",
            "minimum_stock": "0", "unit_price": "0",
        }
        form = MaterialForm(data, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        material = form.save()
        self.assertEqual(set(material.production_phases.values_list("code", flat=True)), {"logging"})
        self.assertTrue(material.follows_baglog_count)
        self.assertEqual(material.quantity_per_baglog, Decimal("0.2500"))

        invalid = {**data, "name": "Cincin Salah Fase", "production_phases": [str(mixing_phase.pk)]}
        form = MaterialForm(invalid, tenant=self.tenant)
        self.assertFalse(form.is_valid())
        self.assertIn("follows_baglog_count", form.errors)

    def test_material_can_be_used_in_inoculation_and_logging(self):
        from ..forms import MaterialForm
        from ..domain.inventory.material_filters import inoculation_materials, logging_materials

        use = MaterialUse.objects.create(tenant=self.tenant, code="both", name="Keduanya")
        inoculation = MaterialPhase.objects.create(tenant=self.tenant, code="inoculation", name="Inokulasi")
        logging = MaterialPhase.objects.create(tenant=self.tenant, code="logging", name="Logging")
        form = MaterialForm({
            "name": "Majun", "kind": Material.Kind.SUPPORT, "unit": str(self.unit.pk),
            "material_use": str(use.pk),
            "production_phases": [str(inoculation.pk), str(logging.pk)],
            "minimum_stock": "0", "unit_price": "0",
        }, tenant=self.tenant)
        self.assertTrue(form.is_valid(), form.errors)
        material = form.save()
        self.assertEqual(material.kind, Material.Kind.SUPPORT)
        self.assertEqual(material.production_phase_codes, {"inoculation", "logging"})
        self.assertEqual(set(inoculation_materials(self.tenant)), {material})
        self.assertEqual(set(logging_materials(self.tenant)), {material})

    def test_material_seed_variety_mapping_is_tenant_scoped_and_inoculation_locks_match(self):
        from ..forms.production.inoculation import InoculationRunForm

        use = self.tenant.material_uses.create(code="baglog", name="Baglog")
        phase = self.tenant.material_phases.create(code="inoculation", name="Inokulasi")
        white = Variety.objects.create(tenant=self.tenant, name="Tiram Putih", code="tiram-putih")
        brown = Variety.objects.create(tenant=self.tenant, name="Tiram Coklat", code="tiram-coklat")
        mapped = create_material(tenant=self.tenant, name="Bibit F2 Tiram Putih", unit=self.unit, material_use=use, phases=[phase], seed_variety=white)
        generic = create_material(tenant=self.tenant, name="Bibit F2 Umum", unit=self.unit, material_use=use, phases=[phase])
        self.assertEqual(list(white.seed_materials.all()), [mapped])
        form = InoculationRunForm(tenant=self.tenant)
        white_field = form[f"seed_material_{white.pk}"]
        brown_field = form[f"seed_material_{brown.pk}"]
        self.assertEqual(white_field.value(), str(mapped.pk))
        self.assertEqual(white_field.field.widget.attrs["data-seed-locked"], "true")
        self.assertEqual(white_field.field.widget.attrs.get("disabled"), "disabled")
        rendered = str(white_field)
        self.assertIn('disabled="disabled"', rendered)
        self.assertIn(f'value="{mapped.pk}" selected', rendered)
        self.assertNotIn(generic.name, rendered)
        self.assertEqual([key for key, _ in white_field.field.choices if key], [str(mapped.pk)])
        self.assertNotIn("data-seed-locked", brown_field.field.widget.attrs)
        self.assertIn((str(generic.pk), generic.name), brown_field.field.choices)
        other_variety = Variety.objects.create(tenant=self.other_tenant, name="Jenis Asing", code="jenis-asing")
        with self.assertRaisesMessage(ValueError, "tenant yang sama"):
            create_material(tenant=self.tenant, name="Bibit Asing", unit=self.unit, material_use=use, phases=[phase], seed_variety=other_variety)

    def test_material_rejects_cross_tenant_use_classification(self):
        other_use = MaterialUse.objects.create(tenant=self.other_tenant, code="baglog", name="Baglog")
        material = Material(tenant=self.tenant, name="Bahan silang", unit=self.unit, material_use=other_use)
        with self.assertRaises(ValueError):
            material.save()

    def test_material_import_template_and_preview_include_use_and_phase(self):
        for code, name in MaterialUse.Kind.choices:
            MaterialUse.objects.create(tenant=self.tenant, code=code, name=name)
        for code, name in MaterialPhase.Code.choices:
            MaterialPhase.objects.create(tenant=self.tenant, code=code, name=name)
        content = make_template(self.tenant)
        self.assertTrue(content.startswith(b"PK"))
        workbook = load_workbook(BytesIO(content))
        sheet = workbook["Bahan"]
        self.assertEqual(len(sheet.data_validations.dataValidation), 5)
        validation_ranges = {validation.sqref.__str__(): validation.formula1 for validation in sheet.data_validations.dataValidation}
        self.assertIn("B2:B1001", validation_ranges)
        self.assertIn("C2:C1001", validation_ranges)
        self.assertIn("G2:G1001", validation_ranges)
        self.assertIn("H2:H1001", validation_ranges)
        self.assertIn("I2:I1001", validation_ranges)
        self.assertIn("Referensi", workbook.sheetnames)

    def test_material_import_is_tenant_scoped_and_posts_opening_stock(self):
        from finance.services import initialize_tenant
        from ..models import MaterialUse, MaterialPhase

        initialize_tenant(self.tenant, user=self.owner, year=timezone.localdate().year)
        for code, name in MaterialUse.Kind.choices:
            MaterialUse.objects.get_or_create(tenant=self.tenant, code=code, defaults={"name": name})
        for code, name in MaterialPhase.Code.choices:
            MaterialPhase.objects.get_or_create(tenant=self.tenant, code=code, defaults={"name": name})
        content = self._material_excel([["Dedak impor", "Bahan baku", "kg", 1, 2500, 10, "", ""]])
        upload = SimpleUploadedFile("materials.xlsx", content)
        rows = preview_workbook(upload, self.tenant)
        self.assertEqual(rows[0]["errors"], [])
        imported = confirm_import(sign_preview(rows, self.tenant), self.tenant, self.owner)
        self.assertEqual(len(imported), 1)
        material = imported[0]
        self.assertEqual(material.balance.on_hand, Decimal("10"))
        self.assertEqual(material.balance.inventory_value, Decimal("25000"))
        self.assertEqual(MaterialMovement.objects.get(material=material).kind, MaterialMovement.Kind.OPENING)
        with self.assertRaises(ValueError):
            confirm_import(sign_preview(rows, self.tenant), self.other_tenant, self.other_owner)

    def test_material_import_accepts_two_phases(self):
        for code, name in MaterialUse.Kind.choices:
            MaterialUse.objects.get_or_create(tenant=self.tenant, code=code, defaults={"name": name})
        for code, name in MaterialPhase.Code.choices:
            MaterialPhase.objects.get_or_create(tenant=self.tenant, code=code, defaults={"name": name})
        content = self._material_excel([[
            "Majun impor", "Bahan pendukung", "kg", 0, 100, 0,
            "Keduanya", "Inokulasi", "Logging",
        ]])
        rows = preview_workbook(SimpleUploadedFile("materials.xlsx", content), self.tenant)
        self.assertEqual(rows[0]["errors"], [])
        self.assertEqual(rows[0]["phase_label"], "Inokulasi, Logging")
        imported = confirm_import(sign_preview(rows, self.tenant), self.tenant, self.owner)
        self.assertEqual(imported[0].production_phase_codes, {"inoculation", "logging"})

    def test_material_import_preview_is_available_to_operator_but_confirmation_is_not(self):
        operator = self.User.objects.create_user("operator", password="SecurePass123!")
        Membership.objects.create(user=operator, tenant=self.tenant, role=Membership.Role.OPERATOR)
        for code, name in MaterialUse.Kind.choices:
            MaterialUse.objects.get_or_create(tenant=self.tenant, code=code, defaults={"name": name})
        for code, name in MaterialPhase.Code.choices:
            MaterialPhase.objects.get_or_create(tenant=self.tenant, code=code, defaults={"name": name})
        self.client.force_login(operator)
        template_response = self.client.get("/stock/materials/import/template/")
        preview_response = self.client.post("/stock/materials/import/", {"file": SimpleUploadedFile("materials.xlsx", self._material_excel([["Bahan", "Bahan baku", "kg", 0, 100, 2, "", ""]]))})
        confirm_response = self.client.post("/stock/materials/import/confirm/")
        self.assertEqual(template_response.status_code, 200)
        self.assertEqual(preview_response.status_code, 200)
        self.assertEqual(confirm_response.status_code, 403)
        self.assertTrue(preview_response.context["can_confirm_import"] is False)

    def test_material_create_form_has_opening_stock_before_minimum_and_price_and_posts_ledger(self):
        from finance.services import initialize_tenant

        initialize_tenant(self.tenant, user=self.owner, year=timezone.localdate().year)
        for code, name in MaterialUse.Kind.choices:
            MaterialUse.objects.create(tenant=self.tenant, code=code, name=name)
        for code, name in MaterialPhase.Code.choices:
            MaterialPhase.objects.create(tenant=self.tenant, code=code, name=name)
        self.client.force_login(self.owner)
        form_response = self.client.get("/stock/materials/new/")
        self.assertEqual(form_response.status_code, 200)
        self.assertEqual(list(form_response.context["form"].fields), ["name", "kind", "unit", "material_use", "production_phases", "seed_variety", "follows_baglog_count", "quantity_per_baglog", "opening_stock", "minimum_stock", "unit_price"])
        self.assertContains(form_response, "Jumlah Stock Awal")
        self.assertNotContains(form_response, "Aktif")
        response = self.client.post("/stock/materials/new/", {
            "name": "Dedak Awal", "kind": Material.Kind.RAW, "unit": self.unit.pk,
            "material_use": "", "opening_stock": "12,5",
            "minimum_stock": "2", "unit_price": "3500",
        })
        self.assertEqual(response.status_code, 302)
        material = Material.objects.get(tenant=self.tenant, name="Dedak Awal")
        self.assertEqual(material.balance.on_hand, Decimal("12.5"))
        self.assertEqual(material.balance.average_unit_cost, Decimal("3500"))
        opening = MaterialMovement.objects.get(material=material)
        self.assertEqual(opening.kind, MaterialMovement.Kind.OPENING)
        self.assertEqual(opening.quantity_delta, Decimal("12.5"))
        self.assertEqual(opening.unit_cost, Decimal("3500"))

    def test_stock_movement_material_choices_are_restricted_to_active_tenant_materials(self):
        from ..forms import StockMovementForm

        inactive = Material.objects.create(
            tenant=self.tenant, name="Bahan Nonaktif", kind=Material.Kind.RAW,
            unit=self.unit, is_active=False,
        )
        other_unit = UnitOfMeasure.objects.create(tenant=self.other_tenant, code="kg", name="Kilogram")
        other_material = Material.objects.create(
            tenant=self.other_tenant, name="Bahan Tenant Lain", kind=Material.Kind.RAW,
            unit=other_unit,
        )
        form = StockMovementForm(tenant=self.tenant)
        choices = set(form.fields["material"].queryset.values_list("pk", flat=True))
        self.assertIn(self.material.pk, choices)
        self.assertNotIn(inactive.pk, choices)
        self.assertNotIn(other_material.pk, choices)

    def test_inbound_and_outbound_stock_transaction(self):
        self.client.force_login(self.owner)
        response = self.client.post("/stock/materials/movement/", {
            "material": self.material.id, "kind": MaterialMovement.Kind.PURCHASE,
            "quantity_delta": "3", "unit_cost": "4000", "note": "Pembelian test",
        })
        self.assertEqual(response.status_code, 302)
        self.material.balance.refresh_from_db()
        self.assertEqual(self.material.balance.on_hand, Decimal("8.0000"))
        self.assertEqual(self.material.balance.average_unit_cost, Decimal("3375.00000000"))
        self.assertEqual(self.material.balance.inventory_value, Decimal("27000.00000000"))
