from django.core.management.base import BaseCommand
from tenancy.models import Feature, Plan, PlanFeature


FEATURES = [
    ("dashboard", "Dashboard", True, False, 10, None),
    ("stock-material", "Stock Material", True, False, 20, None),
    ("production-baglog", "Produksi Baglog", False, False, 30, None),
    ("mixing", "Mixing", False, False, 31, "production-baglog"),
    ("logging", "Logging", False, False, 32, "production-baglog"),
    ("sterilization", "Sterilisasi", False, False, 33, "production-baglog"),
    ("inoculation", "Inokulasi", False, False, 34, "production-baglog"),
    ("production-overhead", "Overhead Produksi", False, False, 35, "production-baglog"),
    ("hpp-report", "Laporan HPP", False, False, 36, "production-baglog"),
    ("baglog-stock", "Manajemen Baglog", False, False, 37, None),
    ("sales", "Penjualan", False, False, 40, None),
    ("mushroom-sales", "Panen", False, False, 41, None),
    ("mushroom-harvest", "Catatan Panen", False, False, 42, "mushroom-sales"),
    ("mushroom-invoice", "Penjualan Jamur Segar", False, False, 43, "mushroom-sales"),
    ("finance", "Keuangan", False, False, 45, None),
    ("hr", "HR", False, False, 50, None),
    ("seed-production", "Produksi Bibit", False, False, 60, None),
    ("customer", "Customer", False, False, 70, None),
    ("portal-customer", "Portal Pelanggan", False, False, 80, None),
    ("settings", "Pengaturan", True, False, 90, None),
    ("audit-trail", "Riwayat Perubahan", False, False, 95, None),
]


class Command(BaseCommand):
    help = "Seed katalog fitur dan paket Basic, Pro, Premium sesuai spesifikasi awal."

    def handle(self, *args, **options):
        features = {}
        for code, name, core, addon, order, parent_code in FEATURES:
            feature, _ = Feature.objects.update_or_create(
                code=code,
                defaults={
                    "name": name, "is_core": core, "is_addon": addon,
                    "sort_order": order, "is_active": True,
                    "parent": features.get(parent_code),
                },
            )
            features[code] = feature
        for plan in Plan.objects.all():
            if plan.features.filter(code="production-baglog").exists():
                PlanFeature.objects.get_or_create(plan=plan, feature=features["baglog-stock"])
        plan_specs = {
            Plan.Code.BASIC: ("Basic", "Paket dasar untuk budidaya dan penjualan", ["dashboard", "stock-material", "settings", "production-baglog", "mixing", "logging", "sterilization", "inoculation", "production-overhead", "hpp-report", "baglog-stock", "sales", "mushroom-sales", "mushroom-harvest", "mushroom-invoice", "finance", "audit-trail"]),
            Plan.Code.PRO: ("Pro", "Paket Basic ditambah HR, produksi bibit, dan Customer", ["dashboard", "stock-material", "settings", "production-baglog", "mixing", "logging", "sterilization", "inoculation", "production-overhead", "hpp-report", "baglog-stock", "sales", "mushroom-sales", "mushroom-harvest", "mushroom-invoice", "finance", "hr", "seed-production", "customer", "audit-trail"]),
            Plan.Code.PREMIUM: ("Premium", "Semua modul yang tersedia", list(features)),
        }
        for order, (code, (name, description, feature_codes)) in enumerate(plan_specs.items()):
            plan, _ = Plan.objects.update_or_create(code=code, defaults={"name": name, "description": description, "sort_order": order, "is_active": True})
            PlanFeature.objects.filter(plan=plan).exclude(feature__code__in=feature_codes).delete()
            for feature_code in feature_codes:
                PlanFeature.objects.get_or_create(plan=plan, feature=features[feature_code])
        self.stdout.write(self.style.SUCCESS("Katalog paket dan fitur berhasil disiapkan."))
