"""View input overhead produksi bulanan (masih draft)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from ...domain.reports.periods import month_label, month_value, parse_month
from ...domain.production.overhead import (
    category_totals,
    close_overhead_month,
    delete_overhead_item,
    overhead_close_preview,
    overhead_items,
    overhead_summary,
    save_overhead_item,
)
from ...forms.production.overhead import ProductionOverheadItemForm
from ...models import Membership, ProductionOverheadItem, ProductionOverheadPeriod
from ...services import feature_enabled
from ..access import tenant_role_required


def _overhead_url(month_start):
    return f"{reverse('production-overhead')}?month={month_value(month_start)}"


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN)
def production_overhead(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "production-overhead"):
        return HttpResponseForbidden("Modul Overhead Produksi belum aktif untuk tenant ini.")

    month_start = parse_month(request.GET.get("month"))
    add_form = ProductionOverheadItemForm(tenant=tenant, initial={"period": month_start})
    edit_forms = {}
    edit_item_id = None
    open_modal = ""

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "save_overhead":
            item = None
            item_id = request.POST.get("item_id")
            if item_id:
                item = get_object_or_404(ProductionOverheadItem, pk=item_id, tenant=tenant)
                edit_item_id = item.pk
                if item.period.status == ProductionOverheadPeriod.Status.FINAL:
                    messages.error(request, "Periode ini sudah final dan tidak dapat diubah.")
                    return redirect(_overhead_url(item.period.period))
                bound_form = ProductionOverheadItemForm(request.POST, tenant=tenant, instance=item)
                open_modal = "edit"
            else:
                bound_form = ProductionOverheadItemForm(request.POST, tenant=tenant)
                open_modal = "add"
            target_month = parse_month(request.POST.get("period"))
            target_period = ProductionOverheadPeriod.objects.filter(
                tenant=tenant, period=target_month,
                status=ProductionOverheadPeriod.Status.FINAL,
            ).first()
            if target_period and (item is None or target_period.pk != item.period_id):
                messages.error(request, "Periode ini sudah final dan tidak dapat diubah.")
                return redirect(_overhead_url(target_month))
            if bound_form.is_valid():
                try:
                    saved = save_overhead_item(
                        tenant=tenant,
                        user=request.user,
                        month_start=bound_form.cleaned_data["period"],
                        category=bound_form.cleaned_data["category"],
                        description=bound_form.cleaned_data["description"],
                        amount=bound_form.cleaned_data["amount"],
                        item=item,
                    )
                except ValueError as error:
                    bound_form.add_error(None, str(error))
                else:
                    messages.success(request, f"Overhead {saved.get_category_display()} berhasil disimpan.")
                    return redirect(_overhead_url(saved.period.period))
            if item:
                edit_forms[item.pk] = bound_form
            else:
                add_form = bound_form
        elif action == "delete_overhead":
            item = get_object_or_404(
                ProductionOverheadItem, pk=request.POST.get("item_id"), tenant=tenant,
            )
            try:
                delete_overhead_item(tenant=tenant, item_id=item.pk)
            except ValueError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, "Overhead berhasil dihapus.")
            return redirect(_overhead_url(month_start))
        else:
            return HttpResponseForbidden("Aksi overhead tidak dikenal.")

    items = list(overhead_items(tenant, month_start))
    for item in items:
        edit_forms.setdefault(item.pk, ProductionOverheadItemForm(instance=item, tenant=tenant))
    membership = Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
    ).first()
    is_owner = request.user.is_superuser or (
        membership is not None and membership.role == Membership.Role.OWNER
    )
    preview = overhead_close_preview(tenant, month_start)
    return render(request, "tenancy/production/overhead.html", {
        "page_title": "Overhead Produksi",
        "breadcrumbs": ["Produksi Baglog", "Overhead Produksi"],
        "month_start": month_start,
        "month_value": month_value(month_start),
        "month_label": month_label(month_start),
        "current_month_value": month_value(parse_month(None)),
        "items": items,
        "summary": overhead_summary(tenant, month_start),
        "composition": category_totals(tenant, month_start),
        "preview": preview,
        "can_close": is_owner and preview["can_close"],
        "add_form": add_form,
        "edit_forms": edit_forms,
        "open_modal": open_modal,
        "edit_item_id": edit_item_id,
    })


@login_required
@tenant_role_required(Membership.Role.OWNER)
@require_POST
def production_overhead_close(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "production-overhead"):
        return HttpResponseForbidden("Modul Overhead Produksi belum aktif untuk tenant ini.")
    month_start = parse_month(request.POST.get("month"))
    try:
        close_overhead_month(
            tenant=tenant, user=request.user, month_start=month_start,
        )
    except ValueError as error:
        messages.error(request, str(error))
    else:
        messages.success(
            request,
            f"Overhead {month_label(month_start)} ditutup. Pool terkunci dan alokasi Logging tersimpan.",
        )
    return redirect(_overhead_url(month_start))
