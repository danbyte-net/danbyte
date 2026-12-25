from django.apps import AppConfig


class ComplianceConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "compliance"

    def ready(self):
        from . import auto_tags, interfaces, os_support, tag_uses

        # A tag that gives access is never one a rule sets.
        tag_uses.connect()
        auto_tags.connect()
        interfaces.connect()
        os_support.connect()
