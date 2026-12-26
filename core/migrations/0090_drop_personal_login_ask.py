from django.db import migrations


class Migration(migrations.Migration):
    """Told by ``prove_ask`` now."""

    dependencies = [
        ("core", "0089_prove_setting"),
    ]

    operations = [
        migrations.RemoveField(model_name="deploymentsettings", name="personal_login_ask"),
    ]
