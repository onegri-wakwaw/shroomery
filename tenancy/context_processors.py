from django.conf import settings
from django.core.cache import cache
from .models import Feature, Membership
from .services import feature_enabled


def _get_nav_features(request, tenant):
    """Build nav_features with caching (5 min TTL)."""
    cache_key = f"nav_features:{request.user.pk}:{tenant.pk if tenant else 'none'}"
    nav_features = cache.get(cache_key)
    if nav_features is not None:
        return nav_features
    
    route_map = {
        "dashboard": "dashboard", "stock-material": "material-list",
        "customer": "customer-list", "mixing": "mixing-home",
        "logging": "logging-home",
        "sterilization": "sterilization-home",
        "inoculation": "inoculation-home",
        "production-overhead": "production-overhead",
        "hpp-report": "hpp-report",
        "mushroom-harvest": "harvest-home",
        "mushroom-invoice": "mushroom-invoice",
        "portal-customer": "portal-management",
        "finance": "finance-dashboard",
        "audit-trail": "audit-trail",
    }
    features = Feature.objects.filter(is_active=True, parent__isnull=True).prefetch_related("children").order_by("sort_order", "name")
    nav_features = []
    if tenant:
        for feature in features:
            if not feature_enabled(tenant, feature.code):
                continue
            children = [
                {"feature": child, "url_name": route_map.get(child.code)}
                for child in feature.children.all()
                if child.is_active and child.code in route_map and feature_enabled(tenant, child.code)
            ]
            url_name = route_map.get(feature.code)
            if url_name or children:
                nav_features.append({"feature": feature, "url_name": url_name, "children": children})
    cache.set(cache_key, nav_features, 300)  # 5 menit
    return nav_features


def shell_context(request):
    if not request.user.is_authenticated:
        return {"tenant": None, "tenant_memberships": [], "nav_features": [], "STATIC_VERSION": settings.STATIC_VERSION}
    memberships = Membership.objects.filter(user=request.user, is_active=True, tenant__status="active").select_related("tenant")
    tenant = getattr(request, "tenant", None)
    nav_features = _get_nav_features(request, tenant)
    return {
        "tenant": tenant,
        "tenant_memberships": memberships,
        "nav_features": nav_features,
        "seed_production_settings_available": bool(tenant),
        "audit_trail_available": bool(tenant and feature_enabled(tenant, "audit-trail")),
        "seed_module_available": bool(tenant and feature_enabled(tenant, "seed-production")),
        "baglog_stock_available": bool(tenant and feature_enabled(tenant, "baglog-stock")),
        "production_baglog_available": bool(tenant and feature_enabled(tenant, "production-baglog")),
        "STATIC_VERSION": settings.STATIC_VERSION,
    }
