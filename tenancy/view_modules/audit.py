"""Riwayat perubahan audit yang dibatasi ke tenant aktif."""

import json

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render

from ..models import TenantAuditLog, Membership
from ..services import feature_enabled
from .access import tenant_role_required


@login_required
@tenant_role_required(Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER)
def audit_trail(request):
    tenant = request.tenant
    if not feature_enabled(tenant, "audit-trail"):
        from django.http import HttpResponseForbidden

        return HttpResponseForbidden("Modul Riwayat Perubahan tidak aktif.")

    logs = TenantAuditLog.objects.filter(tenant_key=tenant.pk)
    action_filter = request.GET.get("action", "")
    if action_filter in TenantAuditLog.Action.values:
        logs = logs.filter(action=action_filter)
    else:
        action_filter = ""
    search_query = request.GET.get("q", "").strip()
    if search_query:
        logs = logs.filter(
            Q(object_label__icontains=search_query)
            | Q(object_type__icontains=search_query)
            | Q(object_id__icontains=search_query)
            | Q(actor_label__icontains=search_query)
        )
    logs = logs.order_by("-created_at", "-id")

    from .common import paginate

    page_obj = paginate(logs, request, page_size=25)
    entries = list(page_obj.object_list)
    for entry in entries:
        try:
            model = apps.get_model(entry.object_type)
            entry.object_type_display = model._meta.verbose_name.title() if model else entry.object_type
        except (LookupError, ValueError):
            entry.object_type_display = entry.object_type
        entry.before_pretty = json.dumps(entry.before, ensure_ascii=False, indent=2) if entry.before else "—"
        entry.after_pretty = json.dumps(entry.after, ensure_ascii=False, indent=2) if entry.after else "—"

    return render(request, "tenancy/audit/list.html", {
        "page_title": "Riwayat Perubahan",
        "breadcrumbs": ["Pengaturan", "Riwayat Perubahan"],
        "audit_entries": entries,
        "page_obj": page_obj,
        "action_choices": TenantAuditLog.Action.choices,
        "action_filter": action_filter,
        "search_query": search_query,
        "total_count": TenantAuditLog.objects.filter(tenant_key=tenant.pk).count(),
    })
