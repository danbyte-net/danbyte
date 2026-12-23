"""A certificate request's private key follows an API token's switch too, so a
tool that fetched one lately keeps it, as 0080 did for the other secrets."""
from datetime import timedelta
from importlib import import_module

from django.db import migrations, models
from django.utils import timezone

before = import_module("auth_api.migrations.0080_token_reads_secrets")


def keep_who_read_keys(apps, schema_editor):
    Entry = apps.get_model("audit", "ChangeLogEntry")
    Token = apps.get_model("auth_api", "ApiToken")
    now = timezone.now()
    reads = Entry.objects.filter(
        action="reveal", via="api", object_type="monitoring.certificaterequest",
        timestamp__gte=now - timedelta(days=before.DAYS),
        user__isnull=False, tenant__isnull=False)
    for user, tenant, first, last in reads.order_by().values_list("user", "tenant").annotate(
            models.Min("timestamp"), models.Max("timestamp")):
        Token.objects.filter(
            models.Q(expires_at=None) | models.Q(expires_at__gt=now),
            user_id=user, tenant_id=tenant, kind="user", scope="full",
            created_at__lte=last, last_used_at__gte=first - before.SLACK,
        ).update(reads_secrets=True)


class Migration(migrations.Migration):

    dependencies = [
        ('audit', '0015_changelog_provision_action'),
        ('auth_api', '0080_token_reads_secrets'),
    ]

    operations = [migrations.RunPython(keep_who_read_keys, migrations.RunPython.noop)]
