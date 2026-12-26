"""A certificate on file was read by the last run: a failed one removed it."""
from django.db import migrations
from django.db.models import F


def forwards(apps, schema_editor):
    apps.get_model("monitoring", "WatchedEndpoint").objects.filter(
        last_certificate__isnull=False, last_read_at__isnull=True
    ).update(last_read_at=F("last_run_at"))


class Migration(migrations.Migration):
    dependencies = [("monitoring", "0142_alerts_on_watched_endpoints")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
