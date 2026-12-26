from django.apps import AppConfig


class BlueprintsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "blueprints"
    verbose_name = "Blueprints"

    def ready(self):
        from . import staging, versions

        staging.connect()
        versions.connect()
