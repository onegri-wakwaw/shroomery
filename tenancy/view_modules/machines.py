"""View mesin dan biaya produksi."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from ..forms.production.machines import (
    EnergyTypeForm, EnergyTypeRateForm, MachineEnergyRateForm,
    ProductionMachineCategoryForm, ProductionMachineForm,
)
from ..models import (
    EnergyType, EnergyTypeRate, MachineEnergyRate, Membership, ProductionMachine,
    ProductionMachineCategory,
)
from .access import tenant_required


@login_required
@tenant_required
def machine_costing(request):
    tenant = request.tenant
    rates = list(MachineEnergyRate.objects.filter(tenant=tenant).order_by("energy_type", "-effective_from", "-id"))
    energy_types = list(EnergyType.objects.filter(tenant=tenant).select_related("material", "material__unit"))
    energy_type_rates = list(
        EnergyTypeRate.objects.filter(tenant=tenant).select_related("energy_type").order_by("-effective_from", "-id")
    )
    categories = list(ProductionMachineCategory.objects.filter(tenant=tenant))
    active_machines = ProductionMachine.objects.filter(tenant=tenant, is_active=True).select_related(
        "category_config", "energy_type_config",
    )
    machine_search_query = request.GET.get("q", "").strip()
    machine_status_filter = request.GET.get("configuration", "")
    if machine_search_query:
        active_machines = active_machines.filter(name__icontains=machine_search_query)
    if machine_status_filter in ProductionMachine.ConfigurationStatus.values:
        active_machines = active_machines.filter(configuration_status=machine_status_filter)
    else:
        machine_status_filter = ""
    machines = list(active_machines)
    active_machine_count = ProductionMachine.objects.filter(tenant=tenant, is_active=True).count()
    unmapped_machine_count = ProductionMachine.objects.filter(
        tenant=tenant, is_active=True,
        configuration_status=ProductionMachine.ConfigurationStatus.NEEDS_MAPPING,
    ).count()
    can_manage = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER],
    ).exists()
    machine_form = ProductionMachineForm(tenant=tenant)
    rate_form = MachineEnergyRateForm(tenant=tenant)
    category_form = ProductionMachineCategoryForm(tenant=tenant)
    energy_type_form = EnergyTypeForm(tenant=tenant)
    energy_type_rate_form = EnergyTypeRateForm(tenant=tenant)
    open_modal = ""
    configured_machine = None
    if can_manage and request.method == "GET" and request.GET.get("configure_machine"):
        try:
            machine_pk = int(request.GET.get("configure_machine"))
            configured_machine = ProductionMachine.objects.filter(
                tenant=tenant, pk=machine_pk,
            ).first()
        except (TypeError, ValueError, OverflowError):
            configured_machine = None
        if configured_machine:
            machine_form = ProductionMachineForm(
                tenant=tenant, instance=configured_machine, configuration_only=True,
            )
            open_modal = "machine-modal"

    if request.method == "POST":
        if not can_manage:
            return HttpResponseForbidden("Peran Anda tidak dapat mengelola mesin atau tarif energi.")
        action = request.POST.get("action")
        if action == "save_machine":
            machine_id = request.POST.get("machine_id", "").strip()
            open_modal = "machine-modal"
            journal = None
            machine = None
            machine_form = ProductionMachineForm(request.POST, tenant=tenant)
            try:
                with transaction.atomic():
                    configured_machine = None
                    if machine_id:
                        try:
                            machine_pk = int(machine_id)
                        except ValueError:
                            machine_pk = None
                        if machine_pk is not None:
                            configured_machine = ProductionMachine.objects.select_for_update(of=("self",)).filter(
                                tenant=tenant, pk=machine_pk,
                            ).first()
                    machine_form = ProductionMachineForm(
                        request.POST, tenant=tenant, instance=configured_machine,
                        configuration_only=bool(machine_id and configured_machine),
                    )
                    if machine_id and configured_machine is None:
                        machine_form.add_error(None, "Mesin tidak tersedia untuk tenant aktif.")
                    if machine_form.is_valid():
                        if not configured_machine and machine_form.cleaned_data.get("rate_per_unit") is not None:
                            MachineEnergyRate.objects.create(
                                tenant=tenant,
                                energy_type=machine_form.cleaned_data["energy_type"],
                                rate_per_unit=machine_form.cleaned_data["rate_per_unit"],
                                effective_from=machine_form.cleaned_data["effective_from"],
                            )
                        machine = machine_form.save(commit=False)
                        machine.tenant = tenant
                        machine.save()
                        if not configured_machine:
                            from finance.api import post_machine_acquisition

                            journal = post_machine_acquisition(
                                tenant=tenant,
                                machine_id=machine.pk,
                                machine_name=machine.name,
                                date_value=machine.acquisition_date,
                                total=machine.acquisition_cost,
                                payment_type=machine.payment_type,
                                user=request.user,
                            )
            except (IntegrityError, ValueError, OverflowError) as error:
                machine_form.add_error(None, str(error) or "Mesin tidak dapat disimpan.")
            else:
                if machine is not None:
                    if configured_machine:
                        messages.success(request, f"Pemetaan mesin {machine.name} berhasil diperbarui.")
                    elif journal is None:
                        messages.success(request, f"Mesin {machine.name} berhasil disimpan.")
                    elif journal.status == "posted":
                        messages.success(request, f"Mesin {machine.name} disimpan dan jurnal {journal.number} diposting.")
                    else:
                        messages.success(request, f"Mesin {machine.name} disimpan. Jurnal {journal.number} menunggu posting owner.")
                    return redirect("machine-costing")
        elif action == "save_rate":
            rate_form = MachineEnergyRateForm(request.POST, tenant=tenant)
            open_modal = "rate-modal"
            if rate_form.is_valid():
                rate = rate_form.save(commit=False)
                rate.tenant = tenant
                try:
                    rate.save()
                except IntegrityError:
                    rate_form.add_error("effective_from", "Tarif untuk jenis energi ini sudah tercatat pada tanggal tersebut.")
                else:
                    messages.success(request, "Tarif energi berhasil disimpan.")
                    return redirect("machine-costing")
        elif action == "save_machine_category":
            category_form = ProductionMachineCategoryForm(request.POST, tenant=tenant)
            open_modal = "machine-category-modal"
            if category_form.is_valid():
                category = category_form.save(commit=False)
                category.tenant = tenant
                try:
                    category.save()
                except (IntegrityError, ValueError) as error:
                    category_form.add_error(None, str(error) or "Kategori mesin tidak dapat disimpan.")
                else:
                    messages.success(request, f"Kategori mesin {category.name} berhasil disimpan.")
                    return redirect("machine-costing")
        elif action == "save_energy_type":
            energy_type_form = EnergyTypeForm(request.POST, tenant=tenant)
            open_modal = "energy-type-modal"
            if energy_type_form.is_valid():
                energy_type = energy_type_form.save(commit=False)
                energy_type.tenant = tenant
                try:
                    energy_type.save()
                except (IntegrityError, ValueError) as error:
                    energy_type_form.add_error(None, str(error) or "Jenis energi tidak dapat disimpan.")
                else:
                    messages.success(request, f"Jenis energi {energy_type.name} berhasil disimpan.")
                    return redirect("machine-costing")
        elif action == "save_energy_type_rate":
            energy_type_rate_form = EnergyTypeRateForm(request.POST, tenant=tenant)
            open_modal = "energy-type-rate-modal"
            if energy_type_rate_form.is_valid():
                energy_rate = energy_type_rate_form.save(commit=False)
                energy_rate.tenant = tenant
                try:
                    energy_rate.save()
                except (IntegrityError, ValueError) as error:
                    energy_type_rate_form.add_error(None, str(error) or "Tarif energi tidak dapat disimpan.")
                else:
                    messages.success(request, "Tarif jenis energi berhasil disimpan.")
                    return redirect("machine-costing")
    machine_category = (
        machine_form.data.get("category") if machine_form.is_bound
        else machine_form.initial.get("category") or getattr(machine_form.instance, "category", "")
    )
    configured_category_id = (
        machine_form.data.get("category_config") if machine_form.is_bound
        else getattr(machine_form.instance, "category_config_id", None)
    )
    if configured_category_id:
        selected_category = next(
            (item for item in categories if str(item.pk) == str(configured_category_id)), None,
        )
        if selected_category:
            machine_category = {
                ProductionMachineCategory.ProcessFunction.MIXING: ProductionMachine.Category.MIXER,
                ProductionMachineCategory.ProcessFunction.LOGGING: ProductionMachine.Category.BAGLOG_PRESS,
                ProductionMachineCategory.ProcessFunction.STERILIZATION: ProductionMachine.Category.STEAMER,
                ProductionMachineCategory.ProcessFunction.INOCULATION: ProductionMachine.Category.INOCULATION,
            }.get(selected_category.process_function, machine_category)
    return render(request, "tenancy/machines/costing.html", {
        "page_title": "Mesin & Biaya", "breadcrumbs": ["Pengaturan", "Mesin"],
        "machines": machines, "active_machine_count": active_machine_count,
        "unmapped_machine_count": unmapped_machine_count,
        "machine_search_query": machine_search_query,
        "machine_status_filter": machine_status_filter,
        "rates": rates, "can_manage": can_manage,
        "machine_form": machine_form,
        "steamer_capacity_visible": machine_category == ProductionMachine.Category.STEAMER,
        "machine_is_steamer": machine_category == ProductionMachine.Category.STEAMER,
        "rate_form": rate_form,
        "categories": categories, "category_form": category_form,
        "energy_types": energy_types, "energy_type_rates": energy_type_rates,
        "energy_type_rate_form": energy_type_rate_form, "open_modal": open_modal,
        "configured_machine": configured_machine,
        "machine_configuration_only": bool(getattr(machine_form, "configuration_only", False)),
    })
