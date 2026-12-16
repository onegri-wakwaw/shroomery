"""Format angka, template, dan modal operasional."""

import shutil
import subprocess
from unittest import skipUnless

from .base import _TenantApplicationTestCase
from .base import *  # noqa: F401,F403


class UiAndFormattingTests(_TenantApplicationTestCase):

    def test_dark_theme_is_default_and_public_auth_pages_share_the_landing_identity(self):
        from pathlib import Path

        login = self.client.get("/accounts/login/")
        register = self.client.get("/register/")
        landing = self.client.get("/")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(register.status_code, 200)
        self.assertEqual(landing.status_code, 200)
        self.assertContains(login, "guest-auth-page")
        self.assertContains(register, "guest-auth-page")
        self.assertContains(login, "Kembali ke beranda")
        self.assertContains(register, "Kembali ke beranda")
        self.assertContains(landing, "landing-page")

        base = (Path(__file__).resolve().parents[1] / "templates/tenancy/base.html").read_text()
        sprite = (Path(__file__).resolve().parents[1] / "templates/tenancy/partials/icon_sprite.html").read_text()
        css = (Path(__file__).resolve().parents[1] / "static/tenancy/input.css").read_text()
        self.assertIn("if (theme !== 'light') document.documentElement.classList.add('dark')", base)
        self.assertIn("--violet: 123 104 255", css)
        self.assertIn(".guest-auth-page", css)
        self.assertIn(".guest-auth-card", css)
        self.assertIn("{% include 'tenancy/partials/icon_sprite.html' %}", base)
        self.assertIn('id="icon-mushroom"', sprite)

    def test_light_and_dark_theme_tokens_keep_text_and_form_fields_distinct(self):
        from pathlib import Path

        static_dir = Path(__file__).resolve().parent.parent / "static/tenancy"
        source = (static_dir / "input.css").read_text()
        built = (static_dir / "app.css").read_text()
        self.assertIn("--surface-input: 242 246 242", source)
        self.assertIn("--surface-input: 32 33 54", source)
        self.assertIn("--fg-subtle: 164 163 186", source)
        self.assertIn(".form-field::placeholder", source)
        self.assertIn("--surface-input:242 246 242", built)
        self.assertIn("--surface-input:32 33 54", built)
        self.assertIn("background-color:rgb(var(--surface-input))", built)
        self.assertIn("border-color:rgb(var(--line-strong))", built)

    def test_mixing_material_cost_estimate_uses_global_parser_and_updates_live(self):
        from pathlib import Path

        app_js = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        self.assertIn("rupiah:0", app_js)
        picker = app_js.split("Alpine.data('materialPicker'", 1)[1]
        self.assertIn("window.Angka.multiplyRounded(row.quantity,material.unit_cost)", picker)
        self.assertIn("multiplyRounded(left,right)", app_js)
        self.assertIn("recalculate(row,value)", picker)
        self.assertIn("@input=\"recalculate(row,$event.target.value)\"", (Path(__file__).resolve().parent.parent / "templates/tenancy/partials/material_picker_rows.html").read_text())
        picker_template = (Path(__file__).resolve().parent.parent / "templates/tenancy/partials/material_picker_rows.html").read_text()
        self.assertIn("@angka:input", picker_template)
        self.assertIn(':readonly="quantityLocked(row)"', picker_template)
        self.assertIn("quantityLocked(row)", picker)
        self.assertIn("row.materialId===String(recipe?.reference_material_id)", picker)
        self.assertIn("recipeBaseLines", picker)
        self.assertIn("(baseScaled*referenceValue+referenceBase/2n)/referenceBase", picker)
        self.assertIn('data-recipe-locked="quantityLocked(row)', picker_template)
        self.assertIn("qty-locked", picker_template)
        self.assertIn('data-cost-summary-value="formula"', (Path(__file__).resolve().parent.parent / "templates/tenancy/partials/production_cost_summary.html").read_text())
        self.assertIn("total ÷ ${quantity.toString()} ${quantityLabel}", picker)
        self.assertIn("(totalCost+quantity/2n)/quantity", picker)
        self.assertIn("trimDecimalZeros", app_js)
        self.assertIn("if(this.batchMode||this.loggingMode||this.sterilizationMode||this.inoculationMode)this.totalCost()", app_js)
        self.assertIn("if(this.loggingMode||this.sterilizationMode||this.inoculationMode)this.totalCost()", app_js)

    def test_sterilization_preview_rounds_scaled_cost_through_shared_rupiah_formatter(self):
        from pathlib import Path

        app_js = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        self.assertIn("roundScaled(value,scale)", app_js)
        self.assertIn("const display=value=>this.formatRupiah(window.Angka.roundScaled(value,4))", app_js)
        self.assertIn("this.updateCostSummary(root,{previous:inputCost,materials:materialCost*10000n,machine:null,total,quantity:good,quantityLabel:'baglog baik',goodLabel:'baglog baik'})", app_js)
        self.assertIn("const total=inputCost+materialCost*10000n", app_js)

    def test_shared_number_parser_accepts_decimal_dot_and_comma(self):
        from core.angka import parse_angka

        self.assertEqual(parse_angka("0.5"), Decimal("0.5"))
        self.assertEqual(parse_angka("0,5"), Decimal("0.5"))
        self.assertEqual(parse_angka("1.234"), Decimal("1234"))
        self.assertEqual(parse_angka("1,234"), Decimal("1.234"))

    def test_shared_number_format_removes_trailing_decimal_zeroes(self):
        cases = [
            (Decimal("1.2300"), "1,23"), (Decimal("1.0000"), "1"),
            (Decimal("0.0000"), "0"), (Decimal("12345.6700"), "12.345,67"),
            (Decimal("-0.5000"), "-0,5"), (Decimal("1000"), "1.000"),
            (Decimal("1234567.0000"), "1.234.567"),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(angka_ringkas(value), expected)

    def test_number_format_filter_is_safe_for_text_and_empty_values(self):
        self.assertEqual(angka_ringkas(None), "")
        self.assertEqual(angka_ringkas(""), "")
        self.assertEqual(angka_ringkas("teks bebas"), "teks bebas")
        self.assertEqual(rupiah("teks bebas"), "teks bebas")
        self.assertEqual(angka_ringkas(Decimal("-1234.5000")), "-1.234,5")

    def test_number_format_filter_is_idempotent_for_grouped_numbers(self):
        """Filter dua kali tidak boleh mengubah 1.234 menjadi 1,234."""
        for value in (Decimal("1000"), Decimal("1234"), Decimal("1234567")):
            with self.subTest(value=value):
                sekali = angka_ringkas(value)
                self.assertEqual(angka_ringkas(sekali), sekali)
        self.assertEqual(angka_ringkas(angka_ringkas(Decimal("1234"))), "1.234")
        self.assertEqual(angka_ringkas("0.500"), "0,5")

    def test_angka_input_currency_preset_keeps_two_decimals(self):
        from ..forms.angka import ANGKA_PRESETS, AngkaInput

        self.assertEqual(ANGKA_PRESETS["uang"], 2)
        widget = AngkaInput(preset="uang")
        self.assertEqual(widget.attrs["data-angka"], "uang")
        self.assertIn('value="1.234,5"', widget.render("amount", Decimal("1234.50")))
        with self.assertRaises(ValueError):
            AngkaInput(preset="preset-tidak-dikenal")

    def test_finance_journal_inputs_preserve_decimal_currency(self):
        from pathlib import Path

        templates = Path(__file__).resolve().parents[2]
        for name in ("finance/templates/finance/journal_form.html", "finance/templates/finance/opening_form.html"):
            contents = (templates / name).read_text()
            with self.subTest(template=name):
                self.assertIn('data-angka="uang"', contents)
                self.assertIn('value="{{ row.debit }}"', contents)
                self.assertIn('value="{{ row.credit }}"', contents)
                self.assertNotIn('row.debit|angka_ringkas', contents)
                self.assertNotIn('data-angka autocomplete', contents)

    def test_javascript_display_helpers_stay_inside_global_angka_wrapper(self):
        from pathlib import Path

        app_js = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        self.assertIn("uang:2", app_js)
        self.assertIn("formatInteger(value)", app_js)
        self.assertIn("window.Angka.formatInteger(targetCount)", app_js)
        self.assertNotIn("new Intl.NumberFormat('id-ID').format(", app_js)
        self.assertIn("window.Angka.format(preset.standard_baglog_count)", (Path(__file__).resolve().parent.parent / "templates/tenancy/production/inoculation.html").read_text())

    @skipUnless(shutil.which("node"), "Node.js tidak tersedia untuk tes wrapper angka.")
    def test_javascript_angka_wrapper_passes_golden_cases(self):
        from pathlib import Path

        app_js = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        script = """
const assert = require('assert');
const vm = require('vm');
const src = require('fs').readFileSync(0, 'utf8');
const start = src.indexOf('window.Angka={');
const end = src.indexOf('\\n};', start) + 3;
if (start < 0 || end < 3) throw new Error('Blok window.Angka tidak ditemukan.');
const sandbox = {window: {}, Intl, BigInt, String, Number, RegExp};
vm.createContext(sandbox);
vm.runInContext(src.slice(start, end), sandbox);
const A = sandbox.window.Angka;
const cases = [
  ['1234567.8900', null, '1.234.567,89'],
  ['1234.5', null, '1.234,5'],
  ['0.5000', null, '0,5'],
  ['-0.0000', null, '0'],
  ['-0.5000', null, '-0,5'],
  ['1000', null, '1.000'],
  ['1234.5678', 4, '1.234,5678'],
  ['1234.5678', 2, '1.234,57'],
  ['9.999', 2, '10'],
  ['0.005', 2, '0,01'],
  ['-9.999', 2, '-10'],
  ['1.2300', 2, '1,23'],
];
for (const [value, decimals, expected] of cases) {
  assert.strictEqual(A.format(value, decimals), expected, `format(${value}, ${decimals})`);
}
assert.strictEqual(A.formatInteger('1234.5'), '1.234');
assert.strictEqual(A.parse('1.234'), '1234');
assert.strictEqual(A.parse('1,5'), '1.5');
assert.strictEqual(A.parse('1234.5'), '1234.5');
assert.strictEqual(A.sanitizeInput('2.0000', 'rupiah'), '20000');
assert.strictEqual(A.sanitizeInput('25.00', 'rupiah'), '2500');
assert.strictEqual(A.sanitizeInput('1.234.567', 'int'), '1234567');
assert.strictEqual(A.sanitizeInput('1.234,5', 'uang'), '1234,5');
assert.strictEqual(A.sanitizeInput('-15000', 'selisih'), '-15000');
assert.strictEqual(A.sanitizeInput('', 'rupiah'), '');
"""
        result = subprocess.run(
            [shutil.which("node"), "-e", script],
            input=app_js, text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @skipUnless(shutil.which("node"), "Node.js tidak tersedia untuk tes wrapper angka.")
    def test_javascript_angka_input_wrapper_formats_typed_digits(self):
        """Regresi: mengetik digit kelima tidak boleh menyisakan digit pertama saja."""
        from pathlib import Path

        app_js = (Path(__file__).resolve().parent.parent / "static/tenancy/app.js").read_text()
        script = """
const assert = require('assert');
const vm = require('vm');
let src = require('fs').readFileSync(0, 'utf8');
src = src.replace(
  "import(cleaveUrl)",
  "Promise.resolve({formatNumeral: null})",
);
const makeInput = (preset, value = '') => {
  const listeners = {};
  return {
    dataset: {angka: preset},
    value,
    selectionEnd: value.length,
    addEventListener(type, handler) {
      (listeners[type] || (listeners[type] = [])).push(handler);
    },
    setSelectionRange(start, end) {
      this.selectionEnd = end ?? this.value.length;
    },
    dispatchEvent() { return true; },
    fire(type) { (listeners[type] || []).forEach(handler => handler({target: this})); },
  };
};
const boot = input => {
  const document = {
    documentElement: {},
    activeElement: input,
    addEventListener() {},
    matches() { return false; },
    querySelectorAll: selector => selector === '[data-angka]' ? [input] : [],
    querySelector: () => null,
    getElementById: () => null,
  };
  const sandbox = {
    window: {}, document,
    MutationObserver: class { observe() {} },
    CustomEvent: class { constructor(type) { this.type = type; } },
    console, Intl, BigInt, String, Number, RegExp, Math, Promise, setTimeout,
  };
  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);
  return input;
};
const typeInto = (input, keys) => {
  for (const key of keys) {
    if (key === 'BS') input.value = input.value.slice(0, -1);
    else input.value += key;
    input.selectionEnd = input.value.length;
    input.fire('input');
  }
  input.fire('blur');
  return input.value;
};
const currency = boot(makeInput('rupiah'));
assert.strictEqual(typeInto(currency, '20000'.split('')), '20.000');
const long = boot(makeInput('rupiah'));
assert.strictEqual(typeInto(long, '1234567'.split('')), '1.234.567');
const back = boot(makeInput('rupiah'));
typeInto(back, '20000'.split(''));
assert.strictEqual(typeInto(back, ['BS', 'BS']), '200');
assert.strictEqual(boot(makeInput('rupiah', '15000.0000')).value, '15.000');
assert.strictEqual(boot(makeInput('uang', '1234.50')).value, '1.234,5');
assert.strictEqual(boot(makeInput('qty', '1.5000')).value, '1,5');
const money = boot(makeInput('uang'));
assert.strictEqual(typeInto(money, '2000,50'.split('')), '2.000,5');
"""
        result = subprocess.run(
            [shutil.which("node"), "-e", script],
            input=app_js, text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_numeric_displays_use_global_number_filters(self):
        import re
        from pathlib import Path

        roots = (
            Path(__file__).resolve().parents[2] / "tenancy/templates",
            Path(__file__).resolve().parents[2] / "finance/templates",
        )
        raw_displays = (
            "{{ plan.max_users }}",
            "{{ variety.incubation_days }}",
            "{{ valid_count }}",
            "{{ error_count }}",
            "{{ active_variety_count }}",
            "{{ material_count }}",
            "{{ classified_material_count }}",
            "{{ unclassified_material_count }}",
            "{{ setup_checklist.completed_count }}",
            "{{ row.days_until_ready }}",
            "{{ machine.useful_life_months }}",
            "{{ journal_count }}",
            "{{ draft_count }}",
            "{{ metrics.materials }}",
            "{{ metrics.tenants }}",
        )
        for root in roots:
            for template_path in root.rglob("*.html"):
                contents = template_path.read_text()
                for token in raw_displays:
                    with self.subTest(template=template_path.name, token=token):
                        self.assertNotIn(token, contents)
                with self.subTest(template=template_path.name, token="|length"):
                    self.assertNotRegex(contents, r"\{\{[^}]*\|length\s*\}\}")

    def test_stock_value_metrics_render_as_indonesian_rupiah(self):
        self.client.force_login(self.owner)
        stock_page = self.client.get("/stock/materials/")
        dashboard_page = self.client.get("/workspace/")
        self.assertEqual(stock_page.status_code, 200)
        self.assertEqual(dashboard_page.status_code, 200)
        self.assertContains(stock_page, "Rp 15.000")
        self.assertContains(dashboard_page, "Rp 15.000")
        self.assertNotContains(stock_page, "15000.0000")
        self.assertNotContains(dashboard_page, "15000.0000")

    def test_rupiah_metric_format_has_thousands_separator_and_no_decimals(self):
        self.assertEqual(rupiah(Decimal("1234567.8900")), "Rp 1.234.568")
        self.assertEqual(rupiah(Decimal("0.0000")), "Rp 0")

    def test_metric_partial_formats_numeric_values_and_keeps_text_values(self):
        from django.template.loader import render_to_string
        html = render_to_string("tenancy/partials/metric.html", {"label": "Total", "value": Decimal("1234567.5000"), "detail": "Detail"})
        self.assertIn("1.234.567,5", html)
        self.assertNotIn("1234567.5000", html)
        html = render_to_string("tenancy/partials/metric.html", {"label": "Workspace", "value": "Kebun Satu", "detail": "Detail"})
        self.assertIn("Kebun Satu", html)

    def test_template_number_filters_are_registered_and_usable(self):
        from django.template import engines
        template = engines["django"].from_string("{% load number_format %}{{ value|angka_ringkas }}|{{ value|rupiah }}")
        self.assertEqual(template.render({"value": Decimal("1200.50")}), "1.200,5|Rp 1.201")

    def test_templates_do_not_use_inconsistent_builtin_number_formatters(self):
        from pathlib import Path

        templates = Path(__file__).resolve().parent.parent / "templates"
        for template_path in templates.rglob("*.html"):
            with self.subTest(template=template_path.relative_to(templates)):
                contents = template_path.read_text()
                self.assertNotIn("floatformat", contents)
                self.assertNotIn("intcomma", contents)

    def test_select_empty_option_is_translated_without_weakening_required_validation(self):
        from django import forms

        class SelectForm(forms.Form):
            required_choice = forms.ChoiceField(choices=[("", "---------"), ("a", "Pilihan A")])
            optional_choice = forms.ChoiceField(required=False, choices=[("", "---------"), ("a", "Pilihan A")])
            required_model = forms.ModelChoiceField(queryset=UnitOfMeasure.objects.all())
            optional_model = forms.ModelChoiceField(queryset=UnitOfMeasure.objects.all(), required=False)

        form = SelectForm()
        self.assertIn("Pilih…", str(form["required_choice"]))
        self.assertIn("Pilih…", str(form["optional_choice"]))
        self.assertIn("Pilih…", str(form["required_model"]))
        self.assertIn("Pilih…", str(form["optional_model"]))
        self.assertIn(" required", str(form["required_choice"]))
        self.assertNotIn(" required", str(form["optional_choice"]))
        self.assertIn(" required", str(form["required_model"]))
        self.assertNotIn(" required", str(form["optional_model"]))
        self.assertNotIn("---------", str(form))

    def test_operational_modal_numeric_fields_use_shared_formatter(self):
        from ..forms import MaterialForm, PlanForm
        from ..forms.production.machines import ProductionMachineForm
        from ..models import ProductionMachine

        material = Material(
            tenant=self.tenant, name="Serbuk uji", unit=self.unit,
            minimum_stock=Decimal("1.2300"), unit_price=Decimal("1234.5000"),
            quantity_per_baglog=Decimal("0.0050"),
        )
        material_form = MaterialForm(instance=material, tenant=self.tenant)
        self.assertIn('value="1,23"', str(material_form["minimum_stock"]))
        self.assertIn('data-angka="qty"', str(material_form["minimum_stock"]))
        self.assertIn('value="1.235"', str(material_form["unit_price"]))
        self.assertIn('data-angka="rupiah"', str(material_form["unit_price"]))
        self.assertIn('value="0,005"', str(material_form["quantity_per_baglog"]))
        self.assertIn('data-angka="qty"', str(material_form["quantity_per_baglog"]))

        plan_form = PlanForm(instance=Plan(monthly_price=Decimal("1234.00"), yearly_price=Decimal("0.00")))
        self.assertIn('value="1.234"', str(plan_form["monthly_price"]))
        self.assertIn('value="0"', str(plan_form["yearly_price"]))
        self.assertIn('data-angka="rupiah"', str(plan_form["monthly_price"]))

        machine = ProductionMachine(
            tenant=self.tenant, name="Mixer uji", category=ProductionMachine.Category.MIXER,
            motor_power_hp=Decimal("1.2300"), motor_efficiency_percent=Decimal("85.00"),
            throughput_baglogs_per_hour=Decimal("500.0000"), acquisition_cost=Decimal("0.0000"),
            residual_value=Decimal("0.0000"),
        )
        machine_form = ProductionMachineForm(instance=machine, tenant=self.tenant)
        self.assertIn('value="1,23"', str(machine_form["motor_power_hp"]))
        self.assertIn('value="85"', str(machine_form["motor_efficiency_percent"]))
        self.assertIn('data-angka="takaran"', str(machine_form["throughput_baglogs_per_hour"]))
        self.assertIn('type="date"', str(machine_form["acquisition_date"]))

        from ..forms.production.machines import MachineCostCalculatorForm
        calculator_form = MachineCostCalculatorForm(tenant=self.tenant)
        self.assertIn('data-angka="int"', str(calculator_form["baglog_quantity"]))

    def test_date_inputs_default_to_today_across_operational_forms(self):
        from ..forms.production.inoculation import InoculationRunForm
        from ..forms.production.logging import BaglogLoggingForm
        from ..forms.production.machines import MachineEnergyRateForm
        from ..forms.production.mixing import MixingBatchForm
        from ..forms.inventory.material_purchases import MaterialPurchaseForm
        from ..forms.production.sterilization import SterilizationRunForm

        today = timezone.localdate()
        forms_and_fields = [
            (MixingBatchForm(tenant=self.tenant), "process_date"),
            (BaglogLoggingForm(tenant=self.tenant), "process_date"),
            (SterilizationRunForm(tenant=self.tenant), "process_date"),
            (InoculationRunForm(tenant=self.tenant), "process_date"),
            (MaterialPurchaseForm(tenant=self.tenant), "purchase_date"),
            (MachineEnergyRateForm(tenant=self.tenant), "effective_from"),
        ]
        for form, field_name in forms_and_fields:
            with self.subTest(form=type(form).__name__):
                self.assertEqual(form[field_name].value(), today)

    def test_production_action_buttons_require_ready_work(self):
        self.client.force_login(self.owner)

        mixing_page = self.client.get("/production/baglog/mixing/")
        self.assertNotContains(mixing_page, 'data-modal-open="mixing-batch-modal"', html=False)
        self.assertNotContains(mixing_page, 'id="mixing-batch-modal"', html=False)
        self.assertContains(mixing_page, "Pengaturan Resep Mixing")

        logging_page = self.client.get("/production/baglog/logging/")
        self.assertNotContains(logging_page, 'data-modal-open="logging-batch-modal"', html=False)
        self.assertNotContains(logging_page, 'id="logging-batch-modal"', html=False)
        self.assertContains(logging_page, "Belum ada hasil Mixing yang siap dicatat ke Logging.")

    def test_mixing_page_is_nested_under_production_and_tenant_scoped(self):
        version, _ = self._make_mixing_recipe()
        MixingBatch.objects.create(
            tenant=self.tenant, recipe_version=version, estimated_baglog_count=50,
            material_cost=Decimal("12000"), machine_overhead=Decimal("500"),
            total_cost=Decimal("12500"), estimated_cost_per_baglog=Decimal("250"),
        )
        self.client.force_login(self.owner)
        response = self.client.get("/production/baglog/mixing/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Produksi Baglog")
        self.assertContains(response, "Riwayat Mixing")
        self.assertContains(response, "Mixing")
        self.assertEqual(response.context["breadcrumbs"], ["Produksi", "Produksi Baglog", "Mixing"])
        for heading in ("Tanggal", "Nomor Lot", "Sumber / Proses", "Jumlah Baglog", "Biaya Bahan", "Overhead Mesin", "HPP/baglog"):
            self.assertContains(response, heading, html=False)
        self.assertContains(response, "Rp 12.000")
        self.assertContains(response, "Rp 500")
        self.assertContains(response, "Rp 250")
        self.assertNotContains(response, 'data-modal-open="mixing-batch-modal"', html=False)
        self.assertNotContains(response, 'id="mixing-batch-modal"', html=False)
        navigation = response.context["nav_features"]
        baglog_menu = next(item for item in navigation if item["feature"].code == "production-baglog")
        self.assertEqual([child["feature"].code for child in baglog_menu["children"]], ["mixing", "logging", "sterilization", "inoculation", "production-overhead", "hpp-report"])
        self.client.force_login(self.other_owner)
        self.assertEqual(self.client.get("/production/baglog/mixing/").status_code, 200)
        stranger = self.User.objects.create_user("mixing-stranger", password="SecurePass123!")
        self.client.force_login(stranger)
        self.assertEqual(self.client.get("/production/baglog/mixing/").status_code, 403)

    def test_generic_operational_forms_render_inside_modal(self):
        self.client.force_login(self.owner)
        response = self.client.get("/settings/users/new/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<dialog id="operational-form-modal"', html=False)
        self.assertContains(response, "showModal()", html=False)

    def test_material_phase_checkboxes_are_grouped_and_modal_has_close_button(self):
        self.client.force_login(self.owner)
        response = self.client.get("/stock/materials/new/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fase produksi", html=False)
        self.assertContains(response, 'name="production_phases"', html=False)
        self.assertContains(response, "sm:grid-cols-2", html=False)
        self.assertContains(response, 'data-modal-close', html=False)
        self.assertNotContains(response, "javascript:history.back()", html=False)

    def test_global_modal_uses_one_scroll_area_with_fixed_header_and_footer(self):
        from pathlib import Path

        self.client.force_login(self.owner)
        response = self.client.get("/settings/users/new/")
        self.assertContains(response, 'popover="manual"', html=False)
        self.assertContains(response, 'class="mp-form-dialog"', html=False)
        self.assertContains(response, 'id="operational-form-modal"', html=False)

        base = Path(__file__).resolve().parent.parent
        js = (base / "static/tenancy/app.js").read_text()
        self.assertIn("prepareModalLayout", js)
        self.assertIn("mp-form-dialog__scroll-body", js)
        self.assertIn("mp-form-dialog__header", js)
        self.assertIn("mp-form-dialog__footer", js)
        self.assertIn("hasAttribute('data-validation-conditional')", js)
        self.assertIn("MPToast?.bringToFront()", js)
        self.assertIn("!error.hidden", js)
        self.assertIn("error.textContent.trim()", js)
        self.assertIn("parentFields.length === 1 ? parentFields[0]", js)

        css = (base / "static/tenancy/app.css").read_text()

        import re

        def rule_bodies(selector):
            bodies = [m.group(1) for m in re.finditer(re.escape(selector) + r"\{([^}]*)\}", css)]
            self.assertTrue(bodies, f"selector {selector} tidak ditemukan di app.css")
            return bodies

        def any_rule_has(selector, *declarations):
            return any(
                all(declaration in body for declaration in declarations)
                for body in rule_bodies(selector)
            )

        # Lebar seragam 900px di desktop; header/footer tetap, hanya isi
        # bergulir. Deklarasi dice per deklarasi karena minifier boleh
        # mengurutkan/memadatkan properti secara bebas.
        self.assertTrue(any_rule_has(".mp-form-dialog", "width:min(92vw,900px)"))
        self.assertTrue(any_rule_has(
            ".mp-form-dialog[open]", "display:flex", "flex-direction:column", "overflow:hidden",
        ))
        # Gulir vertikal saja pada body (v4 memadatkan menjadi "overflow:hidden auto").
        self.assertTrue(any_rule_has(".mp-form-dialog__scroll-body", "min-height:0", "auto"))
        # Toast memakai popover, jadi posisinya harus dipaksa.
        self.assertTrue(any_rule_has(".mp-toast-host", "position:fixed!important"))
        self.assertTrue(any_rule_has(".mp-toast-host", "z-index:2147483000!important"))

    def test_generic_form_validation_error_uses_persistent_tooltip_markup(self):
        from django.template.loader import render_to_string
        from django import forms

        class InvalidForm(forms.Form):
            email = forms.EmailField()

        form = InvalidForm(data={"email": "alamat-tidak-valid"})
        self.assertFalse(form.is_valid())
        from django.test import RequestFactory
        request = RequestFactory().get("/settings/users/new/")
        request.user = self.owner
        html = render_to_string("tenancy/form_page.html", {
            "form": form, "page_title": "Form uji", "breadcrumbs": ["Uji"],
            "submit_label": "Simpan",
        }, request=request)
        self.assertIn('class="field-error-tooltip" role="alert"', html)
        self.assertIn('id="operational-form-modal"', html)
