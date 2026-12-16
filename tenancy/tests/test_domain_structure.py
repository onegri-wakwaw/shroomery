"""Tes struktur paket domain baru dan jalur impor kompatibilitas."""

import unittest


class DomainPackageStructureTests(unittest.TestCase):
    def test_domain_import_paths_keep_existing_public_names(self):
        from tenancy.domain.baglog_cogs import invoice_totals as legacy_invoice_totals
        from tenancy.domain.baglog_racks import move_baglog_to_rack as legacy_move_baglog
        from tenancy.domain.baglog_sales import create_baglog_order as legacy_create_order
        from tenancy.domain.hpp_report import build_report as legacy_build_report
        from tenancy.domain.inoculation_runs import create_inoculation_run as legacy_inoculation
        from tenancy.domain.logging_batches import create_baglog_logging as legacy_logging
        from tenancy.domain.machine_costs import machine_cost_preview as legacy_machine_cost
        from tenancy.domain.material_filters import sterilization_materials as legacy_material_filter
        from tenancy.domain.material_import import confirm_import as legacy_material_import
        from tenancy.domain.material_rules import baglog_quantity_for_material as legacy_material_rule
        from tenancy.domain.material_stock import post_material_movement as legacy_material_stock
        from tenancy.domain.mixing_batches import create_mixing_batch as legacy_mixing
        from tenancy.domain.months import parse_month as legacy_parse_month
        from tenancy.domain.overhead import close_overhead_month as legacy_close_overhead
        from tenancy.domain.purchases import receive_purchase as legacy_receive_purchase
        from tenancy.domain.sterilization_runs import create_sterilization_run as legacy_sterilization
        from tenancy.domain.tenant_purge import purge_tenant_graph as legacy_purge

        from tenancy.domain.inventory.baglog import move_baglog_to_rack
        from tenancy.domain.inventory.material_filters import sterilization_materials
        from tenancy.domain.inventory.material_import import confirm_import
        from tenancy.domain.inventory.material_rules import baglog_quantity_for_material
        from tenancy.domain.inventory.material_stock import post_material_movement
        from tenancy.domain.inventory.material_purchases import receive_purchase
        from tenancy.domain.production.inoculation import create_inoculation_run
        from tenancy.domain.production.logging import create_baglog_logging
        from tenancy.domain.production.machines import machine_cost_preview
        from tenancy.domain.production.mixing import create_mixing_batch
        from tenancy.domain.production.overhead import close_overhead_month
        from tenancy.domain.production.sterilization import create_sterilization_run
        from tenancy.domain.reports.hpp import build_report
        from tenancy.domain.reports.periods import parse_month
        from tenancy.domain.sales.baglog_costs import invoice_totals
        from tenancy.domain.sales.baglog_orders import create_baglog_order
        from tenancy.domain.tenants.purge import purge_tenant_graph

        legacy_and_current = (
            (legacy_invoice_totals, invoice_totals),
            (legacy_move_baglog, move_baglog_to_rack),
            (legacy_create_order, create_baglog_order),
            (legacy_build_report, build_report),
            (legacy_inoculation, create_inoculation_run),
            (legacy_logging, create_baglog_logging),
            (legacy_machine_cost, machine_cost_preview),
            (legacy_material_filter, sterilization_materials),
            (legacy_material_import, confirm_import),
            (legacy_material_rule, baglog_quantity_for_material),
            (legacy_material_stock, post_material_movement),
            (legacy_mixing, create_mixing_batch),
            (legacy_parse_month, parse_month),
            (legacy_close_overhead, close_overhead_month),
            (legacy_receive_purchase, receive_purchase),
            (legacy_sterilization, create_sterilization_run),
            (legacy_purge, purge_tenant_graph),
        )
        for legacy, current in legacy_and_current:
            with self.subTest(name=current.__name__):
                self.assertIs(legacy, current)

    def test_form_import_paths_keep_existing_public_classes(self):
        from tenancy.forms.inoculation import (
            InoculationPresetForm as LegacyInoculationPresetForm,
            InoculationRunForm as LegacyInoculationRunForm,
        )
        from tenancy.forms.logging import BaglogLoggingForm as LegacyLoggingForm
        from tenancy.forms.mixing import (
            MixingBatchForm as LegacyMixingBatchForm,
            MixingRecipeForm as LegacyMixingRecipeForm,
        )
        from tenancy.forms.overhead import ProductionOverheadItemForm as LegacyOverheadForm
        from tenancy.forms.rack import (
            BaglogLocationForm as LegacyLocationForm,
            BaglogMoveForm as LegacyMoveForm,
            BaglogMoveToKumbungForm as LegacyKumbungMoveForm,
            BaglogRackEntryForm as LegacyRackEntryForm,
            BaglogRackEntryFormSet as LegacyRackEntryFormSet,
        )
        from tenancy.forms.sterilization import SterilizationRunForm as LegacySterilizationForm
        from tenancy.forms.baglog_sales import (
            BaglogFulfillmentForm as LegacyFulfillmentForm,
            BaglogInvoiceChoiceForm as LegacyInvoiceChoiceForm,
            BaglogOrderDecisionForm as LegacyOrderDecisionForm,
            BaglogOrderForm as LegacyOrderForm,
            BaglogOrderLineForm as LegacyOrderLineForm,
            BaglogOrderLineFormSet as LegacyOrderLineFormSet,
            BaglogPaymentForm as LegacySalesPaymentForm,
            BaglogPriceForm as LegacyPriceForm,
        )
        from tenancy.forms.machine import (
            MachineCostCalculatorForm as LegacyCalculatorForm,
            MachineEnergyRateForm as LegacyRateForm,
            ProductionMachineForm as LegacyMachineForm,
        )
        from tenancy.forms.purchase import (
            MaterialPurchaseForm as LegacyPurchaseForm,
            MaterialPurchaseLineForm as LegacyPurchaseLineForm,
            MaterialPurchasePaymentForm as LegacyPaymentForm,
        )
        from tenancy.forms.production.machines import (
            MachineCostCalculatorForm,
            MachineEnergyRateForm,
            ProductionMachineForm,
        )
        from tenancy.forms.inventory.material_purchases import (
            MaterialPurchaseForm,
            MaterialPurchaseLineForm,
            MaterialPurchasePaymentForm,
        )
        from tenancy.forms.production.inoculation import InoculationPresetForm, InoculationRunForm
        from tenancy.forms.production.logging import BaglogLoggingForm
        from tenancy.forms.production.mixing import MixingBatchForm, MixingRecipeForm
        from tenancy.forms.production.overhead import ProductionOverheadItemForm
        from tenancy.forms.production.sterilization import SterilizationRunForm
        from tenancy.forms.inventory.baglog import (
            BaglogLocationForm, BaglogMoveForm, BaglogMoveToKumbungForm,
            BaglogRackEntryForm, BaglogRackEntryFormSet,
        )
        from tenancy.forms.sales.baglog import (
            BaglogFulfillmentForm, BaglogInvoiceChoiceForm, BaglogOrderDecisionForm,
            BaglogOrderForm, BaglogOrderLineForm, BaglogOrderLineFormSet,
            BaglogPaymentForm, BaglogPriceForm,
        )

        self.assertIs(LegacyInoculationPresetForm, InoculationPresetForm)
        self.assertIs(LegacyInoculationRunForm, InoculationRunForm)
        self.assertIs(LegacyLoggingForm, BaglogLoggingForm)
        self.assertIs(LegacyMixingBatchForm, MixingBatchForm)
        self.assertIs(LegacyMixingRecipeForm, MixingRecipeForm)
        self.assertIs(LegacyOverheadForm, ProductionOverheadItemForm)
        self.assertIs(LegacyLocationForm, BaglogLocationForm)
        self.assertIs(LegacyMoveForm, BaglogMoveForm)
        self.assertIs(LegacyKumbungMoveForm, BaglogMoveToKumbungForm)
        self.assertIs(LegacyRackEntryForm, BaglogRackEntryForm)
        self.assertIs(LegacyRackEntryFormSet, BaglogRackEntryFormSet)
        self.assertIs(LegacySterilizationForm, SterilizationRunForm)
        self.assertIs(LegacyFulfillmentForm, BaglogFulfillmentForm)
        self.assertIs(LegacyInvoiceChoiceForm, BaglogInvoiceChoiceForm)
        self.assertIs(LegacyOrderDecisionForm, BaglogOrderDecisionForm)
        self.assertIs(LegacyOrderForm, BaglogOrderForm)
        self.assertIs(LegacyOrderLineForm, BaglogOrderLineForm)
        self.assertIs(LegacyOrderLineFormSet, BaglogOrderLineFormSet)
        self.assertIs(LegacySalesPaymentForm, BaglogPaymentForm)
        self.assertIs(LegacyPriceForm, BaglogPriceForm)
        self.assertIs(LegacyCalculatorForm, MachineCostCalculatorForm)
        self.assertIs(LegacyRateForm, MachineEnergyRateForm)
        self.assertIs(LegacyMachineForm, ProductionMachineForm)
        self.assertIs(LegacyPurchaseForm, MaterialPurchaseForm)
        self.assertIs(LegacyPurchaseLineForm, MaterialPurchaseLineForm)
        self.assertIs(LegacyPaymentForm, MaterialPurchasePaymentForm)
