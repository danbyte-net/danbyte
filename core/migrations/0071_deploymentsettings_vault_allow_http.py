from django.db import migrations, models


def keep_working_http_vaults(apps, schema_editor):
    """An install already pointed at an http:// Vault keeps working: it gets
    the opt-in the new check asks for. New addresses need it set by hand."""
    DeploymentSettings = apps.get_model("core", "DeploymentSettings")
    DeploymentSettings.objects.filter(vault_addr__istartswith="http://").update(
        vault_allow_http=True
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0070_stored_config_retention"),
    ]

    operations = [
        migrations.AddField(
            model_name="deploymentsettings",
            name="vault_allow_http",
            field=models.BooleanField(
                db_default=False, default=False,
                help_text="Allow a plain http:// Vault address.",
            ),
        ),
        migrations.RunPython(keep_working_http_vaults, migrations.RunPython.noop),
    ]
