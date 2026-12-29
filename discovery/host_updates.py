"""The updates installed on a host, and when it was last updated.

A read of a Windows host brings its updates (``danbyte_checks.inventory_windows``)
from WMI or, when the account may not ask WMI, from the registry. ``store``
writes them as rows of :class:`HostUpdate` beside the facts, with
``HostOsFact.last_updated_on`` and ``updates_read_at``.

A read that has no answer about the updates changes none of it: the account
was refused, Windows gave an error, or an Outpost from before 0.22 sent nothing.
What was known stays, with the day it was read. ``state`` says which it is.

The two columns on the fact belong to no OS. A package manager's own log can
fill them for Linux later.
"""
from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

from django.db.models import F, Q
from django.utils import timezone

from .models import HostUpdate

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
#: ``10/9/2024 12:00:00 AM``: WMI writes the month first in every language.
_US = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})(?:\s|$)")
#: Some updates have the raw FILETIME there: ``01cc6b1a2b3c4d5e``.
_FILETIME = re.compile(r"^[0-9a-fA-F]{16}$")
_KB = re.compile(r"^KB\d{4,8}$")
_BUILD = re.compile(r"^\d{4,6}\.\d{1,7}$")
CHUNK = 1000


def parse_day(text) -> date | None:
    """The day an update was installed, from what Windows wrote. None for
    anything that is no plausible day: a wrong one is worse than none."""
    text = str(text or "").strip()
    try:
        if m := _ISO.match(text):
            day = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := _US.match(text):
            day = date(int(m[3]), int(m[1]), int(m[2]))
        elif _FILETIME.match(text):
            day = (datetime(1601, 1, 1, tzinfo=UTC)
                   + timedelta(microseconds=int(text, 16) // 10)).date()
        else:
            return None
    except (ValueError, OverflowError):
        return None
    return day if date(2000, 1, 1) <= day <= date.today() + timedelta(days=2) else None


def rows_of(hotfixes) -> dict[tuple[str, str], dict]:
    """``{(kb, build): {kind, installed_on}}`` of what a read brought."""
    out: dict[tuple[str, str], dict] = {}
    for h in hotfixes or []:
        if not isinstance(h, dict):
            continue
        kb = str(h.get("id") or "").strip().upper()
        build = "" if kb else str(h.get("build") or "").strip()
        if not (_KB.match(kb) if kb else _BUILD.match(build)):
            continue
        out[(kb, build)] = {"kind": str(h.get("description") or "")[:64] if kb else "",
                            "installed_on": parse_day(h.get("installed_on"))}
    return out


def was_read(hotfixes, parts) -> bool:
    """Whether the read has an answer about the updates. One from before the
    parts were asked for says so only by naming some."""
    part = (parts or {}).get("hotfixes")
    return part.get("state") == "read" if part else bool(hotfixes)


def store(fact, os_facts: dict, now) -> None:
    """Replace the updates of ``fact``'s host by what ``os_facts`` brought."""
    on_host = {"device_id": fact.device_id, "virtual_machine_id": fact.virtual_machine_id}
    win = os_facts.get("windows") or {}
    if fact.os_id != "windows":
        if fact.updates_read_at is not None:
            HostUpdate.objects.filter(**on_host).delete()
            _stamp(fact, None, None)
        return
    if not was_read(win.get("hotfixes"), win.get("parts")):
        return
    wanted = rows_of(win.get("hotfixes"))
    gone, changed = [], []
    for row in HostUpdate.objects.filter(**on_host):
        new = wanted.pop((row.kb, row.build), None)
        if new is None:
            gone.append(row.pk)
        elif (row.kind, row.installed_on) != (new["kind"], new["installed_on"]):
            row.kind, row.installed_on = new["kind"], new["installed_on"]
            changed.append(row)
    if gone:
        HostUpdate.objects.filter(pk__in=gone).delete()
    HostUpdate.objects.bulk_update(changed, ["kind", "installed_on"], batch_size=CHUNK)
    HostUpdate.objects.bulk_create(
        [HostUpdate(tenant_id=fact.tenant_id, **on_host, kb=kb, build=build, **v)
         for (kb, build), v in wanted.items()], batch_size=CHUNK)
    newest = HostUpdate.objects.filter(**on_host, installed_on__isnull=False).order_by(
        "-installed_on").values_list("installed_on", flat=True).first()
    _stamp(fact, now, newest)


def _stamp(fact, read_at, newest) -> None:
    fact.updates_read_at, fact.last_updated_on = read_at, newest
    fact.save(update_fields=["updates_read_at", "last_updated_on"])


def state(fact) -> dict | None:
    """What is known about the updates of a host, None for one without any
    notion of them (not Windows).

    ``state`` is of the last read: ``read``, ``refused``, ``failed`` or
    ``unknown`` (nobody noted it). ``read_at`` is when the list was last read:
    older than the read of the host when that one had no answer."""
    if fact is None or fact.os_id != "windows":
        return None
    part = (fact.windows_parts or {}).get("hotfixes") or {}
    said = part.get("state")
    if said not in ("read", "refused", "failed"):
        said = "read" if fact.updates_read_at == fact.collected_at else "unknown"
    return {"state": said, "source": part.get("source") or "", "error": part.get("error") or "",
            "read_at": fact.updates_read_at, "last_updated_on": fact.last_updated_on}


# ─── the Devices and VMs lists ───────────────────────────────────────────────

LABELS = {"30": "Last 30 days", "60": "31 to 60 days ago", "90": "61 to 90 days ago",
          "older": "More than 90 days ago", "__none__": "Not known"}


def older_than(days: int, path: str = "os_fact__") -> Q:
    """Hosts whose newest update is more than ``days`` days old."""
    return Q(**{f"{path}last_updated_on__lt": timezone.localdate() - timedelta(days=days)})


def buckets(request, path: str = "os_fact__") -> dict[str, Q]:
    """The lists' ``os_updated`` facet (``api.list_table.Facet``)."""
    today = timezone.localdate()
    since = {d: today - timedelta(days=d) for d in (30, 60, 90)}
    on = f"{path}last_updated_on"
    return {
        "30": Q(**{f"{on}__gte": since[30]}),
        "60": Q(**{f"{on}__gte": since[60], f"{on}__lt": since[30]}),
        "90": Q(**{f"{on}__gte": since[90], f"{on}__lt": since[60]}),
        "older": older_than(90, path),
        "__none__": Q(**{f"{on}__isnull": True}),
    }


def for_list(qs, request):
    """Devices or VMs with ``os_updated_on``, the day of the newest update, cut
    to ``?os_updated_older_than=<days>``."""
    from rest_framework.exceptions import ValidationError

    qs = qs.annotate(os_updated_on=F("os_fact__last_updated_on"))
    raw = (request.query_params.get("os_updated_older_than") or "").strip()
    if not raw:
        return qs
    if not raw.isdecimal() or int(raw) > 36_500:
        raise ValidationError({"os_updated_older_than": "A number of days."})
    return qs.filter(older_than(int(raw)))
