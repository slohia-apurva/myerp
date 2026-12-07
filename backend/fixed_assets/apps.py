from django.apps import AppConfig


class FixedAssetsConfig(AppConfig):
    name = "fixed_assets"
    verbose_name = "Fixed assets"

    def ready(self):
        from fixed_assets import api  # noqa: F401  (register import/export and files)
