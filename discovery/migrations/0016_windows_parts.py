"""What could be read of a Windows host, and the right name for the ones read so far."""
import re

from django.db import migrations, models

CLIENT = re.compile(r"^(?:Microsoft )?Windows (?:10|11)\b\s*", re.IGNORECASE)


def rename(apps, schema_editor):
    """Windows 11 was stored as "Windows 10 Pro", as its registry has it. A
    client is named by its build (22000 is the first of Windows 11), with the
    release behind it. Servers keep their name."""
    Fact = apps.get_model("discovery", "HostOsFact")
    for f in Fact.objects.filter(os_id="windows", installation_type__iexact="client").only(
            "pk", "pretty_name", "build", "display_version").iterator():
        if not f.build.isdigit() or int(f.build) < 10240 or not CLIENT.match(f.pretty_name):
            continue
        words = CLIENT.sub("", f.pretty_name)
        if f.display_version and f.display_version.lower() not in words.lower().split():
            words = f"{words} {f.display_version}"
        name = " ".join(f"Windows {11 if int(f.build) >= 22000 else 10} {words}".split())[:128]
        if name != f.pretty_name:
            Fact.objects.filter(pk=f.pk).update(pretty_name=name)


class Migration(migrations.Migration):

    dependencies = [
        ("discovery", "0015_accepted_on_address"),
    ]

    operations = [
        migrations.AddField(
            model_name="hostosfact",
            name="windows_parts",
            field=models.JSONField(blank=True, db_default={}, default=dict),
        ),
        migrations.RunPython(rename, migrations.RunPython.noop),
    ]
