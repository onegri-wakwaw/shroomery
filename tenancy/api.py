from rest_framework import permissions, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Material, MaterialBalance, Membership, Tenant
from .serializers import MaterialSerializer
from .audit_middleware import AuditTrailAPIViewMixin
from .services import feature_enabled


class MaterialViewSet(AuditTrailAPIViewMixin, viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MaterialSerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["tenant"] = self.get_tenant()
        return context

    def get_tenant(self):
        raw_id = self.request.headers.get("X-Tenant-ID")
        tenant = self.request.tenant
        if raw_id:
            if not str(raw_id).isdecimal():
                raise PermissionDenied("Tenant tidak tersedia untuk pengguna ini.")
            tenant = Tenant.objects.filter(pk=raw_id, status=Tenant.Status.ACTIVE).first()
            if not tenant or not Membership.objects.filter(user=self.request.user, tenant=tenant, is_active=True).exists():
                raise PermissionDenied("Tenant tidak tersedia untuk pengguna ini.")
        if not tenant or not Membership.objects.filter(user=self.request.user, tenant=tenant, is_active=True).exists():
            raise PermissionDenied("Membership tenant aktif diperlukan.")
        return tenant

    def get_queryset(self):
        tenant = self.get_tenant()
        if not feature_enabled(tenant, "stock-material"):
            raise PermissionDenied("Modul Stock Material tidak aktif.")
        return Material.objects.filter(tenant=tenant).select_related("unit", "balance").prefetch_related("production_phases")

    def check_write_role(self):
        membership = Membership.objects.filter(user=self.request.user, tenant=self.get_tenant(), is_active=True).first()
        if not membership or membership.role not in [Membership.Role.OWNER, Membership.Role.ADMIN, Membership.Role.MANAGER]:
            raise PermissionDenied("Peran Anda hanya memiliki akses baca.")

    def perform_create(self, serializer):
        self.check_write_role()
        material = serializer.save(tenant=self.get_tenant())
        MaterialBalance.objects.get_or_create(material=material)

    def perform_update(self, serializer):
        self.check_write_role()
        serializer.save()

    def perform_destroy(self, instance):
        self.check_write_role()
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])


class TenantInfoView(AuditTrailAPIViewMixin, APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        tenant_id = request.headers.get("X-Tenant-ID")
        tenant = request.tenant
        if tenant_id:
            if not str(tenant_id).isdecimal():
                raise PermissionDenied("Tenant tidak tersedia untuk pengguna ini.")
            tenant = Tenant.objects.filter(pk=tenant_id, status=Tenant.Status.ACTIVE).first()
            if not tenant or not Membership.objects.filter(user=request.user, tenant=tenant, is_active=True).exists():
                raise PermissionDenied("Tenant tidak tersedia untuk pengguna ini.")
        if not tenant or not Membership.objects.filter(user=request.user, tenant=tenant, is_active=True).exists():
            raise PermissionDenied("Membership tenant aktif diperlukan.")
        membership = Membership.objects.get(user=request.user, tenant=tenant, is_active=True)
        subscription = tenant.current_subscription
        return Response({
            "id": tenant.id,
            "name": tenant.name,
            "role": membership.role,
            "subscription": subscription.plan.code if subscription else None,
        })
