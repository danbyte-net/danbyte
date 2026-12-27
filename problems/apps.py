from django.apps import AppConfig


class ProblemsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "problems"
    verbose_name = "Problems"

    def ready(self):
        from api.io import ExportOnlyIOHandler, no_io, register_io

        from .models import ProblemRule

        no_io("problem")
        # Its picks and limits are only checked by the API.
        register_io(type("IO_ProblemRule", (ExportOnlyIOHandler,), {"model": ProblemRule})())
