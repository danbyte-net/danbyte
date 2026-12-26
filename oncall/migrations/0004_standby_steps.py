"""The standby is step 2 now: the second moves from 2 to 3, the fallback to 4."""
from django.db import migrations


def move(apps, schema_editor):
    # The later step first: one step of an alert can't be there twice.
    for name in ("AlertDelivery", "OnCallAlert"):
        rows = apps.get_model("oncall", name).objects
        rows.filter(step=3).update(step=4)
        rows.filter(step=2).update(step=3)


def back(apps, schema_editor):
    for name in ("AlertDelivery", "OnCallAlert"):
        rows = apps.get_model("oncall", name).objects
        rows.filter(step=3).update(step=2)
        rows.filter(step=4).update(step=3)


class Migration(migrations.Migration):

    dependencies = [("oncall", "0003_standby")]

    operations = [migrations.RunPython(move, back)]
