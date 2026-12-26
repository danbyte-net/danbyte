"""The antivirus programs of a Windows host (``danbyte_checks.windows_facts``).

``store`` replaces what the last read left. Three answers stay apart on
``HostOsFact.antivirus``: ``found``, ``none`` (the list of Windows Security was read and
nothing in it is on) and ``unknown`` (nobody could look). A read that could not look
drops the rows of the one before: an antivirus seen last month is no answer for today.
"""
from __future__ import annotations

from django.utils.dateparse import parse_datetime

from danbyte_checks import windows_facts

from .models import HostAntivirus


def store(fact, os_facts: dict, now) -> None:
    win = (os_facts.get("windows") or {}) if fact.os_id == "windows" else {}
    found = win.get("antivirus") or []
    answer = windows_facts.summary(found, win.get("parts") or {})
    if not answer:
        if not fact.antivirus:
            return
        found = []
    if fact.antivirus != answer:
        fact.antivirus = answer
        fact.save(update_fields=["antivirus"])
    on_host = {"device_id": fact.device_id, "virtual_machine_id": fact.virtual_machine_id}
    HostAntivirus.objects.filter(**on_host).delete()
    HostAntivirus.objects.bulk_create([
        HostAntivirus(tenant_id=fact.tenant_id, **on_host, name=a["name"], builtin=a["builtin"],
                      state=a["state"], sources=a["sources"], seen_at=now,
                      signatures_at=parse_datetime(a["signatures_at"])
                      if a["signatures_at"] else None)
        for a in found])


def as_dict(fact) -> list[dict]:
    """The rows of a host for its page, Defender first."""
    if fact is None or fact.os_id != "windows":
        return []
    rows = HostAntivirus.objects.filter(
        tenant_id=fact.tenant_id, device_id=fact.device_id,
        virtual_machine_id=fact.virtual_machine_id).order_by("-builtin", "name")
    return [{"name": a.name, "builtin": a.builtin, "state": a.state,
             "signatures_at": a.signatures_at, "sources": a.sources} for a in rows]


#: What a part is called in the result of a run.
_PARTS = (("programs", "all programs"), ("hotfixes", "updates"),
          ("features", "roles and features"), ("framework", ".NET Framework"),
          ("dotnet", ".NET"), ("antivirus", "list of antivirus programs"),
          ("defender", "Microsoft Defender"))


def not_read(parts: dict) -> str:
    """``Not allowed to read: updates, roles and features (0x80041003).`` for the result
    of a run, or blank when everything was read."""
    out = []
    for state, words in (("refused", "Not allowed to read"), ("failed", "Could not read")):
        by_error: dict[str, list[str]] = {}
        for key, label in _PARTS:
            part = (parts or {}).get(key) or {}
            if part.get("state") == state:
                by_error.setdefault(part.get("error") or "", []).append(label)
        if by_error:
            out.append(f"{words}: " + "; ".join(
                ", ".join(labels) + (f" ({error})" if error else "")
                for error, labels in by_error.items()) + ".")
    return " ".join(out)
