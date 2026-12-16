"""View operasional material dan pembelian."""

from decimal import Decimal
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F, Q
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from ..forms import MaterialForm, StockMovementForm
from ..forms.validation import validation_message
from ..forms.inventory.material_purchases import (
    MAX_PURCHASE_LINES, MaterialPurchaseForm, MaterialPurchaseLineForm,
    MaterialPurchasePaymentForm,
)
from ..models import Material, MaterialBalance, MaterialMovement, MaterialPurchase, Membership
from ..services import feature_enabled
from ..domain.inventory.material_import import confirm_import, make_template, preview_workbook, sign_preview
from ..domain.inventory.material_purchases import (
    create_purchase_draft, pay_purchase, purchase_remaining, purchase_total,
    receive_purchase,
)
from ..domain.inventory.material_stock import post_material_movement
from .common import initialize_material_phases, initialize_material_uses, form_page, save_form, paginate, metrics as build_metrics
from .access import tenant_required, tenant_role_required


@login_required
@tenant_required
def material_list(request):
    if not feature_enabled(request.tenant, "stock-material"):
        return HttpResponseForbidden("Modul Stock Material tidak aktif.")
    items = Material.objects.filter(tenant=request.tenant).select_related("unit", "balance").prefetch_related("production_phases")
    search = request.GET.get("q", "").strip()
    filter_value = request.GET.get("stock", "")
    if search:
        items = items.filter(name__icontains=search)
    if filter_value == "low":
        items = items.filter(Q(balance__on_hand__lte=F("minimum_stock")) | Q(balance__isnull=True))
    page_obj = paginate(items, request)
    metric_data = build_metrics(request.tenant)
    movement_query = MaterialMovement.objects.filter(tenant=request.tenant).select_related("material", "material__unit").order_by("-recorded_at")
    if search:
        movement_query = movement_query.filter(material__name__icontains=search)
    movement_page_obj = paginate(movement_query, request, parameter="movement_page")
    return render(request, "tenancy/materials/list.html", {
        "page_title": "Stock Material", "breadcrumbs": ["Stock Material"],
        "page_obj": page_obj, "materials": page_obj.object_list, "metrics": metric_data,
        "movements": movement_page_obj.object_list, "movement_page_obj": movement_page_obj,
        "search_query": search, "stock_filter": filter_value,
    })


@login_required
@tenant_required
def material_import_template(request):
    initialize_material_uses(request.tenant)
    initialize_material_phases(request.tenant)
    response = HttpResponse(
        make_template(request.tenant),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="template-impor-bahan.xlsx"'
    return response


@login_required
@tenant_required
def material_import_preview(request):
    rows = None
    if request.method == "POST":
        upload = request.FILES.get("file")
        try:
            if not upload:
                raise ValueError("Pilih file Excel terlebih dahulu.")
            initialize_material_uses(request.tenant)
            initialize_material_phases(request.tenant)
            rows = preview_workbook(upload, request.tenant)
            request.session["material_import_preview"] = rows
            request.session["material_import_token"] = sign_preview(rows, request.tenant)
        except ValueError as error:
            messages.error(request, str(error))
            rows = None
            request.session.pop("material_import_preview", None)
            request.session.pop("material_import_token", None)
    return render(request, "tenancy/materials/import_preview.html", {
        "page_title": "Impor Bahan dari Excel", "breadcrumbs": ["Stock Material", "Impor Excel"],
        "rows": rows,
        "valid_count": sum(1 for row in rows or [] if not row["errors"]),
        "error_count": sum(1 for row in rows or [] if row["errors"]),
        "can_confirm_import": request.user.is_superuser or Membership.objects.filter(
            user=request.user, tenant=request.tenant, is_active=True,
            role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER],
        ).exists(),
    })


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def material_import_confirm(request):
    token = request.session.get("material_import_token", "")
    try:
        imported = confirm_import(token, request.tenant, request.user)
    except ValueError as error:
        messages.error(request, str(error))
        return redirect("material-import-preview")
    request.session.pop("material_import_preview", None)
    request.session.pop("material_import_token", None)
    messages.success(request, f"{len(imported)} bahan berhasil diimpor beserta saldo awalnya.")
    return redirect("material-list")


def _material_purchases_context(
    request, *, purchase_form=None, line_forms=None, modal_open=False,
    payment_form=None, payment_modal_open=False,
):
    tenant = request.tenant
    query = MaterialPurchase.objects.filter(tenant=tenant).select_related(
        "supplier__customer", "created_by", "received_by",
    ).prefetch_related("lines__material__unit", "payments")
    status = request.GET.get("status", "")
    if status in MaterialPurchase.Status.values:
        query = query.filter(status=status)
    page_obj = paginate(query, request)
    purchases = list(page_obj.object_list)
    for purchase in purchases:
        purchase.lines_list = list(purchase.lines.all())
        purchase.payments_list = list(purchase.payments.all())
        if purchase.status == MaterialPurchase.Status.RECEIVED:
            purchase.total = purchase_total(purchase)
            purchase.paid = sum(
                (payment.amount for payment in purchase.payments_list), Decimal("0"),
            )
            purchase.remaining = purchase_remaining(purchase)
        else:
            purchase.total = sum(
                (line.quantity * line.unit_cost for line in purchase.lines_list), Decimal("0"),
            ) + purchase.extra_cost
            purchase.paid = Decimal("0")
            purchase.remaining = Decimal("0")
    can_manage = request.user.is_superuser or Membership.objects.filter(
        user=request.user, tenant=tenant, is_active=True,
        role__in=[Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER],
    ).exists()
    line_forms = line_forms if line_forms is not None else [
        MaterialPurchaseLineForm(prefix="lines-0", tenant=tenant)
    ]
    purchase_form = purchase_form or MaterialPurchaseForm(tenant=tenant)
    payable_purchases = MaterialPurchase.objects.filter(
        tenant=tenant, status=MaterialPurchase.Status.RECEIVED,
        payment_type=MaterialPurchase.PaymentType.CREDIT,
    ).prefetch_related("lines", "payments")
    total_payable = sum(
        (purchase_remaining(purchase) for purchase in payable_purchases),
        Decimal("0"),
    )
    payment_form = payment_form or MaterialPurchasePaymentForm(tenant=tenant)
    return {
        "page_title": "Pembelian Bahan", "breadcrumbs": ["Stock Material", "Pembelian"],
        "purchases": purchases, "page_obj": page_obj, "status_filter": status,
        "status_choices": MaterialPurchase.Status.choices, "can_manage": can_manage,
        "suppliers": purchase_form.fields["supplier"].queryset,
        "available_materials": line_forms[0].fields["material"].queryset,
        "purchase_form": purchase_form, "purchase_line_forms": line_forms,
        "purchase_line_template": MaterialPurchaseLineForm(prefix="lines-__prefix__", tenant=tenant),
        "purchase_modal_open": modal_open,
        "payment_form": payment_form,
        "payment_modal_open": payment_modal_open,
        "total_payable": total_payable,
        "draft_count": MaterialPurchase.objects.filter(tenant=tenant, status=MaterialPurchase.Status.DRAFT).count(),
        "received_count": MaterialPurchase.objects.filter(tenant=tenant, status=MaterialPurchase.Status.RECEIVED).count(),
    }


@login_required
@tenant_required
def material_purchases(request):
    if not feature_enabled(request.tenant, "stock-material"):
        return HttpResponseForbidden("Modul Stock Material tidak aktif.")
    return render(request, "tenancy/materials/purchases.html", _material_purchases_context(request))


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
def material_purchase_create(request):
    if not feature_enabled(request.tenant, "stock-material"):
        return HttpResponseForbidden("Modul Stock Material tidak aktif.")
    header = MaterialPurchaseForm(request.POST, tenant=request.tenant)
    header_valid = header.is_valid()
    rows = []
    line_forms = []
    line_errors = []
    submitted_indexes = sorted({
        int(key.split("-")[1]) for key in request.POST
        if key.startswith("lines-") and len(key.split("-")) >= 3
        and key.split("-")[1].isdecimal()
    })
    if len(submitted_indexes) > MAX_PURCHASE_LINES or any(index >= MAX_PURCHASE_LINES for index in submitted_indexes):
        header.add_error(None, f"Pembelian maksimal memiliki {MAX_PURCHASE_LINES} baris material.")
        submitted_indexes = []
        line_errors.append("Batas baris pembelian terlampaui.")
    line_indexes = submitted_indexes or [0]
    for index in line_indexes:
        line_form = MaterialPurchaseLineForm(request.POST, tenant=request.tenant, prefix=f"lines-{index}")
        line_forms.append(line_form)
        is_empty = not any(request.POST.get(f"lines-{index}-{field}", "").strip() for field in ("material", "quantity", "unit_cost"))
        if is_empty:
            continue
        if line_form.is_valid():
            rows.append(line_form.cleaned_data)
        else:
            line_errors.extend(line_form.errors.values())
    save_error = False
    if header_valid and rows and not line_errors:
        try:
            purchase = create_purchase_draft(
                tenant=request.tenant, user=request.user,
                purchase_date=header.cleaned_data["purchase_date"],
                supplier=header.cleaned_data["supplier"],
                payment_type=header.cleaned_data["payment_type"],
                extra_cost=header.cleaned_data["extra_cost"],
                note=header.cleaned_data["note"], line_data=rows,
            )
        except ValueError as error:
            header.add_error(None, str(error))
            save_error = True
        else:
            messages.success(request, f"Draft pembelian {purchase.reference or '#' + str(purchase.pk)} berhasil dibuat. Stok belum bertambah.")
            return redirect("material-purchases")
    if not rows and not line_errors:
        line_forms[0].add_error(None, validation_message(
            "rows.minimum", item="satu baris material", context="dalam pembelian",
        ))
    if not header_valid or line_errors or not rows or save_error:
        messages.error(request, "Draft pembelian belum tersimpan. Periksa kembali data pada formulir.")
    return render(request, "tenancy/materials/purchases.html", _material_purchases_context(
        request, purchase_form=header, line_forms=line_forms, modal_open=True,
    ))


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def material_purchase_receive(request, purchase_id):
    if not feature_enabled(request.tenant, "stock-material"):
        return HttpResponseForbidden("Modul Stock Material tidak aktif.")
    try:
        purchase = receive_purchase(tenant=request.tenant, purchase_id=purchase_id, user=request.user)
    except ValueError as error:
        messages.error(request, str(error))
    else:
        journal = getattr(purchase, "finance_journal", None)
        if journal is None:
            messages.success(request, f"Barang dari pembelian {purchase.reference or '#' + str(purchase.pk)} diterima dan stok diperbarui.")
        elif journal.status == "posted":
            messages.success(request, f"Barang diterima, stok diperbarui, dan jurnal {journal.number} diposting.")
        else:
            messages.success(request, f"Barang diterima dan stok diperbarui. Jurnal {journal.number} menunggu posting owner.")
    return redirect("material-purchases")


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
@require_POST
def material_purchase_pay(request):
    if not feature_enabled(request.tenant, "stock-material"):
        return HttpResponseForbidden("Modul Stock Material tidak aktif.")
    form = MaterialPurchasePaymentForm(request.POST, tenant=request.tenant)
    if form.is_valid():
        try:
            payment = pay_purchase(
                tenant=request.tenant, purchase_id=form.cleaned_data["purchase"].pk,
                user=request.user,
                payment_date=form.cleaned_data["payment_date"],
                amount=form.cleaned_data["amount"],
                reference=form.cleaned_data["reference"],
                note=form.cleaned_data["note"],
            )
        except ValueError as error:
            form.add_error("amount", str(error))
        else:
            journal = getattr(payment, "finance_journal", None)
            if journal is None:
                messages.success(request, "Pembayaran utang pembelian dicatat, tanpa jurnal keuangan.")
            elif journal.status == "posted":
                messages.success(request, f"Pembayaran utang dicatat dan jurnal {journal.number} diposting.")
            else:
                messages.success(request, f"Pembayaran utang dicatat. Jurnal {journal.number} menunggu posting owner.")
            return redirect("material-purchases")
    messages.error(request, "Pembayaran utang belum tersimpan. Periksa kembali data pada formulir.")
    return render(request, "tenancy/materials/purchases.html", _material_purchases_context(
        request, payment_form=form, payment_modal_open=True,
    ))


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
def material_create(request):
    initialize_material_uses(request.tenant)
    initialize_material_phases(request.tenant)
    form = MaterialForm(request.POST or None, tenant=request.tenant)
    if request.method == "POST" and form.is_valid() and form.cleaned_data.get("opening_stock", Decimal("0")) > 0:
        from finance.api import material_opening_setup_error

        setup_error = material_opening_setup_error(request.tenant, timezone.localdate(), user=request.user)
        if setup_error:
            form.add_error("opening_stock", setup_error)

    def save_material(valid_form):
        with transaction.atomic():
            material = valid_form.save()
            MaterialBalance.objects.create(material=material)
            opening_stock = valid_form.cleaned_data.get("opening_stock") or Decimal("0")
            if opening_stock > 0:
                post_material_movement(
                    tenant=request.tenant,
                    material_id=material.pk,
                    kind=MaterialMovement.Kind.OPENING,
                    quantity=opening_stock,
                    unit_cost=material.unit_price,
                    note="Saldo awal saat material ditambahkan",
                    user=request.user,
                )
        return material

    return save_form(
        request, form, page_title="Tambah Material", breadcrumbs=["Stock Material", "Tambah"],
        submit_label="Simpan material", redirect_name="material-list",
        success_message="Material berhasil ditambahkan.", save=save_material,
    )


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
def material_edit(request, material_id):
    initialize_material_uses(request.tenant)
    initialize_material_phases(request.tenant)
    material = get_object_or_404(Material, pk=material_id, tenant=request.tenant)
    form = MaterialForm(request.POST or None, instance=material, tenant=request.tenant)
    return save_form(
        request, form, page_title="Edit Material", breadcrumbs=["Stock Material", material.name],
        submit_label="Simpan perubahan", redirect_name="material-list",
        success_message="Material diperbarui.",
    )


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
def material_movement(request):
    form = StockMovementForm(request.POST or None, tenant=request.tenant)
    if request.method == "POST" and form.is_valid():
        movement_data = form.cleaned_data
        try:
            post_material_movement(
                tenant=request.tenant,
                material_id=movement_data["material"].pk,
                kind=movement_data["kind"],
                quantity=movement_data["quantity_delta"],
                unit_cost=movement_data["unit_cost"],
                note=movement_data["note"],
                user=request.user,
            )
        except ValueError as error:
            form.add_error("quantity_delta", str(error))
        else:
            messages.success(request, "Pergerakan stok berhasil dicatat.")
            return redirect("material-list")
    return form_page(request, form, "Catat Pergerakan Stok", ["Stock Material", "Pergerakan stok"], "Catat transaksi")
