"""View pencatatan panen jamur segar dari rak kumbung."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from ...domain.production.harvest import create_harvest, kumbung_lot_options, month_harvest_summary
from ...domain.reports.periods import month_label, month_value, parse_month, shift_month
from ...forms.production.harvest import HarvestForm
from ...models import Harvest, Membership
from ...services import feature_enabled
from ..access import tenant_role_required


def _harvest_url(month_start):
    return f"{reverse('harvest-home')}?month={month_value(month_start)}"


def _month_harvests(tenant, month_start):
    """Panen bulan berjalan beserta total penyesuaian biaya fruiting-nya."""
    return (
        Harvest.objects.filter(
            tenant=tenant,
            harvest_date__gte=month_start,
            harvest_date__lt=shift_month(month_start, 1),
        )
        .select_related("allocation", "rack", "created_by")
        .annotate(adjustment_total=Sum("cost_adjustments__amount"))
        .order_by("-harvest_date", "-id")
    )


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR)
def harvest_home(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "mushroom-harvest"):
        return HttpResponseForbidden("Modul Jamur Segar belum aktif untuk tenant ini.")

    month_start = parse_month(request.GET.get("month"))
    form = HarvestForm(tenant=tenant)
    open_modal = ""
    if request.method == "POST":
        if request.POST.get("action") != "save_harvest":
            return HttpResponseForbidden("Aksi panen tidak dikenal.")
        form = HarvestForm(request.POST, tenant=tenant)
        open_modal = "add"
        if form.is_valid():
            pair = form.cleaned_data["pair"]
            try:
                harvest = create_harvest(
                    tenant=tenant,
                    user=request.user,
                    allocation_id=pair["allocation_id"],
                    rack_id=pair["rack_id"],
                    harvest_date=form.cleaned_data["harvest_date"],
                    quantity_kg=form.cleaned_data["quantity_kg"],
                    baglogs_retired=form.cleaned_data["baglogs_retired"],
                    price_per_kg=form.cleaned_data["price_per_kg"],
                    note=form.cleaned_data["note"],
                )
            except ValueError as error:
                form.add_error(None, str(error))
            else:
                journal = getattr(harvest, "finance_journal", None)
                base = f"Panen {harvest.quantity_kg} kg tercatat"
                if journal is None:
                    messages.success(request, f"{base} (tanpa jurnal keuangan).")
                elif journal.status == "posted":
                    messages.success(request, f"{base} dan jurnal {journal.number} diposting.")
                else:
                    messages.success(request, f"{base}. Jurnal {journal.number} menunggu posting owner.")
                return redirect(_harvest_url(harvest.harvest_date.replace(day=1)))

    return render(request, "tenancy/production/harvest.html", {
        "page_title": "Panen Jamur Segar",
        "breadcrumbs": ["Jamur Segar", "Panen"],
        "month_start": month_start,
        "month_value": month_value(month_start),
        "month_label": month_label(month_start),
        "current_month_value": month_value(parse_month(None)),
        "today_value": timezone.localdate().isoformat(),
        "harvests": _month_harvests(tenant, month_start),
        "summary": month_harvest_summary(tenant, month_start),
        "lot_options": kumbung_lot_options(tenant),
        "form": form,
        "open_modal": open_modal,
        "overhead_available": feature_enabled(tenant, "production-overhead"),
    })