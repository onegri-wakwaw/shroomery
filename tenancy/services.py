from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone
from .models import Feature, Membership, Subscription, TenantFeatureAddon


def membership_for(user, tenant):
    if not user.is_authenticated or tenant is None:
        return None
    return Membership.objects.filter(user=user, tenant=tenant, is_active=True).first()


def user_can_access_tenant(user, tenant):
    return bool(user.is_authenticated and tenant and (user.is_superuser or membership_for(user, tenant)))


def feature_enabled(tenant, code):
    """Resolve one entitlement explicitly; parent access never implies subfeature access."""
    feature = Feature.objects.filter(code=code, is_active=True).first()
    if feature is None:
        return False
    if feature.is_core:
        return True
    now = timezone.now()
    plan_grants = Subscription.objects.filter(
        tenant=tenant,
        status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING],
        plan__is_active=True,
        plan__features=feature,
    ).filter(models_q_expiry(now)).exists()
    addon_grant = TenantFeatureAddon.objects.filter(
        tenant=tenant, feature=feature, is_enabled=True, starts_at__lte=now,
    ).filter(models_q_addon_expiry(now)).exists()
    return plan_grants or addon_grant


def models_q_expiry(now):
    return Q(expires_at__isnull=True) | Q(expires_at__gt=now)


def models_q_addon_expiry(now):
    return Q(ends_at__isnull=True) | Q(ends_at__gt=now)


def invalidate_nav_cache(user_id, tenant_id):
    """Invalidate nav_features cache for a user/tenant pair."""
    cache_key = f"nav_features:{user_id}:{tenant_id}"
    cache.delete(cache_key)


def invalidate_tenant_nav_cache(tenant):
    """Hapus cache menu sidebar untuk seluruh anggota tenant.

    Dipakai saat paket langganan atau add-on tenant berubah supaya menu
    (mis. Portal Pelanggan) langsung mengikuti entitlement terbaru.
    """
    user_ids = Membership.objects.filter(tenant=tenant).values_list("user_id", flat=True)
    for user_id in user_ids:
        invalidate_nav_cache(user_id, tenant.pk)
