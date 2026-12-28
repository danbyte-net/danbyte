"""Alerts that are open now don't start their steps again at the next handover:
only those that open from now on do."""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("oncall", "0011_calendar_link"),
    ]

    operations = [
        migrations.AddField(
            model_name="oncallalert",
            name="handed_over",
            field=models.BooleanField(default=True, db_default=True),
        ),
        migrations.AlterField(
            model_name="oncallalert",
            name="handed_over",
            field=models.BooleanField(default=False, db_default=False),
        ),
    ]
