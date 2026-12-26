from django.apps import AppConfig


class DeliveriesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "deliveries"

    def ready(self):
        # A device or part changed or removed by hand settles its delivery.
        from . import signals  # noqa: F401
