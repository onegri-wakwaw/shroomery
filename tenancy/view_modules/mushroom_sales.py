"""Halaman tenant Penjualan Jamur Segar: harga, tagihan, pembayaran, dan write-off."""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from core.angka import format_angka

from ..domain.reports.periods import month_label, month_value, parse_month
from ..domain.sales.mushroom_sales import (
    create_mushroom_invoice, invoice_balance, invoice_totals, mushroom_month_summary,
    mushroom_monthly_recap, mushroom_sales_metrics, mushroom_stock_rows,
    record_mushroom_payment, record_mushroom_write_off,
)
from ..forms.sales.mushroom import (
    MushroomBaglogRetirementForm, MushroomInvoiceChoiceForm, MushroomInvoiceForm,
    MushroomInvoiceLineFormSet, MushroomPaymentForm, MushroomPriceForm,
    MushroomSpoilageForm,
)
from ..models import Membership, MushroomInvoice, MushroomSalePrice, MushroomWriteOff
from ..services import feature_enabled
from .access import tenant_required


@login_required
@tenant_required
def mushroom_invoice(request):
    """Kelola harga jual, tagihan langsung, pembayaran, dan write-off jamur segar."""
    tenant = request.tenant
    if not feature_enabled(tenant, "mushroom-invoice"):
        return HttpResponseForbidden("Fitur Penjualan Jamur Segar belum aktif untuk tenant ini.")

    membership = Membership.objects.filter(user=request.user, tenant=tenant, is_active=True).first()
    can_manage = request.user.is_superuser or bool(membership and membership.role in {
        Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER,
    })

    price_form = MushroomPriceForm(
        tenant=tenant, initial={"effective_from": timezone.localdate()},
    )
    invoice_form = MushroomInvoiceForm(
        tenant=tenant, initial={"invoice_date": timezone.localdate()},
    )
    line_formset = MushroomInvoiceLineFormSet(prefix="lines", form_kwargs={"tenant": tenant})
    payment_form = MushroomPaymentForm(initial={"payment_date": timezone.localdate()})
    invoice_choice_form = MushroomInvoiceChoiceForm(tenant=tenant)
    spoilage_form = MushroomSpoilageForm(tenant=tenant)
    retirement_form = MushroomBaglogRetirementForm(tenant=tenant)
    modal_open = ""

    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden("Peran Anda tidak dapat mengelola Penjualan Jamur Segar.")
        action = request.POST.get("action", "")
        if action == "save_price":
            price_form = MushroomPriceForm(request.POST, tenant=tenant)
            if price_form.is_valid():
                data = price_form.cleaned_data
                MushroomSalePrice.objects.create(
                    tenant=tenant, variety=data["variety"], customer=data["customer"],
                    price_per_kg=data["price_per_kg"], effective_from=data["effective_from"],
                )
                messages.success(request, "Harga jamur segar berhasil ditambahkan.")
                return redirect("mushroom-invoice")
            modal_open = "price"
        elif action == "create_invoice":
            invoice_form = MushroomInvoiceForm(request.POST, tenant=tenant)
            line_formset = MushroomInvoiceLineFormSet(
                request.POST, prefix="lines", form_kwargs={"tenant": tenant},
            )
            if invoice_form.is_valid() and line_formset.is_valid():
                lines = [
                    {
                        "allocation_id": form.cleaned_data["allocation"].pk,
                        "quantity_kg": form.cleaned_data["quantity_kg"],
                        "unit_price": form.cleaned_data.get("unit_price"),
                    }
                    for form in line_formset.forms
                    if form.cleaned_data.get("allocation")
                ]
                try:
                    invoice = create_mushroom_invoice(
                        tenant=tenant,
                        customer_id=invoice_form.cleaned_data["customer"].pk,
                        user=request.user,
                        invoice_date=invoice_form.cleaned_data["invoice_date"],
                        lines=lines,
                        note=invoice_form.cleaned_data["note"],
                    )
                except ValueError as error:
                    invoice_form.add_error(None, str(error))
                else:
                    messages.success(
                        request,
                        f"Tagihan {invoice.invoice_number} terbit senilai "
                        f"Rp {format_angka(invoice.total, 0)}.",
                    )
                    return redirect("mushroom-invoice")
            modal_open = "invoice"
        elif action == "record_payment":
            payment_form = MushroomPaymentForm(request.POST)
            invoice_choice_form = MushroomInvoiceChoiceForm(request.POST, tenant=tenant)
            if payment_form.is_valid() and invoice_choice_form.is_valid():
                data = payment_form.cleaned_data
                try:
                    record_mushroom_payment(
                        tenant=tenant,
                        invoice_id=invoice_choice_form.cleaned_data["invoice"].pk,
                        user=request.user,
                        payment_date=data["payment_date"],
                        amount=data["amount"],
                        reference=data["reference"],
                        note=data["note"],
                    )
                except ValueError as error:
                    payment_form.add_error(None, str(error))
                else:
                    messages.success(request, "Pembayaran berhasil dicatat.")
                    return redirect("mushroom-invoice")
            modal_open = "payment"
        elif action == "write_off_spoiled":
            spoilage_form = MushroomSpoilageForm(request.POST, tenant=tenant)
            if spoilage_form.is_valid():
                data = spoilage_form.cleaned_data
                try:
                    record_mushroom_write_off(
                        tenant=tenant,
                        user=request.user,
                        allocation_id=data["allocation"].pk,
                        write_off_date=timezone.localdate(),
                        category=MushroomWriteOff.Category.SPOILED,
                        quantity_kg=data["quantity_kg"],
                        note=data["note"],
                    )
                except ValueError as error:
                    spoilage_form.add_error(None, str(error))
                else:
                    messages.success(request, "Write-off jamur busuk berhasil dicatat.")
                    return redirect("mushroom-invoice")
            modal_open = "spoilage"
        elif action == "write_off_baglog":
            retirement_form = MushroomBaglogRetirementForm(request.POST, tenant=tenant)
            if retirement_form.is_valid():
                data = retirement_form.cleaned_data
                try:
                    record_mushroom_write_off(
                        tenant=tenant,
                        user=request.user,
                        allocation_id=data["allocation"].pk,
                        rack_id=data["rack"].pk,
                        write_off_date=timezone.localdate(),
                        category=MushroomWriteOff.Category.BAGLOG_RETIRED,
                        quantity_baglog=data["quantity_baglog"],
                        note=data["note"],
                    )
                except ValueError as error:
                    retirement_form.add_error(None, str(error))
                else:
                    messages.success(request, "Afkir baglog akhir siklus berhasil dicatat.")
                    return redirect("mushroom-invoice")
            modal_open = "retirement"
        else:
            return HttpResponseForbidden("Aksi Penjualan Jamur Segar tidak dikenal.")

    month_start = parse_month(request.GET.get("month"))
    metrics = mushroom_sales_metrics(tenant)
    monthly_metrics = mushroom_month_summary(tenant, month_start)
    monthly_recap = mushroom_monthly_recap(tenant, months=12)
    stock_rows = mushroom_stock_rows(tenant)
    prices = list(
        MushroomSalePrice.objects.filter(tenant=tenant)
        .select_related("variety", "customer__customer")
        .order_by("variety__name", "customer__customer__name", "-effective_from", "-id")[:200]
    )
    invoices = list(
        MushroomInvoice.objects.filter(tenant=tenant)
        .select_related("customer__customer")
        .prefetch_related("lines__allocation__variety", "lines__late_costs", "payments")
        .order_by("-invoice_date", "-id")[:100]
    )
    for invoice in invoices:
        invoice.paid_total = sum((payment.amount for payment in invoice.payments.all()), Decimal("0"))
        invoice.balance = invoice_balance(invoice)
        invoice.payment_status = (
            "Lunas" if invoice.balance == 0 else "Sebagian" if invoice.paid_total else "Belum dibayar"
        )
        totals = invoice_totals(invoice)
        invoice.cogs_base = totals["cogs"] - totals["late_cost"]
        invoice.late_cost_total = totals["late_cost"]
        invoice.gross_margin = totals["margin"]
        invoice.cost_status = totals["cost_status"]
        invoice.cost_status_label = totals["cost_status_label"]
    write_offs = list(
        MushroomWriteOff.objects.filter(tenant=tenant)
        .select_related("allocation__variety", "rack", "created_by")
        .order_by("-write_off_date", "-id")[:100]
    )
    return render(request, "tenancy/mushroom/sales.html", {
        "page_title": "Penjualan Jamur Segar",
        "breadcrumbs": ["Jamur Segar", "Penjualan Jamur Segar"],
        "metrics": metrics,
        "monthly_metrics": monthly_metrics,
        "stock_rows": stock_rows,
        "prices": prices,
        "invoices": invoices,
        "write_offs": write_offs,
        "price_form": price_form,
        "invoice_form": invoice_form,
        "line_formset": line_formset,
        "payment_form": payment_form,
        "invoice_choice_form": invoice_choice_form,
        "spoilage_form": spoilage_form,
        "retirement_form": retirement_form,
        "can_manage": can_manage,
        "modal_open": modal_open,
        "month_start": month_start,
        "month_value": month_value(month_start),
        "month_label": month_label(month_start),
        "current_month_value": month_value(parse_month(None)),
        "monthly_recap": monthly_recap,
    })
