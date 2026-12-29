from django.db import migrations
from django.utils import timezone


def read_again(apps, schema_editor):
    """The marks say now which line has another value. The next sync or the night reads
    all of it again."""
    apps.get_model("compliance", "ConfigRead").objects.filter(due_at__isnull=True).exclude(
        source="").update(due_at=timezone.now())


class Migration(migrations.Migration):

    dependencies = [
        ("compliance", "0023_config_marks"),
    ]

    operations = [
        migrations.RunPython(read_again, migrations.RunPython.noop, elidable=True),
    ]
