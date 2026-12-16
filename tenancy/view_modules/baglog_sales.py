"""Halaman tenant Penjualan Baglog, pesanan, pemenuhan, dan tagihan."""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from ..domain.sales.baglog_costs import invoice_totals, sales_month_metrics
from ..domain.sales.baglog_orders import (
    baglog_sales_metrics, confirm_baglog_order, create_baglog_order,
    current_baglog_price, fulfill_baglog_order, invoice_balance,
    order_reserved_quantity, order_shortage, record_baglog_payment,
    reject_or_cancel_baglog_order, reserve_new_baglog_stock,
)
from ..forms.sales.baglog import (
    BaglogFulfillmentForm, BaglogOrderForm, BaglogOrderLineFormSet,
    BaglogInvoiceChoiceForm, BaglogPaymentForm, BaglogPriceForm,
)
from ..models import (
    BaglogInvoice, BaglogOrder, BaglogPayment, BaglogReservationMovement,
    BaglogSalePrice, Membership, TenantCustomer, Variety,
)
from ..services import feature_enabled
from .access import tenant_required


@login_required
@tenant_required
def baglog_sales(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "baglog-stock"):
        return HttpResponseForbidden("Fitur Manajemen Baglog belum aktif untuk tenant ini.")
    membership = Membership.objects.filter(user=request.user, tenant=tenant, is_active=True).first()
    can_manage = request.user.is_superuser or bool(membership and membership.role in {
        Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR,
    })
    can_decide_orders = request.user.is_superuser or bool(membership and membership.role in {
        Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER,
    })
    can_set_prices = request.user.is_superuser or bool(membership and membership.role in {
        Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER,
    })
    order_form = BaglogOrderForm(tenant=tenant, prefix="order", initial={"order_date": timezone.localdate()})
    line_formset = BaglogOrderLineFormSet(prefix="lines", form_kwargs={"tenant": tenant})
    price_form = BaglogPriceForm(tenant=tenant, prefix="price", initial={"effective_from": timezone.localdate()})
    payment_form = BaglogPaymentForm(prefix="payment", initial={"payment_date": timezone.localdate()})
    invoice_choice_form = BaglogInvoiceChoiceForm(tenant=tenant, prefix="payment")
    modal_open = ""
    modal_open_fulfillment_id = None
    failed_fulfillment_form = None
    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden("Peran Anda tidak dapat mengelola Penjualan Baglog.")
        action = request.POST.get("action", "")
        if action == "create_order":
            order_form = BaglogOrderForm(request.POST, tenant=tenant, prefix="order")
            line_formset = BaglogOrderLineFormSet(request.POST, prefix="lines", form_kwargs={"tenant": tenant})
            if order_form.is_valid() and line_formset.is_valid():
                try:
                    order = create_baglog_order(
                        tenant=tenant, customer_id=order_form.cleaned_data["customer"].pk,
                        user=request.user, order_date=order_form.cleaned_data["order_date"],
                        note=order_form.cleaned_data["note"], lines=line_formset.lines,
                    )
                except ValueError as error:
                    order_form.add_error(None, str(error))
                else:
                    messages.success(request, f"Pesanan {order.order_number} berhasil dibuat.")
                    return redirect("baglog-sales")
            modal_open = "order"
        elif action == "save_price":
            if not can_set_prices:
                return HttpResponseForbidden("Peran Anda tidak dapat mengatur harga baglog.")
            price_form = BaglogPriceForm(request.POST, tenant=tenant, prefix="price")
            if price_form.is_valid():
                data = price_form.cleaned_data
                BaglogSalePrice.objects.create(
                    tenant=tenant, variety=data["variety"], customer=data["customer"],
                    price_per_baglog=data["price_per_baglog"], effective_from=data["effective_from"],
                )
                messages.success(request, "Harga baglog berhasil ditambahkan.")
                return redirect("baglog-sales")
            modal_open = "price"
        elif action == "confirm_order":
            if not (request.user.is_superuser or membership and membership.role in {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER}):
                return HttpResponseForbidden("Peran Anda tidak dapat menyetujui pesanan.")
            if not request.POST.get("order_id", "").isdecimal():
                return HttpResponseForbidden("Pesanan tidak valid.")
            try:
                order = confirm_baglog_order(tenant=tenant, order_id=int(request.POST["order_id"]), user=request.user)
            except ValueError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, f"Pesanan {order.order_number} disetujui. Stok tersedia dicadangkan; kekurangan menunggu stok.")
            return redirect("baglog-sales")
        elif action == "reserve_stock":
            if not (request.user.is_superuser or membership and membership.role in {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER}):
                return HttpResponseForbidden("Peran Anda tidak dapat mengelola reservasi pesanan.")
            try:
                order = reserve_new_baglog_stock(tenant=tenant, order_id=int(request.POST.get("order_id", "0")), user=request.user)
            except ValueError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, f"Stok baru yang tersedia dicadangkan untuk {order.order_number}.")
            return redirect("baglog-sales")
        elif action in {"cancel_order", "reject_order"}:
            if action == "reject_order" and not (request.user.is_superuser or membership and membership.role in {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER}):
                return HttpResponseForbidden("Peran Anda tidak dapat menolak pesanan.")
            if action == "cancel_order" and not (request.user.is_superuser or membership and membership.role in {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER}):
                return HttpResponseForbidden("Peran Anda tidak dapat membatalkan pesanan.")
            try:
                order = reject_or_cancel_baglog_order(
                    tenant=tenant, order_id=int(request.POST.get("order_id", "0")),
                    user=request.user, cancel=action == "cancel_order",
                )
            except ValueError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, f"Pesanan {order.order_number} {order.get_status_display().lower()}.")
            return redirect("baglog-sales")
        elif action == "fulfill_order":
            if not (request.user.is_superuser or membership and membership.role in {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR}):
                return HttpResponseForbidden("Peran Anda tidak dapat memenuhi pesanan.")
            order = BaglogOrder.objects.filter(tenant=tenant, pk=request.POST.get("order_id", "0")).first()
            if order is None:
                return HttpResponseForbidden("Pesanan tidak ditemukan.")
            fulfillment_form = BaglogFulfillmentForm(request.POST, order=order)
            if fulfillment_form.is_valid():
                try:
                    invoice = fulfill_baglog_order(
                        tenant=tenant, order_id=order.pk, user=request.user,
                        quantities={key.removeprefix("quantity_"): value or 0 for key, value in fulfillment_form.cleaned_data.items()},
                    )
                except ValueError as error:
                    fulfillment_form.add_error(None, str(error))
                else:
                    messages.success(request, f"Pemenuhan dicatat. Tagihan {invoice.invoice_number} sebesar Rp {invoice.total:,.0f}.")
                    return redirect("baglog-sales")
            modal_open_fulfillment_id = order.pk
            failed_fulfillment_form = fulfillment_form
        elif action == "record_payment":
            if not (request.user.is_superuser or membership and membership.role in {Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER}):
                return HttpResponseForbidden("Peran Anda tidak dapat mencatat pembayaran.")
            payment_form = BaglogPaymentForm(request.POST, prefix="payment")
            invoice_choice_form = BaglogInvoiceChoiceForm(request.POST, tenant=tenant, prefix="payment")
            if payment_form.is_valid() and invoice_choice_form.is_valid():
                data = payment_form.cleaned_data
                try:
                    record_baglog_payment(
                        tenant=tenant, invoice_id=invoice_choice_form.cleaned_data["invoice"].pk,
                        user=request.user, payment_date=data["payment_date"], amount=data["amount"],
                        reference=data["reference"], note=data["note"],
                    )
                except ValueError as error:
                    payment_form.add_error(None, str(error))
                else:
                    messages.success(request, "Pembayaran berhasil dicatat.")
                    return redirect("baglog-sales")
            modal_open = "payment"
        else:
            return HttpResponseForbidden("Aksi Penjualan Baglog tidak dikenal.")

    on_date = timezone.localdate()
    metrics = baglog_sales_metrics(tenant, on_date=on_date)
    orders = list(BaglogOrder.objects.filter(tenant=tenant).select_related(
        "customer__customer", "created_by", "confirmed_by",
    ).prefetch_related("lines__variety", "lines__reservations__movements", "invoices__lines", "invoices__payments").order_by("-order_date", "-id")[:100])
    for order in orders:
        for line in order.lines.all():
            line.fulfilled_quantity = sum(item.quantity for item in line.invoice_lines.all())
            line.reserved_quantity = sum(
                movement.quantity_delta for reservation in line.reservations.all()
                for movement in reservation.movements.all()
            )
            line.shortage_quantity = max(line.quantity - line.fulfilled_quantity - line.reserved_quantity, 0)
            line.total = line.unit_price * line.quantity
        order.total = sum((line.total for line in order.lines.all()), Decimal("0"))
    invoices = list(BaglogInvoice.objects.filter(tenant=tenant).select_related(
        "order__customer__customer",
    ).prefetch_related(
        "lines__order_line__variety", "lines__allocation__variety",
        "lines__late_costs", "payments",
    ).order_by("-invoice_date", "-id")[:100])
    for invoice in invoices:
        invoice.paid_total = sum((payment.amount for payment in invoice.payments.all()), Decimal("0"))
        invoice.balance = invoice.total - invoice.paid_total
        invoice.payment_status = "Lunas" if invoice.balance == 0 else "Sebagian" if invoice.paid_total else "Belum dibayar"
        totals = invoice_totals(invoice)
        invoice.cogs_base = totals["cogs"] - totals["late_cost"]
        invoice.late_cost_total = totals["late_cost"]
        invoice.gross_margin = totals["margin"]
        invoice.cost_status = totals["cost_status"]
        invoice.cost_status_label = totals["cost_status_label"]
    prices = list(BaglogSalePrice.objects.filter(tenant=tenant).select_related("variety", "customer__customer").order_by("variety__name", "customer__customer__name", "-effective_from", "-id")[:200])
    monthly_metrics = sales_month_metrics(tenant, on_date.replace(day=1))
    return render(request, "tenancy/baglog/sales.html", {
        "page_title": "Penjualan Baglog", "breadcrumbs": ["Produksi", "Manajemen Baglog", "Penjualan Baglog"],
        "metrics": metrics, "monthly_metrics": monthly_metrics,
        "orders": orders, "invoices": invoices, "prices": prices,
        "order_form": order_form, "line_formset": line_formset,
        "price_form": price_form, "payment_form": payment_form,
        "invoice_choice_form": invoice_choice_form,
        "fulfillment_forms": {
            order.pk: (failed_fulfillment_form if order.pk == modal_open_fulfillment_id else BaglogFulfillmentForm(order=order))
            for order in orders if order.status in {BaglogOrder.Status.APPROVED, BaglogOrder.Status.PARTIAL}
        },
        "can_manage": can_manage, "can_decide_orders": can_decide_orders,
        "can_set_prices": can_set_prices, "modal_open": modal_open,
        "payment_invoice_id": request.POST.get("invoice_id", "") if request.method == "POST" else "",
        "modal_open_fulfillment_id": modal_open_fulfillment_id,
    })
