"""Validasi, pratinjau, dan impor bahan dari berkas Excel."""

from decimal import Decimal, InvalidOperation
from io import BytesIO

from django.core import signing
from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.styles import Font, PatternFill

from ...models import Material, MaterialMovement, MaterialPhase, MaterialUse, UnitOfMeasure
from .material_stock import post_material_movement


HEADERS = [
    "Nama Material", "Jenis", "Satuan", "Minimal Stok", "Harga Satuan",
    "Jumlah Awal", "Penggunaan", "Fase Produksi", "Fase Produksi 2",
]
MAX_FILE_SIZE = 5 * 1024 * 1024
MAX_ROWS = 1000
PREVIEW_SALT = "tenancy.material-import-preview"


def _decimal(value, *, row_number, column, required=False, max_digits=15, decimal_places=4):
    if value is None or value == "":
        if required:
            raise ValueError(f"{column} wajib diisi.")
        return Decimal("0")
    try:
        if isinstance(value, bool):
            raise InvalidOperation
        numeric_cell = isinstance(value, (int, float))
        text = str(value).strip()
        if not numeric_cell:
            if "," in text:
                integer, fraction = text.split(",", 1)
                if not fraction.isdigit() or not integer:
                    raise InvalidOperation
                if "." in integer:
                    groups = integer.split(".")
                    if not groups[0].isdigit() or not 1 <= len(groups[0]) <= 3 or any(len(group) != 3 or not group.isdigit() for group in groups[1:]):
                        raise InvalidOperation
                    integer = "".join(groups)
                elif not integer.isdigit():
                    raise InvalidOperation
                text = f"{integer}.{fraction}"
            elif "." in text:
                groups = text.split(".")
                if not groups[0].isdigit() or not 1 <= len(groups[0]) <= 3 or any(len(group) != 3 or not group.isdigit() for group in groups[1:]):
                    raise InvalidOperation
                text = "".join(groups)
            elif not text.isdigit():
                raise InvalidOperation
        result = Decimal(text)
        if not result.is_finite() or result < 0:
            raise InvalidOperation
        fraction_digits = max(-result.as_tuple().exponent, 0)
        integer_digits = max(result.adjusted() + 1, 0) if result else 0
        if fraction_digits > decimal_places or integer_digits > max_digits - decimal_places:
            raise ValueError(f"{column} melebihi batas {max_digits} digit dan {decimal_places} angka desimal.")
        return result
    except (InvalidOperation, ValueError) as error:
        if isinstance(error, ValueError) and str(error).startswith(column):
            raise
        raise ValueError(f"{column} harus berupa angka nol atau lebih.") from None


def make_template(tenant):
    """Buat template Excel dengan referensi khusus tenant."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Bahan"
    sheet.append(HEADERS)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:I{MAX_ROWS + 1}"
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="42654A")
    widths = [28, 20, 14, 16, 18, 16, 20, 20, 20]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + index)].width = width

    reference = workbook.create_sheet("Referensi")
    reference.append(["Jenis Material", "Satuan Aktif", "Penggunaan", "Fase Produksi"])
    kinds = [label for _, label in Material.Kind.choices]
    uses = list(MaterialUse.objects.filter(tenant=tenant).order_by("name").values_list("name", flat=True))
    phases = list(MaterialPhase.objects.filter(tenant=tenant).order_by("id").values_list("name", flat=True))
    units = list(UnitOfMeasure.objects.filter(tenant=tenant, is_active=True).order_by("name").values_list("code", flat=True))
    for values in zip(kinds + [""] * max(0, max(len(kinds), len(units), len(uses), len(phases)) - len(kinds)),
                      units + [""] * max(0, max(len(kinds), len(units), len(uses), len(phases)) - len(units)),
                      uses + [""] * max(0, max(len(kinds), len(units), len(uses), len(phases)) - len(uses)),
                      phases + [""] * max(0, max(len(kinds), len(units), len(uses), len(phases)) - len(phases))):
        reference.append(values)
    reference.freeze_panes = "A2"
    reference.column_dimensions["A"].width = 24
    reference.column_dimensions["B"].width = 18
    reference.column_dimensions["C"].width = 20
    reference.column_dimensions["D"].width = 22

    # Named ranges memungkinkan dropdown merujuk ke lembar Referensi.
    reference_lists = {
        "JenisMaterial": ("A", len(kinds)),
        "SatuanAktif": ("B", len(units)),
        "PenggunaanMaterial": ("C", len(uses)),
        "FaseProduksi": ("D", len(phases)),
    }
    for range_name, (column, count) in reference_lists.items():
        if count:
            workbook.create_named_range(
                range_name, reference, f"${column}$2:${column}${count + 1}"
            )

    validations = [
        ("B", "JenisMaterial", "Pilih jenis material dari daftar."),
        ("C", "SatuanAktif", "Pilih satuan aktif tenant dari daftar."),
        ("G", "PenggunaanMaterial", "Pilih penggunaan atau kosongkan untuk bahan nonproduksi."),
        ("H", "FaseProduksi", "Pilih fase pertama atau kosongkan untuk bahan nonproduksi."),
        ("I", "FaseProduksi", "Pilih fase kedua bila bahan dipakai di lebih dari satu fase."),
    ]
    for column, range_name, prompt in validations:
        validation = DataValidation(
            type="list", formula1=f"={range_name}", allow_blank=True
        )
        validation.errorTitle = "Pilihan tidak valid"
        validation.error = "Pilih nilai dari dropdown pada kolom ini."
        validation.promptTitle = "Nilai baku"
        validation.prompt = prompt
        validation.showErrorMessage = True
        validation.showInputMessage = True
        sheet.add_data_validation(validation)
        validation.add(f"{column}2:{column}{MAX_ROWS + 1}")

    instructions = workbook.create_sheet("Petunjuk")
    for line in [
        ["Petunjuk impor bahan"],
        ["Isi satu bahan per baris pada lembar Bahan; jangan ubah nama kolom."],
        ["Kolom Jenis, Satuan, Penggunaan, dan Fase Produksi memakai dropdown dari nilai di lembar Referensi."],
        ["Minimal Stok, Harga Satuan, dan Jumlah Awal menggunakan angka >= 0."],
        ["Penggunaan dan Fase Produksi harus diisi bersama atau dikosongkan bersama."],
        ["Bahan yang dipakai di dua fase dapat mengisi Fase Produksi dan Fase Produksi 2."],
        ["Nama material tidak boleh duplikat dalam tenant atau dalam file."],
        ["Maksimal 1.000 baris data dan ukuran file 5 MB."],
        ["Stok awal dicatat sebagai mutasi ledger, bukan saldo langsung."],
    ]:
        instructions.append(line)
    instructions.column_dimensions["A"].width = 100
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def preview_workbook(upload, tenant):
    """Validasi isi workbook tanpa menyimpan perubahan ke database."""
    if upload.size > MAX_FILE_SIZE:
        raise ValueError("Ukuran file maksimal 5 MB.")
    if not upload.name.lower().endswith(".xlsx"):
        raise ValueError("Format file harus .xlsx.")
    try:
        upload.seek(0)
        workbook = load_workbook(upload, read_only=True, data_only=True)
    except Exception:
        raise ValueError("File Excel tidak dapat dibaca. Gunakan template .xlsx yang disediakan.") from None
    sheet = workbook["Bahan"] if "Bahan" in workbook.sheetnames else workbook.active
    header = [str(value).strip() if value is not None else "" for value in next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())]
    if header not in (HEADERS, HEADERS[:8]):
        workbook.close()
        raise ValueError("Header kolom tidak sesuai template. Unduh template terbaru dan jangan ubah nama kolom.")

    kinds = {label.casefold(): code for code, label in Material.Kind.choices}
    units = {unit.code.casefold(): unit for unit in UnitOfMeasure.objects.filter(tenant=tenant, is_active=True)}
    uses = {use.name.casefold(): use for use in MaterialUse.objects.filter(tenant=tenant)}
    phases = {phase.name.casefold(): phase for phase in MaterialPhase.objects.filter(tenant=tenant)}
    existing_names = {name.casefold() for name in Material.objects.filter(tenant=tenant).values_list("name", flat=True)}
    seen_names = set()
    rows = []

    for row_number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if not values or all(value is None or value == "" for value in values):
            continue
        if len(rows) >= MAX_ROWS:
            workbook.close()
            raise ValueError("File melebihi batas maksimal 1.000 baris data.")
        values = list(values) + [None] * max(0, len(HEADERS) - len(values))
        name, kind_label, unit_code, min_stock, unit_price, opening_qty, use_label, phase_label, phase_label_2 = values[:len(HEADERS)]
        errors = []
        name = str(name).strip() if name is not None else ""
        if not name or len(name) > 120:
            errors.append("Nama material wajib diisi dan maksimal 120 karakter.")
        key = name.casefold()
        if key and (key in existing_names or key in seen_names):
            errors.append("Nama material sudah ada atau duplikat dalam file.")
        if key:
            seen_names.add(key)

        kind_code = kinds.get(str(kind_label).strip().casefold()) if kind_label is not None else None
        if not kind_code:
            errors.append("Jenis material tidak dikenal.")
        unit = units.get(str(unit_code).strip().casefold()) if unit_code is not None else None
        if not unit:
            errors.append("Satuan tidak aktif atau bukan milik tenant ini.")

        use = uses.get(str(use_label).strip().casefold()) if use_label is not None and str(use_label).strip() else None
        if use_label is not None and str(use_label).strip() and not use:
            errors.append("Penggunaan material tidak dikenal.")
        selected_phases = []
        for label in (phase_label, phase_label_2):
            if label is None or not str(label).strip():
                continue
            phase = phases.get(str(label).strip().casefold())
            if not phase:
                errors.append(f"Fase produksi '{str(label).strip()}' tidak dikenal.")
            elif phase not in selected_phases:
                selected_phases.append(phase)
        if bool(use) != bool(selected_phases):
            errors.append("Penggunaan dan fase produksi harus diisi bersama atau dikosongkan bersama.")

        numeric = {}
        for key_name, value, label, required, max_digits, decimal_places in [
            ("minimum_stock", min_stock, "Minimal Stok", False, 15, 4),
            ("unit_price", unit_price, "Harga Satuan", False, 19, 4),
            ("opening_qty", opening_qty, "Jumlah Awal", False, 15, 4),
        ]:
            try:
                numeric[key_name] = _decimal(value, row_number=row_number, column=label, required=required, max_digits=max_digits, decimal_places=decimal_places)
            except ValueError as error:
                errors.append(str(error))

        row = {
            "row_number": row_number, "name": name, "kind": kind_code,
            "kind_label": str(kind_label or ""), "unit_id": unit.pk if unit else None,
            "unit_label": str(unit_code or ""), "material_use_id": use.pk if use else None,
            "use_label": use.name if use else "",
            "production_phase_ids": [item.pk for item in selected_phases],
            "phase_label": ", ".join(item.name for item in selected_phases), "errors": errors,
            **{field: str(value) for field, value in numeric.items()},
        }
        rows.append(row)
    workbook.close()
    if not rows:
        raise ValueError("File tidak memiliki baris bahan untuk diimpor.")
    return rows


def sign_preview(rows, tenant):
    """Tandatangani pratinjau agar impor terikat ke tenant dan waktunya."""
    return signing.dumps({"tenant_id": tenant.pk, "rows": rows}, salt=PREVIEW_SALT, compress=True)


def confirm_import(token, tenant, user):
    """Simpan seluruh baris valid dan mutasi saldo awal secara atomik."""
    try:
        payload = signing.loads(token, salt=PREVIEW_SALT, max_age=1800)
    except signing.BadSignature:
        raise ValueError("Pratinjau impor sudah kedaluwarsa atau tidak valid. Silakan unggah ulang file.") from None
    rows = payload.get("rows", [])
    if payload.get("tenant_id") != tenant.pk or not rows or len(rows) > MAX_ROWS:
        raise ValueError("Data pratinjau tidak sesuai tenant atau tidak valid.")
    if any(row.get("errors") for row in rows):
        raise ValueError("Perbaiki semua baris bermasalah sebelum mengonfirmasi impor.")

    with transaction.atomic():
        unit_map = {unit.pk: unit for unit in UnitOfMeasure.objects.filter(tenant=tenant, is_active=True)}
        use_map = {use.pk: use for use in MaterialUse.objects.filter(tenant=tenant)}
        phase_map = {phase.pk: phase for phase in MaterialPhase.objects.filter(tenant=tenant)}
        created = []
        seen = set()
        for row in rows:
            name_key = row["name"].casefold()
            if name_key in seen or Material.objects.filter(tenant=tenant, name__iexact=row["name"]).exists():
                raise ValueError(f"Nama material {row['name']} sudah digunakan. Unggah ulang template yang diperbarui.")
            seen.add(name_key)
            unit = unit_map.get(int(row["unit_id"]))
            use = use_map.get(int(row["material_use_id"])) if row.get("material_use_id") else None
            phase_ids = row.get("production_phase_ids")
            if phase_ids is None:
                old_phase_id = row.get("production_phase_id")
                phase_ids = [old_phase_id] if old_phase_id else []
            selected_phases = []
            for phase_id in phase_ids:
                phase = phase_map.get(int(phase_id))
                if not phase:
                    raise ValueError("Referensi satuan, klasifikasi, atau fase berubah. Unggah ulang template.")
                selected_phases.append(phase)
            if not unit or (row.get("material_use_id") and not use):
                raise ValueError("Referensi satuan, klasifikasi, atau fase berubah. Unggah ulang template.")
            material = Material.objects.create(
                tenant=tenant, name=row["name"], kind=row["kind"], unit=unit,
                material_use=use,
                minimum_stock=Decimal(row["minimum_stock"]), unit_price=Decimal(row["unit_price"]),
            )
            material.production_phases.set(selected_phases)
            material.validate_phase_rules(selected_phases)
            quantity = Decimal(row["opening_qty"])
            if quantity:
                post_material_movement(
                    tenant=tenant,
                    material_id=material.pk,
                    kind=MaterialMovement.Kind.OPENING,
                    quantity=quantity,
                    unit_cost=Decimal(row["unit_price"]),
                    note="Impor saldo awal dari Excel",
                    user=user,
                )
            created.append(material)
    return created
