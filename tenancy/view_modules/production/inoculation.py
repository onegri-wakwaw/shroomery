"""View fase Inoculation Produksi Baglog."""

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from ...forms.production.inoculation import InoculationPresetForm, InoculationRunForm
from ...models import InoculationPreset, InoculationPresetLine, InoculationPresetVersion, InoculationRun, InoculationRunSource, Material, Membership, ProductionMachine, ProductionMachineCategory, SterilizationRun, Variety
from ...services import feature_enabled
from ...domain.inventory.material_filters import inoculation_materials, inoculation_preset_materials
from ...domain.production.inoculation import create_inoculation_run
from ...domain.production.machines import machine_cost_preview, prepare_machine_usage
from ..access import tenant_required


def _inoculation_source_options(tenant):
    """Lot sterilization tenant-scoped with available qty for multi-source form."""
    runs = list(
        SterilizationRun.objects.filter(tenant=tenant).select_related("machine")
        .order_by("process_date", "id")
    )
    used_by_run = {}
    for source in InoculationRunSource.objects.filter(run__tenant=tenant).only(
        "sterilization_run_id", "baglog_count",
    ):
        used_by_run[source.sterilization_run_id] = used_by_run.get(source.sterilization_run_id, 0) + source.baglog_count
    for source_id, quantity in InoculationRun.objects.filter(tenant=tenant).exclude(
        sources__isnull=False,
    ).values_list("source_run_id", "baglog_count"):
        used_by_run[source_id] = used_by_run.get(source_id, 0) + quantity
    options = []
    for run in runs:
        available = run.good_count - used_by_run.get(run.pk, 0)
        if available <= 0:
            continue
        options.append({
            "id": run.pk,
            "run_number": run.run_number,
            "process_date": run.process_date,
            "label": f"{run.run_number} · {run.process_date:%d/%m/%Y}",
            "available": available,
            "requested": str(available),
            "cost_per_baglog": str(run.cost_per_baglog),
            "machine_name": run.machine.name,
        })
    return options


@login_required
@tenant_required
def inoculation_home(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "production-baglog") or not feature_enabled(tenant, "inoculation"):
        return HttpResponseForbidden("Fitur Inokulasi Produksi Baglog belum aktif untuk tenant ini.")

    varieties = list(Variety.objects.filter(tenant=tenant, is_active=True).order_by("name", "id"))
    can_record_inoculation = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
    ).exists()
    can_manage_presets = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN],
    ).exists()
    preset_form = InoculationPresetForm(tenant=tenant)
    inoculation_form = InoculationRunForm(
        tenant=tenant, initial={"process_date": timezone.localdate()},
    )
    preset_modal_open = False
    inoculation_modal_open = False
    preset_initial_rows = []
    inoculation_initial_rows = []
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "save_inoculation_preset":
            if not can_manage_presets:
                return HttpResponseForbidden("Peran Anda tidak dapat mengelola preset Inokulasi.")
            preset_form = InoculationPresetForm(request.POST, tenant=tenant)
            if preset_form.is_valid():
                with transaction.atomic():
                    preset = InoculationPreset.objects.create(
                        tenant=tenant, name=preset_form.cleaned_data["name"], created_by=request.user,
                    )
                    version = InoculationPresetVersion.objects.create(
                        preset=preset, version=1,
                        standard_baglog_count=preset_form.cleaned_data["standard_baglog_count"],
                        created_by=request.user,
                    )
                    for material, quantity in preset_form.material_lines:
                        InoculationPresetLine.objects.create(version=version, material=material, quantity=quantity)
                messages.success(request, f'Preset Inokulasi "{preset.name}" berhasil disimpan.')
                return redirect("inoculation-home")
            preset_modal_open = True
            for key in request.POST:
                if key.startswith("material_id_"):
                    index = key.removeprefix("material_id_")
                    preset_initial_rows.append({
                        "materialId": request.POST.get(key, ""),
                        "quantity": request.POST.get(f"material_qty_{index}", ""),
                        "materialError": " ".join(preset_form.errors.get(key, [])),
                        "quantityError": " ".join(preset_form.errors.get(f"material_qty_{index}", [])),
                    })
        elif action == "save_inoculation":
            if not can_record_inoculation:
                return HttpResponseForbidden("Peran Anda tidak dapat mencatat Inokulasi.")
            source_options_for_form = _inoculation_source_options(tenant)
            inoculation_form = InoculationRunForm(
                request.POST, tenant=tenant, source_options=source_options_for_form,
            )
            if inoculation_form.is_valid():
                try:
                    run = create_inoculation_run(
                        tenant=tenant, user=request.user,
                        process_date=inoculation_form.cleaned_data["process_date"],
                        source_runs=inoculation_form.selected_sources,
                        allocations=inoculation_form.allocations,
                        material_lines=inoculation_form.material_lines,
                        machine_id=inoculation_form.cleaned_data["machine"].pk if inoculation_form.cleaned_data.get("machine") else None,
                    )
                except ValueError as error:
                    inoculation_form.add_error(None, str(error))
                else:
                    messages.success(request, f"Inokulasi {run.run_number} berhasil dicatat ({run.good_count} baglog baik).")
                    return redirect("inoculation-home")
            inoculation_modal_open = True
            for key in request.POST:
                if key.startswith("material_id_"):
                    index = key.removeprefix("material_id_")
                    inoculation_initial_rows.append({
                        "materialId": request.POST.get(key, ""),
                        "quantity": request.POST.get(f"material_qty_{index}", ""),
                        "materialError": " ".join(inoculation_form.errors.get(key, [])),
                        "quantityError": " ".join(inoculation_form.errors.get(f"material_qty_{index}", [])),
                    })
        else:
            return HttpResponseForbidden("Aksi Inokulasi tidak dikenal.")

    source_options = _inoculation_source_options(tenant)
    total_baglogs_ready = sum(item["available"] for item in source_options)
    sterilized_runs = source_options
    available_by_run = {item["id"]: item["available"] for item in source_options}
    if not inoculation_modal_open:
        inoculation_form = InoculationRunForm(
            tenant=tenant, source_options=source_options,
            initial={"process_date": timezone.localdate()},
        )
    elif request.method == "POST":
        for option in source_options:
            option["selected"] = str(option["id"]) in request.POST.getlist("source_run")
            option["requested"] = request.POST.get(
                f"source_qty_{option['id']}", str(option["available"]),
            )

    def material_options(materials):
        return [{
            "id": material.pk, "name": material.name,
            "unit_code": material.unit.code, "unit_name": material.unit.name,
            "unit_cost": str(material.balance.average_unit_cost if hasattr(material, "balance") and material.balance.on_hand > 0 else material.unit_price),
            "seed_variety_id": material.seed_variety_id,
        } for material in materials]

    eligible_materials = list(inoculation_materials(tenant).select_related("balance", "unit"))
    seed_materials = [item for item in eligible_materials if item.kind == Material.Kind.RAW]
    support_materials = list(inoculation_preset_materials(tenant).select_related("balance", "unit"))
    preset_versions = list(
        InoculationPresetVersion.objects.filter(preset__tenant=tenant, preset__is_active=True)
        .select_related("preset").prefetch_related("lines__material__unit")
        .order_by("preset__name", "-version")
    )
    latest_presets = {}
    for version in preset_versions:
        latest_presets.setdefault(version.preset_id, version)
    preset_picker_data = [{
        "id": version.pk, "name": version.preset.name, "version": version.version,
        "standard_baglog_count": version.standard_baglog_count,
        "lines": [{"material_id": line.material_id, "quantity": str(line.quantity)} for line in version.lines.all()],
    } for version in latest_presets.values()]
    variety_forms = [{
        "variety": variety,
        "count": inoculation_form[f"variety_count_{variety.pk}"],
        "reject": inoculation_form[f"variety_reject_{variety.pk}"],
        "seed_material": inoculation_form[f"seed_material_{variety.pk}"],
        "seed_quantity": inoculation_form[f"seed_qty_{variety.pk}"],
        "seed_locked": bool(inoculation_form[f"seed_material_{variety.pk}"].field.widget.attrs.get("data-seed-locked")),
        "fields": [
            inoculation_form[f"variety_count_{variety.pk}"],
            inoculation_form[f"variety_reject_{variety.pk}"],
            inoculation_form[f"seed_material_{variety.pk}"],
            inoculation_form[f"seed_qty_{variety.pk}"],
        ],
    } for variety in varieties]
    preview_date = timezone.localdate()
    if inoculation_form.is_bound and getattr(inoculation_form, "cleaned_data", None):
        preview_date = inoculation_form.cleaned_data.get("process_date") or preview_date
    inoculation_machine_costs = {}
    for machine in inoculation_form.machines:
        machine_cost = Decimal("0")
        if machine.configuration_status == ProductionMachine.ConfigurationStatus.READY:
            try:
                preview = prepare_machine_usage(
                    tenant=tenant, machine=machine,
                    process_function=ProductionMachineCategory.ProcessFunction.INOCULATION,
                    process_date=preview_date, process_quantity=1,
                )
            except ValueError:
                preview = None
            if preview is not None:
                machine_cost = preview["total_cost"]
        else:
            preview = machine_cost_preview(
                tenant=tenant, machine=machine, process_date=preview_date, baglog_quantity=1,
            )
            if preview:
                machine_cost = preview["total_cost"]
        inoculation_machine_costs[str(machine.pk)] = str(machine_cost)
    runs = list(
        InoculationRun.objects.filter(tenant=tenant)
        .select_related("source_run", "machine", "created_by")
        .prefetch_related("allocations__variety", "materials__material__unit", "sources__sterilization_run")
        .order_by("-process_date", "-id")[:100]
    )
    return render(request, "tenancy/production/inoculation.html", {
        "page_title": "Inokulasi", "breadcrumbs": ["Produksi", "Produksi Baglog", "Inokulasi"],
        "sterilized_runs": sterilized_runs, "sterilized_run_count": len(sterilized_runs),
        "source_options": source_options,
        "total_baglogs_ready": total_baglogs_ready,
        "inoculation_record_count": InoculationRun.objects.filter(tenant=tenant).count(),
        "varieties": varieties, "variety_forms": variety_forms,
        "can_record_inoculation": can_record_inoculation,
        "can_manage_presets": can_manage_presets, "source_options": source_options,
        "available_by_run": available_by_run, "form": inoculation_form,
        "inoculation_modal_open": inoculation_modal_open, "runs": runs,
        "seed_material_options": material_options(seed_materials),
        "material_picker_options": material_options(eligible_materials),
        "preset_material_picker_options": material_options(support_materials),
        "initial_picker_rows": inoculation_initial_rows,
        "preset_initial_rows": preset_initial_rows, "preset_form": preset_form,
        "preset_modal_open": preset_modal_open,
        "preset_picker_data": preset_picker_data,
        "inoculation_machine_costs": inoculation_machine_costs,
    })
