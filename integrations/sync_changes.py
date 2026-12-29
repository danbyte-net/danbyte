"""What one run of a virtualization source changed in Danbyte, as plain lines
for its sync log: "vm-one: 4 GB of memory, was 8 GB".

Nearly all of it is in the change log already, so :func:`listening` notes which
entries a run writes and :func:`lines` puts those in words. They are read back
from the database: what was rolled back isn't there, and secrets were masked
when they were stored. What the change log leaves out - the power of a VM, a
DNS record - is told with :func:`say`.
"""
from __future__ import annotations

import contextvars
import logging
from contextlib import contextmanager
from datetime import datetime

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist, ValidationError
from django.db.models import ForeignKey

from audit.context import listening as audit_listening
from audit.models import ChangeAction, ChangeLogEntry

logger = logging.getLogger("danbyte.virt_sync")

#: Lines in the log for one run. The log keeps 100 lines of all runs.
SHOWN = 50
CHUNK = 1000
TEXT = 80

#: What a run writes about itself, not about what is in Danbyte.
_OWN = ("integrations.virtualizationsource", "integrations.virtprefixlink")
_NAMES = {
    "dns_name": "DNS name", "primary_ip": "primary address", "mac_address": "MAC address",
    "mtu": "MTU", "vrf": "VRF", "vlan": "VLAN", "cidr": "range", "size_gb": "size",
    "ip_address": "address", "external_ip": "external address", "internal_ip": "internal address",
    "assigned_vm": "VM", "assigned_vm_interface": "VM interface", "links": "virtual networks",
    "zone_type": "type",
}
_KINDS = {
    "api.ipaddress": "IP address", "api.virtualmachine": "VM", "api.vminterface": "VM interface",
    "api.virtualmachinegroup": "VM group", "api.natrule": "NAT rule", "api.vrf": "VRF",
    "api.vlan": "VLAN", "api.macaddress": "MAC address", "integrations.dnszone": "DNS zone",
}

_said: contextvars.ContextVar = contextvars.ContextVar("virt_sync_said", default=None)


def clean(value, limit: int = TEXT) -> str:
    """A name from outside, on one line."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(value)).split())
    return text if len(text) <= limit else f"{text[:limit - 1]}…"


def say(name: str, what: str) -> None:
    """A change that the change log doesn't have. Nothing without a listener."""
    said = _said.get()
    if said is not None:
        said.append(f"{clean(name)}: {what}")


def say_power(name: str, now: str, before: str) -> None:
    was = f", was {clean(before).capitalize()}" if before else ""
    say(name, f"power is now {clean(now).capitalize() or 'unknown'}{was}")


def say_facts(name: str, now: dict, before: dict) -> None:
    """The size and the tags of a VM in a cloud. They are on its page only."""
    if now.get("size") and before.get("size") and now["size"] != before["size"]:
        say(name, f"size is now {clean(now['size'])}, was {clean(before['size'])}")
    tags, old = now.get("tags") or {}, before.get("tags") or {}
    for key in sorted({*tags, *old}):
        value, was = (f"{clean(key)}: {clean(t[key])}" if key in t else "" for t in (tags, old))
        if value != was:
            say(name, f"tag {value} added" if not was else f"tag {was} removed" if not value
                else f"tag is now {value}, was {clean(old[key]) or 'empty'}")


@contextmanager
def if_kept():
    """What is said in the block is taken back when the block fails, as its
    writes are."""
    said = _said.get()
    before = len(said) if said is not None else 0
    try:
        yield
    except BaseException:
        if said is not None:
            del said[before:]
        raise


@contextmanager
def listening():
    """Yields what :func:`lines` needs."""
    said: list = []
    token = _said.set(said)
    try:
        with audit_listening() as entries:
            yield said, entries
    finally:
        _said.reset(token)


# ─── In words ────────────────────────────────────────────────────────────────


def _gb(mb) -> str:
    return f"{mb / 1024:g} GB" if mb % 512 == 0 and mb >= 1024 else f"{mb} MB"


def _value(model, field: str, value) -> str | None:
    """How a stored value reads. None when it doesn't say anything in a line."""
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict | list) or value == "•••":
        return None
    try:
        found = model._meta.get_field(field)
    except FieldDoesNotExist:
        return None
    if isinstance(found, ForeignKey):
        try:
            row = found.related_model._default_manager.filter(pk=value).first()
        except (ValidationError, ValueError, TypeError):
            row = None
        return clean(row) if row is not None else None
    if field == "size_gb":
        return f"{value} GB"
    if found.choices:
        return clean(dict(found.flatchoices).get(value, value))
    if found.get_internal_type() == "UUIDField":
        return None
    return clean(value)


def _changed(model, field: str, old, new) -> str:
    if field == "missing_since" and model._meta.model_name == "dnszone":
        return "no longer in Azure" if new else "in Azure again"
    was = ", was {}" if old else ""
    if field == "memory_mb" and new:
        return f"{_gb(new)} of memory" + was.format(_gb(old or 0))
    if field == "disk_gb" and new:
        return f"{new} GB of disk" + was.format(f"{old} GB")
    if field == "vcpus" and new:
        return f"{new} vCPU{'' if new == 1 else 's'}" + was.format(old)
    try:
        label = _NAMES.get(field) or str(model._meta.get_field(field).verbose_name)
    except FieldDoesNotExist:
        label = field.replace("_", " ")
    now, before = _value(model, field, new), _value(model, field, old)
    if now is None or isinstance(new, str) and _is_time(new):
        return f"{label} changed"
    return f"{label} is now {now or 'empty'}" + (f", was {before}" if before else "")


def _is_time(text: str) -> bool:
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


def _entries(pks: list) -> list[dict]:
    """One row for each object that changed, in the order it began. Several
    writes to one object in a run are one change."""
    out: dict[tuple, dict] = {}
    for start in range(0, len(pks), CHUNK):
        part = pks[start:start + CHUNK]
        rows = {r["pk"]: r for r in ChangeLogEntry.objects.filter(pk__in=part).values(
            "pk", "object_type", "object_id", "object_repr", "object_label", "action", "changes")}
        for row in (rows[pk] for pk in part if pk in rows):
            if row["object_type"] in _OWN:
                continue
            key = row["object_type"], row["object_id"]
            held = out.setdefault(key, {**row, "changes": {}})
            held["object_repr"] = row["object_repr"]
            if row["action"] == ChangeAction.DELETE:
                if held["action"] == ChangeAction.CREATE:
                    del out[key]  # came and went in one run
                else:
                    held["action"] = row["action"]
                continue
            for field, change in (row["changes"] or {}).items():
                first = held["changes"].get(field)
                held["changes"][field] = {
                    "old": first["old"] if first else change.get("old"), "new": change.get("new")}
    return list(out.values())


def lines(heard) -> tuple[list[str], int]:
    """The first :data:`SHOWN` changes in words, and how many there are."""
    said, pks = heard
    out: list[str] = []
    total = 0

    def add(make) -> None:
        nonlocal total
        total += 1
        if len(out) < SHOWN:
            out.append(make())

    for row in _entries(pks):
        name, kind = clean(row["object_repr"]), row["object_type"]
        label = _KINDS.get(kind) or row["object_label"].lower()
        if row["action"] == ChangeAction.CREATE:
            add(lambda n=name, k=label: f"{n}: {k} added")
        elif row["action"] == ChangeAction.DELETE:
            add(lambda n=name, k=label: f"{n}: {k} removed")
        else:
            model = apps.get_model(kind)
            for field, change in row["changes"].items():
                old, new = change["old"], change["new"]
                if old != new:
                    add(lambda n=name, m=model, f=field, o=old, w=new:
                        f"{n}: {_changed(m, f, o, w)}")
    for line in said:
        add(lambda text=line: text)
    return out, total


def tell(heard) -> int | None:
    """Put the changes of a run in its log. How many there were."""
    try:
        told, total = lines(heard)
    except Exception:  # noqa: BLE001 - the sync itself is done and stored
        logger.exception("the changes of this sync could not be listed")
        return None
    for line in told:
        logger.info("%s", line)
    if total > len(told):
        logger.info("and %d more changes", total - len(told))
    if not total:
        logger.info("Nothing changed")
    return total
