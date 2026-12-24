"""The updates of the hosts read so far, from the JSON their last read left."""
from django.db import migrations

CHUNK = 500


def fill(apps, schema_editor):
    from discovery.host_updates import rows_of, was_read

    Fact = apps.get_model("discovery", "HostOsFact")
    Update = apps.get_model("discovery", "HostUpdate")
    facts, rows = [], []

    def flush():
        Update.objects.bulk_create(rows, batch_size=2000, ignore_conflicts=True)
        Fact.objects.bulk_update(facts, ["updates_read_at", "last_updated_on"])
        facts.clear()
        rows.clear()

    for f in Fact.objects.filter(os_id="windows").only(
            "pk", "tenant_id", "device_id", "virtual_machine_id", "hotfixes",
            "windows_parts", "collected_at").iterator(chunk_size=CHUNK):
        if not was_read(f.hotfixes, f.windows_parts):
            continue
        found = rows_of(f.hotfixes)
        rows += [Update(tenant_id=f.tenant_id, device_id=f.device_id,
                        virtual_machine_id=f.virtual_machine_id, kb=kb, build=build, **v)
                 for (kb, build), v in found.items()]
        f.updates_read_at = f.collected_at
        f.last_updated_on = max((v["installed_on"] for v in found.values()
                                 if v["installed_on"]), default=None)
        facts.append(f)
        if len(facts) >= CHUNK:
            flush()
    flush()


class Migration(migrations.Migration):

    dependencies = [
        ("discovery", "0020_host_updates"),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
