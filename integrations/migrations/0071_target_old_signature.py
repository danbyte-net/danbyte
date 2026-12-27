"""A webhook runner now signs its result together with the run it is for. The
runners there are sign the body alone, so for webhook targets with a secret that
is still accepted until somebody turns it off; an upgrade note names them. A
target made from now on takes the new signature only."""
from django.db import migrations, models


def keep(apps, schema_editor):
    # An empty secret is stored as empty text, so nothing has to be decrypted.
    apps.get_model("integrations", "AutomationTarget").objects.filter(
        kind="webhook").exclude(token="").update(accept_old_signature=True)


class Migration(migrations.Migration):

    dependencies = [
        ("integrations", "0070_azure_source"),
    ]

    operations = [
        migrations.AddField(
            model_name="automationtarget",
            name="accept_old_signature",
            field=models.BooleanField(
                db_default=False, default=False,
                help_text="Accept results signed without the run id, from a webhook runner "
                          "that isn't changed yet. Can't be set on a new target."),
        ),
        migrations.AddField(
            model_name="automationtarget",
            name="old_signature_at",
            field=models.DateTimeField(blank=True, null=True, editable=False),
        ),
        migrations.RunPython(keep, migrations.RunPython.noop, elidable=False),
    ]
