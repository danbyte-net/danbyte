"""What danbyte-harden did to this server, for Settings → Network.

Read only. The app has no right to change the firewall, and must not get one:
opening it is what somebody who broke into the web part would do next. A root
timer writes the two files (scripts/danbyte-harden), and this reads them as
data: what doesn't have the expected shape is left out, never an error.
"""
from __future__ import annotations

import ipaddress
import json
from datetime import UTC, datetime, timedelta

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

STATE = "/var/lib/danbyte-harden/state.json"
#: The timer looks every hour.
STALE_AFTER = timedelta(hours=2)
MAX_BYTES = 1_000_000
PART_STATES = ("on", "differs", "warning", "skipped")


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.loads(f.read(MAX_BYTES))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _text(value, limit: int = 300) -> str:
    return "".join(c for c in value if c.isprintable())[:limit] if isinstance(value, str) else ""


def _time(value) -> datetime | None:
    if type(value) not in (int, float):
        return None
    try:
        return datetime.fromtimestamp(value, UTC) if value > 0 else None
    except (ValueError, OverflowError, OSError):
        return None


def _rows(value, limit: int) -> list[dict]:
    return [r for r in value if isinstance(r, dict)][:limit] if isinstance(value, list) else []


def _address(value) -> str:
    """An address or a network as written, or "" for anything else."""
    try:
        ipaddress.ip_network(value, strict=False)
    except (ValueError, TypeError):
        return ""
    return value if isinstance(value, str) else ""


def _ports(value) -> list[dict]:
    out = []
    for r in _rows(value, 100):
        port, protocol, who = r.get("port"), r.get("protocol"), r.get("from")
        if type(port) is not int or not 1 <= port <= 65535 or protocol not in ("tcp", "udp") \
                or not isinstance(who, list):
            continue
        out.append({"port": port, "protocol": protocol, "name": _text(r.get("name"), 60),
                    "anyone": who == ["any"], "from": [a for a in map(_address, who[:500]) if a]})
    return out


def _quiet_outposts(since: datetime | None) -> list[dict]:
    """Outposts that connect to Danbyte and went quiet after the hardening:
    most likely their address isn't on the list."""
    from monitoring.models import MonitoringEngine

    if since is None:
        return []
    quiet = MonitoringEngine.objects.filter(
        kind=MonitoringEngine.REMOTE, transport=MonitoringEngine.PULL, enabled=True,
        tenant__is_active=True, stale_since__isnull=False,
        last_seen_at__gte=since - timedelta(minutes=10),
    ).order_by("name")[:20]
    return [{"name": e.name, "last_seen_at": e.last_seen_at} for e in quiet]


def status() -> dict:
    from . import upgrade_notes
    from .version import deployment_method

    if deployment_method() == "docker":
        return {"state": "docker"}
    answers, seen = _read(upgrade_notes.HARDEN_ANSWERS), _read(STATE)
    if not upgrade_notes.harden_answered():
        put_back = _time(seen.get("put_back_at"))
        installed = upgrade_notes._harden_installed()
        return {"state": "off", "put_back_at": put_back,
                "command": "sudo danbyte-harden" if installed else upgrade_notes.host_sync_command(),
                "installed": installed}
    now = timezone.now()
    checked = _time(seen.get("checked_at"))
    keep = _time(seen.get("keep_before"))
    known = seen.get("hardened") is True
    parts = [
        {"title": _text(r.get("title"), 40), "state": r["state"],
         "details": [t for t in map(_text, r["details"][:20]) if t]
         if isinstance(r.get("details"), list) else []}
        for r in _rows(seen.get("parts"), 20)
        if r.get("state") in PART_STATES and _text(r.get("title"))
    ] if known else []
    bans = [
        {"address": _address(r.get("address")), "jail": _text(r.get("jail"), 40),
         "until": _time(r.get("until_at"))}
        for r in _rows(seen.get("bans"), 500) if _address(r.get("address"))
    ] if known else []
    return {
        "state": "not_kept" if keep else "on",
        "keep_before": keep,
        "checked_at": checked,
        "stale": not known or checked is None or now - checked > STALE_AFTER,
        "parts": parts,
        "ports": _ports(seen.get("ports")) if known else [],
        "bans": bans,
        "quiet_outposts": _quiet_outposts(_time(answers.get("at"))),
    }


@extend_schema(
    summary="Is this server hardened: parts, open ports, blocked addresses (superuser only)",
    tags=["services"], request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description="Server protection."),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def server_protection(request):
    if not getattr(request.user, "is_superuser", False):
        return Response({"detail": "Only superusers can do this."}, status=403)
    return Response(status())
