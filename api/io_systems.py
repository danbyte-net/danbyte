"""The rules of I/O systems (#570): PROFINET names, PROFIBUS addresses and
the one site a controller and its I/O devices share."""
from __future__ import annotations

import re
import uuid

from django.db import connection
from rest_framework.exceptions import ValidationError

from .models import Device, IoDevice

PROFIBUS_MAX = 126
NAME_MAX = 240
LABEL_MAX = 63

_LABEL = re.compile(r"[a-z0-9-]+", re.ASCII)
_IP_LIKE = re.compile(r"\d{1,3}(\.\d{1,3}){3}", re.ASCII)
#: ``port-001`` and ``port-001-00000`` name a device's own ports.
_PORT_LIKE = re.compile(r"port-\d{3}(-\d{5})?", re.ASCII)


def profinet_name_error(name: str) -> str | None:
    """Why ``name`` is no PROFINET device name, or None (IEC 61158-6-10)."""
    if len(name) > NAME_MAX:
        return f"A PROFINET name has at most {NAME_MAX} characters."
    labels = name.split(".")
    if any(not label for label in labels):
        return "A PROFINET name has no empty part between dots."
    for label in labels:
        if not _LABEL.fullmatch(label):
            return "A PROFINET name has only lowercase letters, digits, hyphens and dots."
        if label.startswith("-") or label.endswith("-"):
            return "No part of a PROFINET name starts or ends with a hyphen."
        if len(label) > LABEL_MAX:
            return f"Each part of a PROFINET name has at most {LABEL_MAX} characters."
    if _IP_LIKE.fullmatch(name):
        return "A PROFINET name can't look like an IP address."
    if _PORT_LIKE.fullmatch(labels[0]):
        return "A PROFINET name can't start like a port, such as port-001."
    return None


def address_errors(protocol: str, number, name: str) -> dict[str, str]:
    """What ``protocol`` refuses of an I/O device's number and name."""
    out = {}
    if protocol == "profibus" and number is not None and not 0 <= number <= PROFIBUS_MAX:
        out["device_number"] = f"PROFIBUS addresses are 0 to {PROFIBUS_MAX}."
    if protocol == "profinet" and name:
        why = profinet_name_error(name)
        if why:
            out["device_name"] = why
    return out


def next_number(io_system, *, exclude=None) -> int | None:
    """The lowest free number from 1, None when a PROFIBUS system is full."""
    taken = set(io_system.devices.exclude(pk=exclude).values_list("device_number", flat=True))
    n = 1
    while n in taken:
        n += 1
    return None if io_system.protocol == "profibus" and n > PROFIBUS_MAX else n


#: What a reader sees for a device they may not view.
HIDDEN = "Hidden"


def summary(io_device) -> dict:
    """An I/O device in one line for the I/O system's change log: as it
    reads, as it reads without the device's name, and the device it names."""
    n = io_device.device_number

    def line(name):
        parts = ["" if n is None else str(n), name, io_device.device_name,
                 io_device.description]
        return " · ".join(p for p in parts if p)

    return {"text": line(io_device.device.name), "masked": line(HIDDEN),
            "device": str(io_device.device_id)}


def history_diff(old, new) -> dict:
    """The change log's diff of two summaries. ``masks`` holds what a reader
    without the device reads (:class:`IoDeviceNames`)."""
    return {
        "old": old and old["text"], "new": new and new["text"],
        "masks": {side: {"text": v["masked"], "device": v["device"]}
                  for side, v in (("old", old), ("new", new)) if v},
    }


class IoDeviceNames:
    """The I/O devices an I/O system's history names, as ``user`` may read
    them: one they may not view reads *Hidden*, as does one that is gone.
    The masker interface of ``core.hidden_fields.MASKED_NAMES``; the
    system's own name is never masked."""

    def __init__(self, user, tenant, viewable=None):
        from auth_api.rbac import ViewableRows

        self.viewable = viewable or ViewableRows(user, tenant)
        self.active = not self.viewable.sees_every("device")

    def masks(self, obj) -> bool:
        return False

    def name(self, obj) -> str:
        return str(obj)

    def prime(self, rows) -> None:
        pass

    def hidden_attrs(self, obj) -> set[str]:
        return set()

    def narrow(self, qs):
        return qs

    @staticmethod
    def _masks(changes) -> dict:
        diff = (changes or {}).get("devices")
        return (diff.get("masks") or {}) if isinstance(diff, dict) else {}

    def prime_history(self, entries) -> None:
        self.viewable.prime("device", {
            uuid.UUID(m["device"]) for e in entries if e.object_type == "api.iosystem"
            for m in self._masks(e.changes).values()})

    def history_repr(self, entry) -> None:
        return None

    def mask_history(self, entry, data: dict) -> dict:
        changes = data.get("changes")
        masks = self._masks(changes)
        if entry.object_type != "api.iosystem" or not masks:
            return data
        diff = {k: v for k, v in changes["devices"].items() if k != "masks"}
        for side, m in masks.items():
            if not self.viewable.may_view("device", uuid.UUID(m["device"])):
                diff[side] = m["text"]
        data["changes"] = {**changes, "devices": diff}
        return data

    def narrow_history_search(self, qs, term: str):
        return qs


def lock_devices(pks) -> dict:
    """``{pk: device}`` as they are now, their rows held in id order. Every
    write that ties a device's site to an I/O system takes the devices
    first, then the system."""
    qs = Device.objects.filter(pk__in={pk for pk in pks if pk}).select_related(
        "site").order_by("pk")
    if connection.in_atomic_block:
        qs = qs.select_for_update(of=("self",))
    return {d.pk: d for d in qs}


def check_device_site(device, site, named) -> None:
    """Refuse a device's move to ``site`` while it shares an I/O system with
    devices at another. ``named(row, slug, fallback)`` is the name the
    caller may read."""
    lock_devices([device.pk])
    site_id = site.pk if site is not None else None
    out = (
        IoDevice.objects.filter(io_system__controller=device)
        .exclude(device=device).exclude(device__site_id=site_id)
        .select_related("io_system").first()
    )
    if out is not None:
        system = named(out.io_system, "iosystem", "an I/O system")
        raise ValidationError({"site_id": (
            f"{device.name} controls {system}, and its I/O devices stay at "
            "their site: remove them there first.")})
    held = (
        IoDevice.objects.filter(device=device).exclude(io_system__site_id=site_id)
        .select_related("io_system").first()
    )
    if held is not None:
        system = named(held.io_system, "iosystem", "an I/O system")
        raise ValidationError({"site_id": (
            f"{device.name} is an I/O device on {system}: remove it there first.")})
