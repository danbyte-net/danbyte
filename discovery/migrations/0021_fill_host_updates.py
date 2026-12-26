"""The updates of the hosts read so far, from the JSON their last read left.

``parse_day``, ``rows_of`` and ``was_read`` are those of ``discovery.host_updates``
as they were then: this runs the same whatever becomes of that module."""
import re
from datetime import UTC, date, datetime, timedelta

from django.db import migrations

CHUNK = 500
ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
US = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s|$)")
FILETIME = re.compile(r"^[0-9a-fA-F]{16}$")
KB = re.compile(r"^KB\d{4,8}$")
BUILD = re.compile(r"^\d{4,6}\.\d{1,7}$")


def parse_day(text):
    text = str(text or "").strip()
    try:
        if m := ISO.match(text):
            day = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := US.match(text):
            day = date(int(m[3]), int(m[1]), int(m[2]))
        elif FILETIME.match(text):
            day = (datetime(1601, 1, 1, tzinfo=UTC)
                   + timedelta(microseconds=int(text, 16) // 10)).date()
        else:
            return None
    except (ValueError, OverflowError):
        return None
    return day if date(2000, 1, 1) <= day <= date.today() + timedelta(days=2) else None


def rows_of(hotfixes):
    out = {}
    for h in hotfixes or []:
        if not isinstance(h, dict):
            continue
        kb = str(h.get("id") or "").strip().upper()
        build = "" if kb else str(h.get("build") or "").strip()
        if not (KB.match(kb) if kb else BUILD.match(build)):
            continue
        out[(kb, build)] = {"kind": str(h.get("description") or "")[:64] if kb else "",
                            "installed_on": parse_day(h.get("installed_on"))}
    return out


def was_read(hotfixes, parts):
    part = (parts or {}).get("hotfixes")
    return part.get("state") == "read" if part else bool(hotfixes)


def fill(apps, schema_editor):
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
