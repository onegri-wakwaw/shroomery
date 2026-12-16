from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import Feature, Material, MaterialMovement, Membership, Plan, Tenant
from .services import feature_enabled
from .view_modules.production import mixing_home, sterilization_home, inoculation_home, logging_home
from .view_modules.baglog import baglog_stock, baglog_rack_detail
from .view_modules.materials import (material_list, material_import_template, material_import_preview, material_import_confirm, material_purchases, material_purchase_create, material_purchase_receive, material_create, material_edit, material_movement)
from .view_modules.customers import customer_list
from .view_modules.machines import machine_costing
from .view_modules.settings import member_create, production_setup, seed_production_settings, member_list, member_update, select_tenant
from .view_modules.common import metrics as _metrics, paginate as _paginate, production_setup_checklist as _production_setup_checklist
from .view_modules.platform import (tenant_admin, register_tenant, verify_registration_email, resend_registration_verification, registration_status, tenant_review, tenant_edit, feature_list, feature_create, feature_edit, plan_list, plan_create, plan_edit, tenant_features, subscription_update)


@login_required
def global_search(request):
    query = request.GET.get("q", "").strip()
    tenant_results = Tenant.objects.none()
    material_results = Material.objects.none()
    if query:
        if request.user.is_staff:
            tenant_results = Tenant.objects.filter(name__icontains=query).order_by("name")
        if request.tenant and feature_enabled(request.tenant, "stock-material"):
            material_results = Material.objects.filter(tenant=request.tenant, name__icontains=query).select_related("unit", "balance").order_by("name")
    tenant_page = _paginate(tenant_results, request, page_size=10, parameter="tenant_page")
    material_page = _paginate(material_results, request, page_size=10, parameter="material_page")
    return render(request, "tenancy/global_search.html", {
        "page_title": "Pencarian Global", "breadcrumbs": ["Pencarian"], "query": query,
        "tenant_results": tenant_page.object_list, "tenant_page": tenant_page,
        "material_results": material_page.object_list, "material_page": material_page,
        "metrics": {"tenants": tenant_results.count(), "materials": material_results.count(), "total": tenant_results.count() + material_results.count()},
    })


def home(request):
    if request.user.is_authenticated:
        return dashboard(request)
    plans = Plan.objects.filter(is_active=True).prefetch_related("features").order_by("sort_order", "monthly_price")
    return render(request, "tenancy/public/landing.html", {
        "plans": plans,
        "features": Feature.objects.filter(is_active=True, parent__isnull=True).prefetch_related("children").order_by("sort_order", "name"),
    })


@login_required
def dashboard(request):
    if not request.tenant:
        if request.user.is_staff:
            return redirect("tenant-admin")
        if Membership.objects.filter(user=request.user, role=Membership.Role.OWNER, tenant__status__in=[Tenant.Status.PENDING, Tenant.Status.SUSPENDED, Tenant.Status.REJECTED, Tenant.Status.ARCHIVED]).exists():
            return redirect("registration-status")
        return render(request, "tenancy/auth/no_tenant.html", status=403)
    if not feature_enabled(request.tenant, "dashboard"):
        return HttpResponseForbidden("Fitur Dashboard belum aktif untuk tenant ini.")
    tenant = request.tenant
    membership = Membership.objects.filter(user=request.user, tenant=tenant, is_active=True).first()
    setup_checklist = None
    if membership and membership.role in (Membership.Role.OWNER, Membership.Role.ADMIN) and tenant.reviewed_at is not None:
        setup_checklist = _production_setup_checklist(tenant)
    metrics = _metrics(tenant)
    recent_query = request.GET.get("q", "").strip()
    movements = MaterialMovement.objects.filter(tenant=tenant).select_related("material").order_by("-recorded_at")
    if recent_query:
        movements = movements.filter(material__name__icontains=recent_query)
    recent = _paginate(movements, request, page_size=8)
    baglog_alerts = []
    if feature_enabled(tenant, "baglog-stock"):
        from .domain.inventory.baglog import baglog_readiness, baglog_stock_rows

        today = timezone.localdate()
        baglog_alerts = [
            row | baglog_readiness(row["allocation"], today=today)
            for row in baglog_stock_rows(tenant)
        ]
        baglog_alerts = [
            row for row in baglog_alerts
            if row["readiness_status"] in {"ready", "soon"}
        ]
        baglog_alerts.sort(key=lambda row: (row["ready_date"], row["allocation"].lot_number))
    mushroom_summary = None
    if feature_enabled(tenant, "mushroom-sales"):
        from .domain.sales.mushroom_sales import mushroom_month_summary, mushroom_sales_metrics

        month_summary = mushroom_month_summary(tenant, timezone.localdate().replace(day=1))
        sales_metrics = mushroom_sales_metrics(tenant)
        mushroom_summary = {
            "harvest_kg": month_summary["harvest_kg"],
            "available_kg": sales_metrics["available_kg"],
            "revenue": month_summary["revenue"],
            "harvest_available": feature_enabled(tenant, "mushroom-harvest"),
            "invoice_available": feature_enabled(tenant, "mushroom-invoice"),
        }
    return render(request, "tenancy/dashboard.html", {
        "page_title": "Dashboard", "breadcrumbs": ["Dashboard"], "metrics": metrics,
        "setup_checklist": setup_checklist,
        "recent_movements": recent, "page_obj": recent, "active_feature": "dashboard", "search_query": recent_query,
        "baglog_alerts": baglog_alerts[:8],
        "baglog_ready_alert_count": sum(row["readiness_status"] == "ready" for row in baglog_alerts),
        "baglog_soon_alert_count": sum(row["readiness_status"] == "soon" for row in baglog_alerts),
        "mushroom_summary": mushroom_summary,
    })

