"""View fase Logging Produksi Baglog."""

from decimal import Decimal, ROUND_HALF_UP
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from ...forms.production.logging import BaglogLoggingForm
from ...domain.production.machines import machine_cost_preview, prepare_machine_usage
from ...models import Membership, BaglogLogging, MixingBatch, ProductionMachine, ProductionMachineCategory
from ...services import feature_enabled
from ...domain.inventory.material_filters import logging_materials
from ...domain.production.logging import create_baglog_logging
from ..access import tenant_required


@login_required
@tenant_required
def logging_home(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "production-baglog") or not feature_enabled(tenant, "logging"):
        return HttpResponseForbidden("Fitur Logging Produksi Baglog belum aktif untuk tenant ini.")

    can_record_logging = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
    ).exists()
    form = BaglogLoggingForm(tenant=tenant)
    modal_open = False
    initial_rows = []
    if request.method == "POST":
        if not can_record_logging:
            return HttpResponseForbidden("Peran Anda tidak dapat mencatat Logging.")
        if request.POST.get("action") != "save_logging":
            return HttpResponseForbidden("Aksi Logging tidak dikenal.")
        existing_record = BaglogLogging.objects.filter(
            tenant=tenant, mixing_batch_id=request.POST.get("mixing_batch_id", ""),
        ).first()
        if existing_record:
            messages.info(
                request,
                f"Hasil Mixing ini sudah tercatat sebagai {existing_record.log_number}; stok tidak dipotong ulang.",
            )
            return redirect("logging-home")
        form = BaglogLoggingForm(request.POST, tenant=tenant)
        if form.is_valid():
            try:
                record = create_baglog_logging(
                    tenant=tenant,
                    user=request.user,
                    process_date=form.cleaned_data["process_date"],
                    mixing_batch_id=form.cleaned_data["mixing_batch"].pk,
                    baglog_count=form.cleaned_data["baglog_count"],
                    material_lines=form.material_lines,
                    machine_ids=request.POST.getlist("machine_ids"),
                )
            except ValueError as error:
                existing_record = BaglogLogging.objects.filter(
                    tenant=tenant, mixing_batch_id=form.cleaned_data["mixing_batch"].pk,
                ).first()
                if existing_record:
                    messages.info(
                        request,
                        f"Hasil Mixing ini sudah tercatat sebagai {existing_record.log_number}; stok tidak dipotong ulang.",
                    )
                    return redirect("logging-home")
                form.add_error(None, str(error))
            else:
                messages.success(request, f"Logging {record.log_number} berhasil dicatat.")
                return redirect("logging-home")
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

    materials = list(logging_materials(tenant).select_related("balance"))
    material_picker_options = [
        {
            "id": material.pk,
            "name": material.name,
            "unit_code": material.unit.code,
            "unit_name": material.unit.name,
            "unit_cost": str(
                material.balance.average_unit_cost
                if hasattr(material, "balance") and material.balance.on_hand > 0
                else material.unit_price
            ),
            "follows_baglog_count": material.follows_baglog_count,
            "quantity_per_baglog": str(material.quantity_per_baglog),
        }
        for material in materials
    ]
    logging_records = list(
        BaglogLogging.objects.filter(tenant=tenant)
        .select_related("mixing_batch")
        .prefetch_related("materials__material__unit")
        .order_by("-process_date", "-id")
    )
    total_baglogs = sum((record.baglog_count for record in logging_records), 0)
    total_cost = sum((record.total_cost for record in logging_records), Decimal("0"))
    average_cost = (total_cost / Decimal(total_baglogs)) if total_baglogs else Decimal("0")
    available_batches = list(
        MixingBatch.objects.filter(tenant=tenant)
        .exclude(logging_record__isnull=False)
        .select_related("recipe_version__recipe")
        .order_by("-process_date", "-id")
    )
    batch_picker_data = [
        {"id": batch.pk, "batch_number": batch.batch_number}
        for batch in available_batches
    ]
    logging_source_costs = {
        str(batch.pk): str(
            (batch.total_cost / Decimal(batch.estimated_baglog_count)).quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP,
            )
            if batch.estimated_baglog_count else Decimal("0")
        )
        for batch in available_batches
    }
    selected_machine_ids = set(request.POST.getlist("machine_ids")) if request.method == "POST" else set()
    press_machines = []
    logging_machine_costs = []
    for machine in ProductionMachine.objects.filter(
        tenant=tenant, is_active=True, category=ProductionMachine.Category.BAGLOG_PRESS,
    ).order_by("name", "id"):
        machine_cost = None
        if machine.configuration_status == ProductionMachine.ConfigurationStatus.READY:
            try:
                preview = prepare_machine_usage(
                    tenant=tenant, machine=machine,
                    process_function=ProductionMachineCategory.ProcessFunction.LOGGING,
                    process_date=timezone.localdate(), process_quantity=1,
                )
            except ValueError:
                preview = None
            if preview is not None:
                machine_cost = preview["total_cost"]
        else:
            preview = machine_cost_preview(
                tenant=tenant, machine=machine,
                process_date=timezone.localdate(), baglog_quantity=1,
            )
            if preview:
                machine_cost = preview["total_cost"]
        if machine_cost is not None:
            logging_machine_costs.append(machine_cost)
        press_machines.append({
            "machine": machine,
            "cost_per_baglog": machine_cost,
            "checked": str(machine.pk) in selected_machine_ids,
        })
    logging_machine_cost_per_baglog = sum(logging_machine_costs, Decimal("0"))
    return render(request, "tenancy/production/logging.html", {
        "page_title": "Logging",
        "breadcrumbs": ["Produksi", "Produksi Baglog", "Logging"],
        "form": form,
        "modal_open": modal_open,
        "can_record_logging": can_record_logging,
        "material_picker_options": material_picker_options,
        "auto_baglog_materials": [material.name for material in materials if material.follows_baglog_count],
        "initial_picker_rows": initial_rows,
        "available_batches": available_batches,
        "show_logging_form": can_record_logging and (bool(available_batches) or modal_open),
        "batch_picker_data": batch_picker_data,
        "logging_source_costs": logging_source_costs,
        "logging_machine_cost_per_baglog": logging_machine_cost_per_baglog,
        "press_machines": press_machines,
        "logging_records": logging_records,
        "total_baglogs": total_baglogs,
        "average_cost": average_cost,
    })
