"""Halaman dan ekspor laporan HPP produksi."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..domain.reports.hpp import build_report, month_value, parse_month, shift_month
from ..models import Membership
from ..services import feature_enabled
from .access import tenant_role_required

REPORT_ROLES = (Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
FORBIDDEN_MESSAGE = "Fitur Laporan HPP belum aktif untuk tenant ini."
REPORT_NOTE = (
    "HPP per lot adalah snapshot biaya saat Inokulasi selesai ditambah "
    "alokasi overhead produksi final; bila periode belum final, dipakai "
    "tarif final terakhir sebagai provisional. Tenaga kerja manual dan biaya "
    "setelah Inokulasi belum termasuk."
)


def _report_view(view_func):
    @login_required
    @tenant_role_required(*REPORT_ROLES)
    @require_GET
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not feature_enabled(request.tenant, "hpp-report"):
            return HttpResponseForbidden(FORBIDDEN_MESSAGE)
        context = _report_context(request)
        return view_func(request, context, *args, **kwargs)
    return wrapped


def _report_context(request):
    month_start = parse_month(request.GET.get("month"))
    report = build_report(request.tenant, month_start)
    current_month = timezone.localdate().replace(day=1)
    return {
        "tenant": request.tenant,
        "page_title": "Laporan HPP",
        "report": report,
        "rows": report.rows,
        "summary": report.totals,
        "months": report.months,
        "month_start": report.month_start,
        "month_label": report.month_label,
        "month_value": month_value(report.month_start),
        "current_month_value": month_value(current_month),
        "previous_month_value": month_value(shift_month(report.month_start, -1)),
        "next_month_value": month_value(shift_month(report.month_start, 1)),
        "generated_at": timezone.localtime(),
        "report_note": REPORT_NOTE,
    }


@_report_view
def hpp_report(request, context):
    return render(request, "tenancy/reports/hpp_report.html", context)


@_report_view
def hpp_report_pdf(request, context):
    from weasyprint import HTML

    html = render_to_string("tenancy/reports/hpp_pdf.html", context, request=request)
    pdf = HTML(string=html, base_url=request.build_absolute_uri("/")).write_pdf()
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="hpp-{context["month_value"]}.pdf"'
    return response


@_report_view
def hpp_report_excel(request, context):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "HPP Lot"
    _write_lot_sheet(sheet, context)
    monthly = workbook.create_sheet("Rekap Bulanan")
    _write_month_sheet(monthly, context)

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="hpp-{context["month_value"]}.xlsx"'
    workbook.save(response)
    return response


def _excel_text(value):
    """Cegah teks pengguna dibaca sebagai formula saat file dibuka."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def _style_header(row):
    fill = PatternFill("solid", fgColor="1D3A27")
    alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for cell in row:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = alignment


def _write_lot_sheet(sheet, context):
    report = context["report"]
    headers = [
        "Tanggal", "Lot", "Varietas", "Baglog", "Reject", "Baglog Baik",
        "Biaya Sumber", "Bibit", "Bahan Pendukung", "Overhead Mesin",
        "Overhead Produksi", "Total HPP", "HPP/Baglog", "Memo Reject",
    ]
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    sheet.cell(1, 1, "Laporan HPP Produksi").font = Font(bold=True, size=14)
    sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=len(headers))
    sheet.cell(2, 1, _excel_text(f"{context['tenant'].name} · {context['month_label']}"))
    sheet.cell(3, 1, REPORT_NOTE).font = Font(italic=True, size=9, color="5C6B5F")
    sheet.append([])
    sheet.append(headers)
    header_row = sheet.max_row
    _style_header(sheet[header_row])

    for row in report.rows:
        sheet.append([
            row.process_date, _excel_text(row.lot_number), _excel_text(row.variety_name),
            row.baglog_count, row.reject_count, row.good_count,
            row.source_cost, row.seed_cost, row.shared_material_cost,
            row.machine_overhead, row.overhead_cost, row.total_cost,
            row.cost_per_baglog, row.reject_memo,
        ])
        _style_lot_row(sheet, sheet.max_row)

    totals = report.totals
    sheet.append([
        "Total", "", "", totals.baglog_count, totals.reject_count,
        totals.good_count, totals.source_cost, totals.seed_cost,
        totals.shared_material_cost, totals.machine_overhead,
        totals.overhead_cost, totals.total_cost, totals.cost_per_baglog,
        totals.reject_memo,
    ])
    total_row = sheet.max_row
    for cell in sheet[total_row]:
        cell.font = Font(bold=True)
    _style_lot_row(sheet, total_row)

    widths = [12, 18, 18, 10, 10, 12, 14, 14, 16, 16, 16, 16, 14, 14]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.sheet_view.showGridLines = False


def _style_lot_row(sheet, row_number):
    sheet.cell(row_number, 1).number_format = "DD-MM-YYYY"
    for column in range(4, 7):
        sheet.cell(row_number, column).number_format = "#,##0"
    for column in range(7, 15):
        sheet.cell(row_number, column).number_format = "#,##0.0000"


def _write_month_sheet(sheet, context):
    headers = ["Bulan", "Baglog Baik", "Reject", "Total HPP", "HPP/Baglog"]
    sheet.append(headers)
    _style_header(sheet[1])
    for month in context["months"]:
        totals = month.totals
        sheet.append([
            month.label, totals.good_count, totals.reject_count,
            totals.total_cost, totals.cost_per_baglog,
        ])
        row = sheet.max_row
        sheet.cell(row, 2).number_format = "#,##0"
        sheet.cell(row, 3).number_format = "#,##0"
        sheet.cell(row, 4).number_format = "#,##0.0000"
        sheet.cell(row, 5).number_format = "#,##0.0000"
    widths = [18, 14, 12, 18, 16]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    sheet.sheet_view.showGridLines = False
