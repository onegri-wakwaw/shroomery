from django.apps import AppConfig


class TenancyConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "tenancy"

    def ready(self):
        # Daftarkan invalidasi token dan audit perubahan model.
        from . import signals  # noqa: F401
        from .audit_trail import register_audit_signals

        register_audit_signals()
