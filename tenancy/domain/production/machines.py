"""Menghitung biaya energi dan overhead mesin produksi."""

from decimal import Decimal, ROUND_HALF_UP

from core.machine_costing import (
    estimate_electric_machine_cost,
    estimate_fuel_machine_cost,
    estimate_machine_cost,
)

from ...models import (
    EnergyType,
    EnergyTypeRate,
    MachineEnergyRate,
    MachineUsage,
    Material,
    MaterialBalance,
    ProductionMachine,
    ProductionMachineCategory,
)


MONEY_PLACES = Decimal("0.0001")
DURATION_PLACES = Decimal("0.01")
ENERGY_PLACES = Decimal("0.0001")


def prepare_machine_usage(*, tenant, machine, process_function, process_date, process_quantity, duration_hours=None, lock=False):
    """Siapkan biaya dan nilai snapshot mesin terkonfigurasi dalam transaksi pemanggil."""
    machines = ProductionMachine.objects
    if lock:
        machines = machines.select_for_update(of=("self",))
    else:
        machines = machines.select_related("category_config", "energy_type_config__material")
    locked_machine = machines.filter(pk=getattr(machine, "pk", machine), tenant=tenant, is_active=True).first()
    if locked_machine is None:
        raise ValueError("Mesin aktif tidak tersedia untuk tenant ini.")
    if locked_machine.configuration_status != ProductionMachine.ConfigurationStatus.READY:
        raise ValueError("Mesin belum dipetakan dan tidak dapat dipakai pada transaksi baru.")
    category = locked_machine.category_config
    if lock and locked_machine.category_config_id:
        category = ProductionMachineCategory.objects.select_for_update(of=("self",)).filter(
            pk=locked_machine.category_config_id, tenant=tenant,
        ).first()
        locked_machine.category_config = category
    if category is None or not category.is_active:
        raise ValueError("Kategori proses mesin belum aktif atau belum dipetakan.")
    if category.tenant_id != tenant.pk:
        raise ValueError("Kategori mesin harus berasal dari tenant yang sama.")
    if category.process_function != process_function:
        raise ValueError("Fungsi kategori mesin tidak sesuai dengan proses.")

    process_quantity = int(process_quantity) if process_quantity is not None else None
    if process_quantity is not None and process_quantity <= 0:
        raise ValueError("Jumlah proses harus lebih besar dari nol.")

    duration = None
    if process_function == ProductionMachineCategory.ProcessFunction.STERILIZATION:
        if duration_hours in (None, ""):
            raise ValueError("Durasi Sterilisasi wajib diisi.")
        duration = Decimal(duration_hours).quantize(DURATION_PLACES, rounding=ROUND_HALF_UP)
        if duration <= 0:
            raise ValueError("Durasi Sterilisasi harus lebih besar dari nol.")
    elif locked_machine.throughput_baglogs_per_hour and process_quantity:
        duration = (Decimal(process_quantity) / locked_machine.throughput_baglogs_per_hour).quantize(
            DURATION_PLACES, rounding=ROUND_HALF_UP,
        )
        if duration <= 0:
            raise ValueError("Durasi hasil hitung throughput harus lebih besar dari nol.")

    common = {
        "machine": locked_machine,
        "process_function": process_function,
        "process_date": process_date,
        "process_quantity": process_quantity,
        "throughput_baglogs_per_hour": locked_machine.throughput_baglogs_per_hour,
        "duration_hours": duration,
        "energy_mode": locked_machine.energy_mode,
        "energy_type": None,
        "energy_type_name": "",
        "energy_unit": "",
        "consumption_per_hour": None,
        "energy_quantity": Decimal("0.0000"),
        "energy_rate": None,
        "rate_per_unit": None,
        "rate_effective_from": None,
        "material": None,
        "material_movement": None,
        "material_name": "",
        "material_unit": "",
        "material_average_unit_cost": None,
        "total_cost": Decimal("0.0000"),
        "direct_cost": Decimal("0.0000"),
        "material_cost": Decimal("0.0000"),
    }
    if locked_machine.energy_mode == ProductionMachine.EnergyMode.WITHOUT_ENERGY:
        if locked_machine.energy_type_config_id or locked_machine.energy_consumption_per_hour not in (None, Decimal("0")):
            raise ValueError("Konfigurasi mesin tanpa energi tidak boleh memiliki sumber atau konsumsi energi.")
        return common
    if locked_machine.energy_mode not in (
        ProductionMachine.EnergyMode.TARIFF,
        ProductionMachine.EnergyMode.STOCK_MATERIAL,
    ):
        raise ValueError("Mode energi mesin belum siap digunakan.")
    if duration is None or duration <= 0:
        raise ValueError("Durasi proses wajib diketahui untuk mesin berenergi.")

    energy_type = locked_machine.energy_type_config
    if lock and locked_machine.energy_type_config_id:
        energy_type = EnergyType.objects.select_for_update(of=("self",)).filter(
            pk=locked_machine.energy_type_config_id, tenant=tenant,
        ).first()
        locked_machine.energy_type_config = energy_type
        if energy_type is not None and energy_type.material_id:
            material = Material.objects.select_for_update(of=("self",)).filter(
                pk=energy_type.material_id, tenant=tenant,
            ).first()
            if material is None:
                raise ValueError("Material energi tidak aktif atau satuannya tidak sesuai.")
            energy_type.material = material
    if (
        energy_type is None or energy_type.tenant_id != tenant.pk or not energy_type.is_active
        or locked_machine.energy_consumption_per_hour is None
        or locked_machine.energy_consumption_per_hour <= 0
    ):
        raise ValueError("Konfigurasi konsumsi dan jenis energi mesin belum lengkap.")
    energy_quantity = (locked_machine.energy_consumption_per_hour * duration).quantize(
        ENERGY_PLACES, rounding=ROUND_HALF_UP,
    )
    if energy_quantity <= 0:
        raise ValueError("Konsumsi energi hasil hitung harus lebih besar dari nol.")

    common.update({
        "energy_type": energy_type,
        "energy_type_name": energy_type.name,
        "energy_unit": energy_type.unit,
        "consumption_per_hour": locked_machine.energy_consumption_per_hour,
        "energy_quantity": energy_quantity,
    })
    if locked_machine.energy_mode == ProductionMachine.EnergyMode.TARIFF:
        if energy_type.cost_method != EnergyType.CostMethod.TARIFF:
            raise ValueError("Jenis energi mesin tidak memakai metode tarif.")
        rates = EnergyTypeRate.objects
        if lock:
            rates = rates.select_for_update(of=("self",))
        rate = rates.filter(
            tenant=tenant, energy_type=energy_type, effective_from__lte=process_date,
        ).order_by("-effective_from", "-id").first()
        if rate is None:
            raise ValueError("Tarif energi yang berlaku untuk tanggal proses belum tersedia.")
        total_cost = (energy_quantity * rate.rate_per_unit).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
        common.update({
            "energy_rate": rate,
            "rate_per_unit": rate.rate_per_unit,
            "rate_effective_from": rate.effective_from,
            "total_cost": total_cost,
            "direct_cost": total_cost if process_function == ProductionMachineCategory.ProcessFunction.STERILIZATION else Decimal("0.0000"),
            "material_cost": Decimal("0.0000"),
        })
        return common

    if energy_type.cost_method != EnergyType.CostMethod.STOCK_MATERIAL or not energy_type.material_id:
        raise ValueError("Material energi untuk sumber biaya stok belum dikonfigurasi.")
    materials = Material.objects.select_for_update(of=("self",)) if lock else Material.objects
    material = materials.filter(
        pk=energy_type.material_id, tenant=tenant, is_active=True,
        kind=Material.Kind.ENERGY, unit__code=energy_type.unit,
    ).first()
    if material is None:
        raise ValueError("Material energi tidak aktif atau satuannya tidak sesuai.")
    balances = MaterialBalance.objects
    if lock:
        balances = balances.select_for_update(of=("self",))
    balance = balances.filter(material=material).first()
    if balance is None and lock:
        balance, _ = balances.get_or_create(material=material)
    on_hand = balance.on_hand if balance is not None else Decimal("0")
    if on_hand < energy_quantity:
        raise ValueError(
            f"Stok {material.name} tidak mencukupi. Tersedia {on_hand} {material.unit.code}; "
            f"diperlukan {energy_quantity} {material.unit.code}."
        )
    average_cost = balance.average_unit_cost if balance is not None and on_hand > 0 else Decimal("0")
    total_cost = (energy_quantity * average_cost).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)
    common.update({
        "material": material,
        "material_name": material.name,
        "material_unit": material.unit.code,
        "material_average_unit_cost": average_cost,
        "total_cost": total_cost,
        "direct_cost": Decimal("0.0000"),
        "material_cost": total_cost,
    })
    return common


def record_machine_usage(*, tenant, user, document, prepared):
    """Tulis mutasi energi stok dan snapshot mesin; pemanggil membungkus transaksi."""
    machine = prepared["machine"]
    process_function = prepared["process_function"]
    document_fields = {
        "mixing": "mixing_batch",
        "logging": "logging",
        "sterilization": "sterilization_run",
        "inoculation": "inoculation_run",
    }
    document_field = document_fields.get(process_function)
    if document_field is None or document.tenant_id != tenant.pk:
        raise ValueError("Dokumen proses tidak sesuai dengan tenant atau fungsi mesin.")
    movement = None
    if prepared["energy_mode"] == ProductionMachine.EnergyMode.STOCK_MATERIAL:
        from ..inventory.material_stock import post_material_movement
        from ...models import MaterialMovement

        movement = post_material_movement(
            tenant=tenant,
            material_id=prepared["material"].pk,
            kind=MaterialMovement.Kind.CONSUMPTION,
            quantity=prepared["energy_quantity"],
            note=f"Energi mesin {machine.name} pada {process_function} {document.pk}",
            user=user,
        )
        if movement.unit_cost != prepared["material_average_unit_cost"]:
            raise ValueError("Biaya rata-rata material berubah selama pencatatan; transaksi dibatalkan, coba lagi.")
        prepared["material_movement"] = movement

    usage = MachineUsage.objects.create(
        tenant=tenant,
        machine=machine,
        **{document_field: document},
        process_function=process_function,
        process_date=prepared["process_date"],
        process_quantity=prepared["process_quantity"],
        throughput_baglogs_per_hour=prepared["throughput_baglogs_per_hour"],
        machine_name=machine.name,
        category_name=machine.category_config.name,
        energy_mode=prepared["energy_mode"],
        energy_type=prepared["energy_type"],
        energy_type_name=prepared["energy_type_name"],
        energy_unit=prepared["energy_unit"],
        consumption_per_hour=prepared["consumption_per_hour"],
        duration_hours=prepared["duration_hours"],
        energy_quantity=prepared["energy_quantity"],
        energy_rate=prepared["energy_rate"],
        rate_per_unit=prepared["rate_per_unit"],
        rate_effective_from=prepared["rate_effective_from"],
        material=prepared["material"],
        material_movement=movement,
        material_name=prepared["material_name"],
        material_unit=prepared["material_unit"],
        material_average_unit_cost=prepared["material_average_unit_cost"],
        total_cost=prepared["total_cost"],
        created_by=user,
    )
    return usage


def _new_cost_config(machine):
    """Periksa kelengkapan data daya atau konsumsi dan throughput mesin."""
    if machine.throughput_baglogs_per_hour is None:
        return False
    if machine.energy_type == MachineEnergyRate.EnergyType.ELECTRICITY:
        return machine.motor_power_hp is not None and machine.motor_efficiency_percent is not None
    if machine.energy_type in {MachineEnergyRate.EnergyType.GASOLINE, MachineEnergyRate.EnergyType.DIESEL}:
        return machine.fuel_rate_liters_per_hour is not None
    return False


def machine_cost_preview(*, tenant, machine, process_date, baglog_quantity, lock=False):
    """Hitung rincian biaya mesin; None bila tarif atau data mesin belum lengkap."""
    if machine is None or machine.tenant_id != tenant.pk or machine.category == ProductionMachine.Category.STEAMER:
        return None
    if (
        machine.configuration_status == ProductionMachine.ConfigurationStatus.READY
        and machine.category_config_id
    ):
        category = machine.category_config
        try:
            prepared = prepare_machine_usage(
                tenant=tenant,
                machine=machine,
                process_function=category.process_function,
                process_date=process_date,
                process_quantity=baglog_quantity,
                lock=lock,
            )
        except ValueError:
            return None
        return {
            "machine": machine,
            "baglog_quantity": baglog_quantity,
            "basis": "configured",
            "energy_mode": prepared["energy_mode"],
            "energy_type_name": prepared["energy_type_name"],
            "energy_quantity": prepared["energy_quantity"],
            "energy_unit": prepared["energy_unit"],
            "runtime_hours": prepared["duration_hours"],
            "rate": prepared["energy_rate"],
            "material": prepared["material"],
            "material_average_unit_cost": prepared["material_average_unit_cost"],
            "total_cost": prepared["total_cost"],
            "cost_per_baglog": (prepared["total_cost"] / Decimal(baglog_quantity)).quantize(
                MONEY_PLACES, rounding=ROUND_HALF_UP,
            ),
        }
    rates = MachineEnergyRate.objects.select_for_update(of=("self",)) if lock else MachineEnergyRate.objects
    rate = rates.filter(
        tenant=tenant,
        energy_type=machine.energy_type,
        effective_from__lte=process_date,
    ).order_by("-effective_from", "-id").first()
    if rate is None:
        return None

    if _new_cost_config(machine):
        if machine.energy_type == MachineEnergyRate.EnergyType.ELECTRICITY:
            result = estimate_electric_machine_cost(
                motor_power_hp=machine.motor_power_hp,
                efficiency_percent=machine.motor_efficiency_percent,
                throughput_baglogs_per_hour=machine.throughput_baglogs_per_hour,
                baglog_quantity=baglog_quantity,
                rate_per_unit=rate.rate_per_unit,
                load_factor=machine.load_factor,
            )
            basis = "electric"
        else:
            result = estimate_fuel_machine_cost(
                fuel_rate_liters_per_hour=machine.fuel_rate_liters_per_hour,
                throughput_baglogs_per_hour=machine.throughput_baglogs_per_hour,
                baglog_quantity=baglog_quantity,
                rate_per_liter=rate.rate_per_unit,
                load_factor=machine.load_factor,
            )
            basis = "fuel"
    elif machine.standard_consumption is not None and machine.basis_baglogs:
        legacy = estimate_machine_cost(
            standard_consumption=machine.standard_consumption,
            basis_baglogs=machine.basis_baglogs,
            baglog_quantity=baglog_quantity,
            rate_per_unit=rate.rate_per_unit,
        )
        result = {
            "energy_quantity": legacy["estimated_consumption"],
            "runtime_hours": None,
            "total_cost": legacy["total_cost"],
            "cost_per_baglog": legacy["cost_per_baglog"],
        }
        basis = "legacy"
    else:
        return None

    result.update({
        "machine": machine,
        "rate": rate,
        "baglog_quantity": baglog_quantity,
        "basis": basis,
    })
    return result


def machine_overhead_for(*, tenant, machine, process_date, baglog_quantity, lock=False):
    """Hitung overhead satu mesin dari tarif energi yang berlaku pada tanggal proses."""
    result = machine_cost_preview(
        tenant=tenant, machine=machine, process_date=process_date,
        baglog_quantity=baglog_quantity, lock=lock,
    )
    return result["total_cost"] if result else Decimal("0.0000")


def prepare_process_machine_usages(
    *, tenant, machine_ids, legacy_category, process_function, process_date, process_quantity,
):
    """Siapkan biaya mesin fase; konfigurasi baru disnapshot, mesin legacy tetap kompatibel."""
    try:
        selected_ids = {int(value) for value in machine_ids if str(value).strip()}
    except (TypeError, ValueError) as error:
        raise ValueError("Pilihan mesin tidak valid.") from error
    if not selected_ids:
        return Decimal("0.0000"), []

    machines = list(ProductionMachine.objects.select_for_update(of=("self",)).filter(
        tenant=tenant, is_active=True, category=legacy_category, pk__in=selected_ids,
    ))
    if len(machines) != len(selected_ids):
        raise ValueError("Mesin yang dipilih tidak tersedia untuk tenant aktif atau fase ini.")

    machine_cost = Decimal("0.0000")
    prepared_usages = []
    for machine in machines:
        if machine.configuration_status == ProductionMachine.ConfigurationStatus.READY:
            prepared = prepare_machine_usage(
                tenant=tenant, machine=machine, process_function=process_function,
                process_date=process_date, process_quantity=process_quantity, lock=True,
            )
            machine_cost += prepared["total_cost"]
            prepared_usages.append(prepared)
            continue
        if machine.category_config_id or machine.energy_type_config_id:
            raise ValueError("Mesin belum dipetakan dan tidak dapat dipakai pada transaksi baru.")
        machine_cost += machine_overhead_for(
            tenant=tenant, machine=machine, process_date=process_date,
            baglog_quantity=process_quantity, lock=True,
        )
    return machine_cost, prepared_usages
