"""Pencatatan perubahan model tenant dan finance secara append-only."""

from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from collections.abc import Mapping
from contextlib import contextmanager

from django.apps import apps
from django.db.models import ForeignKey
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save
from django.utils import timezone


_current_request = ContextVar("tenant_audit_request", default=None)
_audit_suspended = ContextVar("tenant_audit_suspended", default=False)
_IGNORED_MODELS = {
    "tenancy.AuthEvent",
    "tenancy.Feature",
    "tenancy.Plan",
    "tenancy.PlanFeature",
    "tenancy.TenantAuditLog",
    "tenancy.TenantPurgeLog",
    "finance.FinanceAuditLog",
}
_SENSITIVE_FIELD_PARTS = ("password", "token", "secret", "api_key", "credential")
_SYSTEM_FIELDS = {
    "created_at", "updated_at", "recorded_at", "created_by", "updated_by",
    "posted_by", "posted_at", "closed_by", "closed_at", "reviewed_by",
    "reviewed_at", "approved_by", "approved_at", "finalized_by",
    "finalized_at", "reconciled_by", "reconciled_at", "locked_at",
}


def set_audit_request(request):
    """Set konteks request dan kembalikan token untuk dipulihkan middleware."""
    return _current_request.set(request)


def reset_audit_request(token):
    _current_request.reset(token)


@contextmanager
def suspend_audit():
    """Hentikan log generik selama purge; TenantPurgeLog tetap menjadi jejaknya."""
    token = _audit_suspended.set(True)
    try:
        yield
    finally:
        _audit_suspended.reset(token)


def _eligible(instance):
    if _audit_suspended.get():
        return False
    label = instance._meta.label
    return (
        instance._meta.apps is apps
        and not instance._meta.auto_created
        and label not in _IGNORED_MODELS
        and instance._meta.app_label in {"tenancy", "finance"}
    )


def _tenant_identity(instance, seen=None):
    """Turunkan tenant dari FK langsung atau rantai FK induk objek."""
    from .models import Tenant

    seen = set() if seen is None else seen
    marker = (instance._meta.label_lower, instance.pk)
    if marker in seen:
        return None
    seen.add(marker)

    if isinstance(instance, Tenant):
        return instance.pk, instance.name
    tenant_id = getattr(instance, "tenant_id", None)
    if tenant_id:
        tenant = Tenant.objects.filter(pk=tenant_id).values("name").first()
        return (tenant_id, tenant["name"] if tenant else f"Tenant #{tenant_id}")

    for field in instance._meta.concrete_fields:
        if not isinstance(field, ForeignKey) or field.name in {"user", "created_by", "updated_by", "posted_by", "closed_by", "approved_by", "reviewed_by", "actor"}:
            continue
        related_id = getattr(instance, field.attname, None)
        if not related_id:
            continue
        related = field.remote_field.model._base_manager.filter(pk=related_id).first()
        if related is None:
            continue
        identity = _tenant_identity(related, seen)
        if identity:
            return identity
    return None


def _json_value(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (Decimal, date, datetime, UUID)):
        return str(value)
    if isinstance(value, Mapping):
        return {
            str(key): _json_value(item)
            for key, item in value.items()
            if not any(part in str(key).lower() for part in _SENSITIVE_FIELD_PARTS)
        }
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    if hasattr(value, "pk"):
        return value.pk
    return str(value)


def _snapshot(instance):
    values = {}
    for field in instance._meta.concrete_fields:
        field_name = field.name.lower()
        if field.primary_key or field_name in _SYSTEM_FIELDS:
            continue
        if any(part in field_name for part in _SENSITIVE_FIELD_PARTS):
            continue
        values[field.name] = _json_value(getattr(instance, field.attname, None))
    return values


def _actor_context():
    request = _current_request.get()
    user = getattr(request, "user", None) if request is not None else None
    if user is not None and getattr(user, "is_authenticated", False):
        return user.pk, user.get_username(), (
            "api" if request.path.startswith("/api/") else "web"
        ), request.path[:255]
    return None, "Sistem", "system", ""


def _write_log(instance, action, *, before=None, after=None, identity=None):
    if not _eligible(instance):
        return
    identity = identity or getattr(instance, "_audit_tenant_identity", None) or _tenant_identity(instance)
    if identity is None:
        return
    tenant_key, tenant_name = identity
    from .models import TenantAuditLog

    actor_key, actor_label, source, request_path = _actor_context()
    label = str(instance)
    TenantAuditLog.objects.create(
        tenant_key=tenant_key,
        tenant_name=tenant_name,
        actor_key=actor_key,
        actor_label=actor_label[:150],
        action=action,
        object_type=instance._meta.label_lower[:100],
        object_id=str(instance.pk),
        object_label=label[:255],
        before=before,
        after=after,
        source=source,
        request_path=request_path,
    )


def _remember_before(sender, instance, raw=False, **kwargs):
    if raw or not instance.pk or not _eligible(instance):
        return
    instance._audit_tenant_identity = _tenant_identity(instance)
    instance._audit_before = sender._base_manager.filter(pk=instance.pk).first()
    if instance._audit_before is not None:
        instance._audit_before = _snapshot(instance._audit_before)


def _record_saved(sender, instance, created, raw=False, **kwargs):
    if raw or not _eligible(instance):
        return
    persisted = sender._base_manager.filter(pk=instance.pk).first()
    if persisted is None:
        return
    identity = getattr(instance, "_audit_tenant_identity", None) or _tenant_identity(persisted)
    before = getattr(instance, "_audit_before", None)
    after = _snapshot(persisted)
    if created:
        _write_log(persisted, "create", after=after, identity=identity)
    elif before is not None and before != after:
        changed_before = {key: value for key, value in before.items() if value != after.get(key)}
        changed_after = {key: after.get(key) for key in changed_before}
        _write_log(
            persisted, "update", before=changed_before, after=changed_after, identity=identity,
        )


def _remember_deleted(sender, instance, **kwargs):
    if _eligible(instance):
        instance._audit_tenant_identity = _tenant_identity(instance)
        instance._audit_before = _snapshot(instance)


def _record_deleted(sender, instance, **kwargs):
    if _eligible(instance):
        _write_log(
            instance, "delete", before=getattr(instance, "_audit_before", _snapshot(instance)),
            identity=getattr(instance, "_audit_tenant_identity", None),
        )


def _record_m2m(sender, instance, action, reverse, model, pk_set, **kwargs):
    if action not in {"pre_add", "pre_remove", "pre_clear", "post_add", "post_remove", "post_clear"}:
        return
    if reverse:
        return
    if not _eligible(instance):
        return
    field = next((item for item in instance._meta.many_to_many if item.remote_field.through is sender), None)
    if field is None:
        return
    key = f"_audit_m2m_{field.name}"
    if action.startswith("pre_"):
        current = list(getattr(instance, field.name).values_list("pk", flat=True))
        instance.__dict__[key] = current
        return
    before = instance.__dict__.pop(key, None)
    after = list(getattr(instance, field.name).values_list("pk", flat=True))
    if before is not None and before != after:
        _write_log(
            instance, "update",
            before={field.name: before}, after={field.name: after},
        )


def register_audit_signals():
    """Daftarkan receiver generik setelah seluruh model aplikasi dimuat."""
    pre_save.connect(_remember_before, dispatch_uid="tenant_audit_pre_save", weak=False)
    post_save.connect(_record_saved, dispatch_uid="tenant_audit_post_save", weak=False)
    pre_delete.connect(_remember_deleted, dispatch_uid="tenant_audit_pre_delete", weak=False)
    post_delete.connect(_record_deleted, dispatch_uid="tenant_audit_post_delete", weak=False)
    m2m_changed.connect(_record_m2m, dispatch_uid="tenant_audit_m2m", weak=False)


def audited_model_labels():
    """Label model tenant dan finance yang masuk cakupan audit."""
    return tuple(
        model._meta.label_lower
        for app_label in ("tenancy", "finance")
        for model in apps.get_app_config(app_label).get_models()
        if model._meta.label not in _IGNORED_MODELS
    )
