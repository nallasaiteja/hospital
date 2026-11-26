from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.core'
    verbose_name = 'Hospital Core & Facilities'

    def ready(self):
        import apps.core.tenant_signals  # noqa: F401
        from apps.core.tenant_middleware import install_global_drf_tenant_guard
        install_global_drf_tenant_guard()
