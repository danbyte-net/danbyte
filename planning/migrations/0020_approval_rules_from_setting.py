"""The setting "A second person must approve" becomes the rule it stood for:
always, one technical approval by anybody who may give it (#582).

A set that is approved now keeps its approval: it gets the row the rules count.
Without it, it would have to be approved again after the upgrade.

A second run changes nothing. Reverse is a no-op: the setting itself stays on,
and is what an older release goes by.
"""
from django.db import migrations


def forwards(apps, schema_editor):
    ApprovalRule = apps.get_model("planning", "ApprovalRule")
    Approval = apps.get_model("planning", "ChangeSetApproval")
    ChangeSet = apps.get_model("planning", "ChangeSet")
    Event = apps.get_model("planning", "ChangeSetEvent")
    TenantSettings = apps.get_model("core", "TenantSettings")

    for tenant in TenantSettings.objects.filter(
            change_sets_need_approval=True).values_list("tenant_id", flat=True):
        if not ApprovalRule.objects.filter(tenant_id=tenant).exists():
            ApprovalRule.objects.create(tenant_id=tenant, when="always", technical=1)
    for cs in ChangeSet.objects.filter(state="approved"):
        if Approval.objects.filter(change_set=cs).exists():
            continue
        said = Event.objects.filter(change_set=cs, kind="approved").order_by(
            "-created_at").first()
        row = Approval.objects.create(
            change_set=cs, kind="technical", user_id=cs.approved_by_id,
            user_name=said.user_name if said else "", token=cs.approved_token)
        if cs.approved_at:
            Approval.objects.filter(pk=row.pk).update(created_at=cs.approved_at)


class Migration(migrations.Migration):

    dependencies = [
        ("planning", "0019_approval_rules"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
