"""View fase Mixing Produksi Baglog."""

from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from ...forms.production.mixing import MixingBatchForm, MixingRecipeForm
from ...domain.production.machines import machine_cost_preview, prepare_machine_usage
from ...models import Membership, MixingBatch, MixingRecipe, MixingRecipeLine, MixingRecipeVersion, ProductionMachine, ProductionMachineCategory
from ...services import feature_enabled
from ...domain.inventory.material_filters import mixing_recipe_materials
from ...domain.production.mixing import create_mixing_batch
from ..access import tenant_required


@login_required
@tenant_required
def mixing_home(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "production-baglog") or not feature_enabled(tenant, "mixing"):
        return HttpResponseForbidden("Fitur Mixing Produksi Baglog belum aktif untuk tenant ini.")
    recipe_modal_open = False
    batch_modal_open = False
    if request.method == "POST":
        action = request.POST.get("action", "save_recipe")
        can_manage_recipes = request.user.is_superuser or Membership.objects.filter(
            user=request.user, tenant=tenant, is_active=True,
            role__in=[Membership.Role.OWNER, Membership.Role.ADMIN],
        ).exists()
        if action == "save_recipe":
            if not can_manage_recipes:
                return HttpResponseForbidden("Anda tidak memiliki hak untuk menyimpan resep.")
            form = MixingRecipeForm(request.POST, tenant=tenant)
            if form.is_valid():
                with transaction.atomic():
                    recipe = MixingRecipe.objects.create(
                        tenant=tenant, name=form.cleaned_data["name"], created_by=request.user,
                    )
                    version = MixingRecipeVersion.objects.create(
                        recipe=recipe,
                        version=1,
                        standard_baglog_count=form.cleaned_data["standard_baglog_count"],
                        reference_material=form.material_by_id[str(form.cleaned_data["reference_material_id"])],
                        created_by=request.user,
                    )
                    for material, quantity in form.material_lines:
                        MixingRecipeLine.objects.create(version=version, material=material, quantity=quantity)
                messages.success(request, f'Resep "{recipe.name}" berhasil disimpan.')
                return redirect("mixing-home")
            recipe_modal_open = True
        elif action == "save_batch":
            if not request.user.is_superuser and not Membership.objects.filter(
                user=request.user, tenant=tenant, is_active=True,
                role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
            ).exists():
                return HttpResponseForbidden("Peran Anda tidak dapat mencatat batch Mixing.")
            batch_form = MixingBatchForm(request.POST, tenant=tenant)
            if batch_form.is_valid():
                try:
                    batch = create_mixing_batch(
                        tenant=tenant, user=request.user,
                        process_date=batch_form.cleaned_data["process_date"],
                        recipe_version_id=batch_form.cleaned_data["recipe_version"].pk if batch_form.cleaned_data["recipe_version"] else None,
                        material_lines=batch_form.material_lines,
                        estimated_baglog_count=batch_form.cleaned_data["estimated_baglog_count"],
                        machine_ids=request.POST.getlist("machine_ids"),
                    )
                except ValueError as error:
                    batch_form.add_error(None, str(error))
                else:
                    messages.success(request, f"Batch {batch.batch_number} berhasil dicatat.")
                    return redirect("mixing-home")
            batch_modal_open = True
        else:
            return HttpResponseForbidden("Aksi Mixing tidak dikenal.")
    else:
        form = MixingRecipeForm(tenant=tenant)
        batch_form = MixingBatchForm(tenant=tenant)

    if request.method == "POST" and request.POST.get("action", "save_recipe") == "save_recipe":
        batch_form = MixingBatchForm(tenant=tenant)
    elif request.method == "POST" and request.POST.get("action") == "save_batch":
        form = MixingRecipeForm(tenant=tenant)

    materials = list(mixing_recipe_materials(tenant).select_related("balance"))
    can_manage_recipes = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN],
    ).exists()
    recipe_initial_rows = []
    batch_initial_rows = []
    if request.method == "POST":
        current_form = batch_form if request.POST.get("action") == "save_batch" else form
        target_rows = batch_initial_rows if current_form is batch_form else recipe_initial_rows
        for key in request.POST:
            if not key.startswith("material_id_"):
                continue
            index = key.removeprefix("material_id_")
            target_rows.append({
                "materialId": request.POST.get(key, ""),
                "quantity": request.POST.get(f"material_qty_{index}", ""),
                "materialError": " ".join(current_form.errors.get(key, [])),
                "quantityError": " ".join(current_form.errors.get(f"material_qty_{index}", [])),
            })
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
        }
        for material in materials
    ]
    recipe_picker_data = [
        {
            "id": version.pk,
            "name": version.recipe.name,
            "version": version.version,
            "reference_material_id": version.reference_material_id,
            "standard_baglog_count": version.standard_baglog_count,
            "lines": [
                {"material_id": line.material_id, "quantity": str(line.quantity)}
                for line in version.lines.all()
            ],
        }
        for version in batch_form.versions
    ]
    selected_machine_ids = set(request.POST.getlist("machine_ids")) if request.method == "POST" else set()
    mixer_machines = []
    machine_costs = []
    for machine in ProductionMachine.objects.filter(tenant=tenant, is_active=True, category=ProductionMachine.Category.MIXER).order_by("name", "id"):
        machine_cost = None
        if machine.configuration_status == ProductionMachine.ConfigurationStatus.READY:
            try:
                preview = prepare_machine_usage(
                    tenant=tenant, machine=machine,
                    process_function=ProductionMachineCategory.ProcessFunction.MIXING,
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
            machine_costs.append(machine_cost)
        mixer_machines.append({
            "machine": machine,
            "cost_per_baglog": machine_cost,
            "checked": str(machine.pk) in selected_machine_ids,
        })
    mixer_machine_cost_per_baglog = sum(machine_costs, Decimal("0"))
    materials_by_id = {material.pk: material for material in batch_form.materials}
    has_ready_mixing_recipe = any(
        version.lines.exists()
        and all(
            (material := materials_by_id.get(line.material_id)) is not None
            and hasattr(material, "balance")
            and material.balance.on_hand > 0
            for line in version.lines.all()
        )
        for version in batch_form.versions
    )
    can_record_batch = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER, Membership.Role.OPERATOR],
    ).exists()
    show_batch_form = can_record_batch and (has_ready_mixing_recipe or batch_modal_open)
    return render(request, "tenancy/production/mixing.html", {
        "page_title": "Mixing",
        "breadcrumbs": ["Produksi", "Produksi Baglog", "Mixing"],
        "material_picker_options": material_picker_options,
        "material_picker_script_id": "mixing-recipe-materials",
        "material_picker_initial_id": "mixing-recipe-initial-rows",
        "material_picker_recipes_id": "mixing-recipe-picker-data",
        "material_picker_recipes": [],
        "mixer_machine_cost_per_baglog": mixer_machine_cost_per_baglog,
        "mixer_machines": mixer_machines,
        "batch_picker_script_id": "mixing-batch-materials",
        "batch_picker_initial_id": "mixing-batch-initial-rows",
        "batch_picker_recipe_id": "mixing-batch-recipes",
        "batch_picker_data_id": "mixing-batch-recipe-picker-data",
        "batch_cost_material_key": "mixing-material-cost",
        "batch_cost_machine_key": "mixing-machine-cost",
        "batch_cost_total_key": "mixing-total-cost",
        "batch_cost_hpp_key": "mixing-hpp",
        "can_manage_recipes": can_manage_recipes,
        "can_record_batch": can_record_batch,
        "show_batch_form": show_batch_form,
        "has_ready_mixing_recipe": has_ready_mixing_recipe,
        "recipe_form": form,
        "batch_form": batch_form,
        "recipe_modal_open": recipe_modal_open,
        "batch_modal_open": batch_modal_open,
        "recipe_initial_rows": recipe_initial_rows,
        "batch_initial_rows": batch_initial_rows,
        "mixing_recipes": MixingRecipe.objects.filter(tenant=tenant, is_active=True).prefetch_related("versions__lines__material__unit"),
        "mixing_batches": MixingBatch.objects.filter(tenant=tenant).select_related("recipe_version__recipe").prefetch_related("materials__material__unit").order_by("-process_date", "-id"),
        "recipe_picker_data": recipe_picker_data,
    })
