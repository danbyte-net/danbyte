"""API tokens stop reading stored secrets unless they are allowed to.

A token that read one lately keeps doing so, or a push tool would find its keys
gone after the upgrade. The change log names the person and the tenant of such a
read, not the token, so it is every token of that person there that could have
made it. The After an upgrade card names them (core.upgrade_notes)."""
from datetime import timedelta

from django.db import migrations, models
from django.utils import timezone

DAYS = 90
#: ``last_used_at`` is written at most once in five minutes.
SLACK = timedelta(minutes=10)


def keep_who_read(apps, schema_editor):
    Entry = apps.get_model("audit", "ChangeLogEntry")
    Token = apps.get_model("auth_api", "ApiToken")
    now = timezone.now()
    reads = Entry.objects.filter(
        action="reveal", via="api", timestamp__gte=now - timedelta(days=DAYS),
        user__isnull=False, tenant__isnull=False,
    ).exclude(object_type="monitoring.certificaterequest")
    for user, tenant, first, last in reads.order_by().values_list("user", "tenant").annotate(
            models.Min("timestamp"), models.Max("timestamp")):
        Token.objects.filter(
            models.Q(expires_at=None) | models.Q(expires_at__gt=now),
            user_id=user, tenant_id=tenant, kind="user", scope="full",
            created_at__lte=last, last_used_at__gte=first - SLACK,
        ).update(reads_secrets=True)


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0015_changelog_provision_action'),
        ('auth_api', '0079_saml_proof'),
    ]

    operations = [
        migrations.AddField(
            model_name='apitoken',
            name='reads_secrets',
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.RunPython(keep_who_read, migrations.RunPython.noop),
    ]
