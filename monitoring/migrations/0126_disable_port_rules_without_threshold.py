"""Switch off port utilization rules that compare against a threshold they
don't have (#555), ahead of the constraint in 0127.

Such a rule (condition above/below, threshold NULL) could not be evaluated;
the sweep skipped it. It is kept, disabled, so the operator can set a
threshold and turn it back on. Running it again changes nothing; reversing it
is a no-op.
"""

from django.db import migrations


def disable_rules_without_threshold(apps, schema_editor):
    rule = apps.get_model("monitoring", "PortUtilizationRule")
    rule.objects.filter(
        condition__in=("above", "below"), threshold_pct__isnull=True, enabled=True
    ).update(enabled=False)


class Migration(migrations.Migration):

    dependencies = [
        ("monitoring", "0125_maintenance_recurrence"),
    ]

    operations = [
        migrations.RunPython(disable_rules_without_threshold, migrations.RunPython.noop),
    ]
