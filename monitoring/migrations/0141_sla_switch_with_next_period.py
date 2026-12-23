"""Agreements that count stale as not measured, the old default, change to down
with their next period; rolling ones and those with no period running at their
next computation. Templates change now: they only shape new agreements.
See monitoring.sla_stale."""
from django.db import migrations
from django.db.models import OuterRef, Subquery
from django.db.models.functions import Coalesce, Now


def plan(apps, schema_editor):
    Agreement = apps.get_model("monitoring", "SlaAgreement")
    Result = apps.get_model("monitoring", "SlaPeriodResult")
    running = Result.objects.filter(
        agreement=OuterRef("pk"), state="open").order_by("-period_start")
    Agreement.objects.filter(count_stale_as="unmeasured").update(
        stale_down_from=Coalesce(Subquery(running.values("period_end")[:1]), Now()))
    apps.get_model("monitoring", "SlaTemplate").objects.filter(
        count_stale_as="unmeasured").update(count_stale_as="down")


class Migration(migrations.Migration):

    dependencies = [("monitoring", "0140_stale_counts_as_down")]

    operations = [migrations.RunPython(plan, migrations.RunPython.noop, elidable=False)]
