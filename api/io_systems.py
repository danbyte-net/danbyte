"""The rules of I/O systems (#570): PROFINET names, PROFIBUS addresses and
the one site a controller and its I/O devices share."""
from __future__ import annotations

import re

from rest_framework.exceptions import ValidationError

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


def summary(io_device) -> str:
    """An I/O device in one line, for the I/O system's change log."""
    n = io_device.device_number
    parts = ["" if n is None else str(n), io_device.device.name, io_device.device_name,
             io_device.description]
    return " · ".join(p for p in parts if p)


def check_device_site(device, site) -> None:
    """Refuse a device's move to ``site`` while it shares an I/O system with
    devices at another."""
    from .models import IoDevice

    site_id = site.pk if site is not None else None
    out = (
        IoDevice.objects.filter(io_system__controller=device)
        .exclude(device=device).exclude(device__site_id=site_id)
        .select_related("io_system").first()
    )
    if out is not None:
        raise ValidationError({"site_id": (
            f"{device.name} controls {out.io_system.name}, and its I/O devices stay at "
            "their site: remove them there first.")})
    held = (
        IoDevice.objects.filter(device=device, io_system__controller__isnull=False)
        .exclude(io_system__controller__site_id=site_id)
        .select_related("io_system").first()
    )
    if held is not None:
        raise ValidationError({"site_id": (
            f"{device.name} is an I/O device on {held.io_system.name}: remove it "
            "there first.")})
