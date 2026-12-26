"""The scheduled drift check started every enabled target; now only those marked
for it. Where it is on today they are marked, so that a check doesn't stop
silently; an upgrade note names them. Where it is off nothing is marked."""
from django.db import migrations


def mark(apps, schema_editor):
    settings = apps.get_model("core", "DeploymentSettings").objects.filter(pk=1).first()
    if settings is None or not settings.config_drift_enabled:
        return
    apps.get_model("integrations", "AutomationTarget").objects.filter(
        enabled=True, tenant__is_active=True).update(drift_check=True)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0093_scheduled_job"),
        ("integrations", "0068_target_drift_check"),
    ]

    operations = [migrations.RunPython(mark, migrations.RunPython.noop, elidable=False)]
