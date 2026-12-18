from django.db import migrations, models
from django.utils import timezone


def mark_existing_installs_complete(apps, schema_editor):
    """An install that already holds data has been set up: the wizard must
    not open on it after the upgrade. Any site, or any tenant that finished
    or skipped the old wizard, counts. A fresh database has neither and is
    left alone, so the wizard opens for its first admin."""
    Site = apps.get_model("api", "Site")
    TenantSettings = apps.get_model("core", "TenantSettings")
    DeploymentSettings = apps.get_model("core", "DeploymentSettings")
    if not (Site.objects.exists()
            or TenantSettings.objects.filter(onboarding_dismissed=True).exists()):
        return
    now = timezone.now()
    updated = DeploymentSettings.objects.filter(
        pk=1, setup_completed_at__isnull=True
    ).update(setup_completed_at=now)
    if not updated and not DeploymentSettings.objects.filter(pk=1).exists():
        DeploymentSettings.objects.create(pk=1, setup_completed_at=now)


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0001_initial"),
        ("core", "0071_deploymentsettings_vault_allow_http"),
    ]

    operations = [
        migrations.AddField(
            model_name="deploymentsettings",
            name="setup_completed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="tenantsettings",
            name="onboarding_state",
            field=models.JSONField(blank=True, db_default={}, default=dict),
        ),
        migrations.RunPython(mark_existing_installs_complete, migrations.RunPython.noop),
    ]
