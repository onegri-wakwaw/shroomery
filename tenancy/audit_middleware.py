"""Meneruskan konteks request web maupun API ke pencatatan audit."""

from .audit_trail import reset_audit_request, set_audit_request
from .models import Membership, Tenant, TenantAuditLog


class AuditRequestMiddleware:
    """Set konteks aktor sepanjang request web dan bersihkan setelah selesai."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = set_audit_request(request)
        try:
            return self.get_response(request)
        finally:
            reset_audit_request(token)


class AuditTrailAPIViewMixin:
    """Gunakan aktor DRF (termasuk token) untuk perubahan dan baca API."""

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self._audit_request_token = set_audit_request(request)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        token = getattr(self, "_audit_request_token", None)
        try:
            user = request.user
            if (
                token is not None
                and user.is_authenticated
                and request.method == "GET"
                and response.status_code < 400
            ):
                tenant = self._audit_tenant(request)
                if tenant is not None:
                    TenantAuditLog.objects.create(
                        tenant_key=tenant.pk,
                        tenant_name=tenant.name,
                        actor_key=user.pk,
                        actor_label=user.get_username()[:150],
                        action=TenantAuditLog.Action.READ,
                        object_type="system.apirequest",
                        object_id="-",
                        object_label="Baca data API",
                        after={
                            "method": request.method,
                            "path": request.path[:255],
                            "status": response.status_code,
                        },
                        source=TenantAuditLog.Source.API,
                        request_path=request.path[:255],
                    )
        finally:
            if token is not None:
                reset_audit_request(token)
                self._audit_request_token = None
        return response

    @staticmethod
    def _audit_tenant(request):
        raw_id = request.headers.get("X-Tenant-ID")
        tenant = getattr(request._request, "tenant", None)
        if raw_id:
            if not str(raw_id).isdecimal():
                return None
            tenant = Tenant.objects.filter(pk=raw_id, status=Tenant.Status.ACTIVE).first()
        if tenant and Membership.objects.filter(
            user=request.user, tenant=tenant, is_active=True,
        ).exists():
            return tenant
        return None
