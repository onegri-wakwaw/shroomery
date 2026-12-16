"""View fase Sterilization Produksi Baglog."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from ...forms.production.sterilization import SterilizationRunForm
from ...models import Membership, BaglogLogging, MixingBatch, SterilizationRun
from ...services import feature_enabled
from ...domain.inventory.material_filters import sterilization_materials
from ...domain.production.sterilization import available_logging_queue, create_sterilization_run, source_cost_per_baglog
from ..access import tenant_required


@login_required
@tenant_required
def sterilization_home(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "production-baglog") or not feature_enabled(tenant, "sterilization"):
        return HttpResponseForbidden("Fitur Sterilisasi Produksi Baglog belum aktif untuk tenant ini.")

    can_record = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
    ).exists()
    queue = available_logging_queue(tenant)
    for item in queue:
        item["source_cost_per_baglog"] = source_cost_per_baglog(item["logging"])
    form = SterilizationRunForm(
        tenant=tenant, queue=queue,
        initial={"process_date": timezone.localdate(), "reject_count": 0},
    )
    modal_open = False
    initial_rows = []
    if request.method == "POST":
        if not can_record:
            return HttpResponseForbidden("Peran Anda tidak dapat mencatat Sterilisasi.")
        if request.POST.get("action") != "save_sterilization":
            return HttpResponseForbidden("Aksi Sterilisasi tidak dikenal.")
        form = SterilizationRunForm(request.POST, tenant=tenant, queue=queue)
        if form.is_valid():
            try:
                run = create_sterilization_run(
                    tenant=tenant, user=request.user,
                    process_date=form.cleaned_data["process_date"],
                    machine_id=form.cleaned_data["machine"].pk,
                    reject_count=form.cleaned_data["reject_count"],
                    material_lines=form.material_lines,
                    duration_hours=form.cleaned_data["duration_hours"],
                    source_lines=form.source_lines,
                )
            except ValueError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Lot Sterilisasi {run.run_number} selesai dicatat ({run.good_count} baglog baik).")
                return redirect("sterilization-home")
        modal_open = True
        for key in request.POST:
            if not key.startswith("material_id_"):
                continue
            index = key.removeprefix("material_id_")
            initial_rows.append({
                "materialId": request.POST.get(key, ""),
                "quantity": request.POST.get(f"material_qty_{index}", ""),
                "materialError": " ".join(form.errors.get(key, [])),
                "quantityError": " ".join(form.errors.get(f"material_qty_{index}", [])),
            })

    runs = list(
        SterilizationRun.objects.filter(tenant=tenant).select_related("machine", "created_by")
        .prefetch_related("inputs__logging__mixing_batch", "materials__material__unit").order_by("-process_date", "-id")[:100]
    )
    machines = list(form.fields["machine"].queryset)
    show_sterilization_form = can_record and bool(queue) and bool(machines)
    sterilization_material_list = list(sterilization_materials(tenant).select_related("balance", "unit"))
    material_picker_options = [
        {
            "id": material.pk,
            "name": material.name,
            "unit_code": material.unit.code,
            "unit_name": material.unit.name,
            "unit_cost": str(material.balance.average_unit_cost if hasattr(material, "balance") and material.balance.on_hand > 0 else material.unit_price),
        }
        for material in sterilization_material_list
    ]
    return render(request, "tenancy/production/sterilization.html", {
        "page_title": "Sterilisasi",
        "breadcrumbs": ["Produksi", "Produksi Baglog", "Sterilisasi"],
        "mixing_batch_count": MixingBatch.objects.filter(tenant=tenant).count(),
        "logging_record_count": BaglogLogging.objects.filter(tenant=tenant).count(),
        "form": form,
        "can_record": can_record,
        "show_sterilization_form": show_sterilization_form or modal_open,
        "modal_open": modal_open,
        "queue": queue,
        "queue_total": sum(item["remaining"] for item in queue),
        "runs": runs,
        "machines": machines,
        "material_picker_options": material_picker_options,
        "initial_picker_rows": initial_rows,
    })
