from django.apps import AppConfig


class IntegrationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "integrations"

    def ready(self):
        from . import (
            catalyst_runs,  # noqa: F401 - registers the accept run
            dispatch,
            drift_history,
            script_targets,
            webhooks,
        )

        webhooks.connect()
        dispatch.connect()
        script_targets.connect()
        drift_history.connect()
