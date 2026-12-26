"""An accepted service said "Found by a service scan on <date>." in its
description. Where it came from and when it was last seen have columns of their
own now, so only that exact text is emptied; anything a user wrote stays."""
from django.db import migrations

SERVICE = r"^Found by a service scan on \d{4}-\d\d-\d\d\.$"


def empty(apps, schema_editor):
    apps.get_model("api", "Service").objects.filter(description__regex=SERVICE).update(
        description="")
    apps.get_model("api", "Application").objects.filter(description__in=(
        "Found by a service scan.", "Found by a package inventory.")).update(description="")


class Migration(migrations.Migration):
    dependencies = [("discovery", "0013_accepted_findings")]
    operations = [migrations.RunPython(empty, migrations.RunPython.noop)]
