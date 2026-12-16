"""Query bahan yang sesuai tenant dan tahap produksi."""

from ...models import Material, MaterialPhase, MaterialUse


def filter_materials_for_production(
    tenant, *, kind=None, use_codes=(), phase_code=None, active_only=True
):
    """Bangun queryset bahan dengan batas tenant dan kriteria tahap."""
    if tenant is None:
        return Material.objects.none()

    materials = Material.objects.filter(tenant=tenant, unit__tenant=tenant)
    if active_only:
        materials = materials.filter(is_active=True)
    if kind:
        if isinstance(kind, (tuple, list, set)):
            materials = materials.filter(kind__in=kind)
        else:
            materials = materials.filter(kind=kind)
    if use_codes:
        materials = materials.filter(
            material_use__tenant=tenant,
            material_use__code__in=use_codes,
        )
    if phase_code:
        materials = materials.filter(
            production_phases__tenant=tenant,
            production_phases__code=phase_code,
        ).distinct()

    return materials.select_related("unit").order_by("name", "id")


def mixing_recipe_materials(tenant):
    """Ambil bahan baku aktif yang dapat dipakai pada resep Mixing."""
    return filter_materials_for_production(
        tenant,
        kind=Material.Kind.RAW,
        use_codes=(MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH),
        phase_code=MaterialPhase.Code.MIXING,
    )


def logging_materials(tenant):
    """Ambil bahan baku dan pendukung aktif untuk proses Logging."""
    return filter_materials_for_production(
        tenant,
        kind=(Material.Kind.RAW, Material.Kind.SUPPORT),
        use_codes=(MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH),
        phase_code=MaterialPhase.Code.LOGGING,
    )


def sterilization_materials(tenant):
    """Ambil bahan baku dan energi aktif untuk proses Sterilisasi."""
    return filter_materials_for_production(
        tenant,
        kind=(Material.Kind.RAW, Material.Kind.ENERGY),
        use_codes=(MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH),
        phase_code=MaterialPhase.Code.STERILIZATION,
    )


def inoculation_materials(tenant):
    """Ambil bahan aktif kategori Baglog yang dapat dipakai saat Inokulasi."""
    return filter_materials_for_production(
        tenant,
        kind=(Material.Kind.RAW, Material.Kind.SUPPORT),
        use_codes=(MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH),
        phase_code=MaterialPhase.Code.INOCULATION,
    )


def inoculation_preset_materials(tenant):
    """Ambil bahan pendukung kategori Baglog untuk preset Inokulasi."""
    return filter_materials_for_production(
        tenant,
        kind=Material.Kind.SUPPORT,
        use_codes=(MaterialUse.Kind.BAGLOG, MaterialUse.Kind.BOTH),
        phase_code=MaterialPhase.Code.INOCULATION,
    )
