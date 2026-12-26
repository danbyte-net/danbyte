from django.db import migrations, models


def same_for_both(apps, schema_editor):
    """The one switch stood for both, so both start where it was."""
    apps.get_model("core", "TenantSettings").objects.update(
        override_device_fields=models.F("override_human_ids"))


class Migration(migrations.Migration):
    """Object numbers and device fields each get a switch of their own."""

    dependencies = [
        ("core", "0090_drop_personal_login_ask"),
    ]

    operations = [
        migrations.RenameField(
            model_name="tenantsettings", old_name="override_ui", new_name="override_human_ids"),
        migrations.AddField(
            model_name="tenantsettings",
            name="override_device_fields",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.RunPython(same_for_both, migrations.RunPython.noop),
    ]
