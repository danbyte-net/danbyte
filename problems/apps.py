from django.apps import AppConfig


class ProblemsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "problems"
    verbose_name = "Problems"

    def ready(self):
        from api.io import ExportOnlyIOHandler, no_io, register_io
        from planning.signals import change_set_merged

        from . import sets
        from .models import ProblemRule

        change_set_merged.connect(sets.note_merged, dispatch_uid="problems.sets")
        no_io("problem")
        # Its picks and limits are only checked by the API.
        register_io(type("IO_ProblemRule", (ExportOnlyIOHandler,), {"model": ProblemRule})())
