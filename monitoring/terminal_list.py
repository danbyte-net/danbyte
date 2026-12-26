"""The open SSH terminals, for administrators: who is where, and ending one.

The sessions live in the memory of the WebSocket process, the page is answered
by another one. Between them stand two short-lived entries in the shared cache:

* the list, which the WebSocket process writes every :data:`EVERY` second while
  there are sessions. It is gone a few seconds after that process is, and back
  within one after the cache was restarted;
* a request to end one, by its ``ref``, which that process looks for as often and
  then ends the session itself. The page waits until it is off the list, so a
  request that got lost is said and never assumed.

No secret is in either: ``ref`` is a name for this list only, and opens nothing.
Of a login that is a person's own there is nothing but that it is one.
"""
from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.cache import cache
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

log = logging.getLogger(__name__)

EVERY = 1
KEY, END = "terminals:open", "terminals:end:"
#: How long an entry outlives the process that wrote it, and a request stands.
KEPT = 8
ASKED = 10
#: How long the page waits for the session to be over.
WAIT = 6
MAX_REASON = 200

#: Logins of the install, which the list names. Any other kind is a person's.
_NAMED = ("device", "shared")

#: And what they are called to who may not view them.
_UNSEEN = {"device": "Login of the machine", "shared": "Shared login"}

_away = False


# ─── the WebSocket process ───────────────────────────────────────────────────

def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


def _row(session) -> dict:
    a = session.about
    source = a["login_source"]
    own = "" if source in _NAMED else "Typed login" if source == "typed" else "Personal login"
    return {
        "ref": session.ref, "user_id": a["user_id"], "user": a["user_name"],
        "tenant_id": str(a["tenant_id"]), "tenant": a["tenant_name"] or "",
        "site": a["site_name"] or "",
        "host": {"kind": a["host_kind"], "id": a["host_id"], "name": a["host_repr"]},
        "login": own or a["login"] or a["username"], "username": "" if own else a["username"],
        # For the page only, which asks whether the reader may view that login.
        "login_of": None if own else [source, a["login_id"]],
        "since": _iso(session.started_at),
        "last_input": _iso(session.input_at) if session.input_at else None,
        "waiting": session.holder is None,
    }


async def round_(sessions) -> None:
    """Write the list, and end what somebody asked to end."""
    global _away
    rows = {s.ref: _row(s) for s in sessions}
    try:
        asked = await sync_to_async(_exchange, thread_sensitive=False)(rows)
        _away = False
    except Exception:  # noqa: BLE001 - a session doesn't depend on being listed
        if not _away:
            log.warning("terminals: the list can't be written now", exc_info=True)
        _away = True
        return
    for session in sessions:
        what = asked.get(session.ref)
        if what is not None and what.get("tenant_id") == str(session.about["tenant_id"]):
            why = what["reason"]
            session.end("An administrator ended this session" + (f": {why}" if why else "."),
                        "admin", by=what["by"])


def _exchange(rows: dict) -> dict:
    cache.set(KEY, rows, KEPT)
    asked = cache.get_many([END + ref for ref in rows]) if rows else {}
    if asked:
        cache.delete_many(list(asked))
    return {key.removeprefix(END): what for key, what in asked.items()}


# ─── the page ────────────────────────────────────────────────────────────────

class _Away(Exception):
    pass


def _listed() -> dict:
    try:
        return cache.get(KEY) or {}
    except Exception as exc:  # noqa: BLE001 - the cache is away
        log.warning("terminals: the list can't be read now", exc_info=True)
        raise _Away from exc


def _visible(request) -> list[dict]:
    """Every one for who runs this Danbyte, else those of the active tenant for
    who manages its people. A machine they may not view has no name here."""
    from api.views import _get_active_tenant
    from auth_api import rbac
    from auth_api.permissions import can_manage_admin, can_manage_deployment

    from .ssh_terminal_consumer import _HOSTS
    from .terminal_login import FORBIDDEN

    if not settings.TERMINAL_ALLOWED:
        raise PermissionDenied(FORBIDDEN)
    user, tenant = request.user, _get_active_tenant(request)
    whole = can_manage_deployment(user) and getattr(request.auth, "tenant_id", None) is None
    if not whole and (tenant is None or not can_manage_admin(user, tenant)):
        raise PermissionDenied("Only an administrator sees the open terminals.")
    rows = [_as_seen(user, r) for r in sorted(_listed().values(), key=lambda r: r["since"])
            if whole or tenant is not None and r["tenant_id"] == str(tenant.pk)]
    if whole:
        return rows
    out = []
    for row in rows:
        kind = row["host"]["kind"]
        host = _HOSTS[kind]["model"]().objects.filter(
            pk=row["host"]["id"], tenant_id=tenant.pk).first()
        if host is None or not rbac.can_act_on(user, tenant, kind, "view", host):
            row = {**row, "host": {"kind": kind, "id": None, "name": ""}, "site": ""}
        out.append(row)
    return out


def _as_seen(user, row: dict) -> dict:
    """``row`` without the login's name and account for who may not view that
    login: Connect and the change log don't tell them either."""
    from auth_api import rbac
    from core.models import Tenant

    from .models import DeviceCredential, SharedCredential

    row = dict(row)
    of = row.pop("login_of", None)
    if of is None or user.is_superuser:
        return row
    source, pk = of
    model, slug = {"device": (DeviceCredential, "devicecredential"),
                   "shared": (SharedCredential, "sharedcredential")}[source]
    login = model.objects.filter(pk=pk, tenant_id=row["tenant_id"]).first()
    tenant = Tenant.objects.filter(pk=row["tenant_id"]).first()
    if login is None or tenant is None or not rbac.can_act_on(user, tenant, slug, "view", login):
        row |= {"login": _UNSEEN[source], "username": ""}
    return row


def _no_answer() -> Response:
    return Response(
        {"detail": "The terminals can't be reached right now. Try again."},
        status=status.HTTP_503_SERVICE_UNAVAILABLE)


class OpenTerminals(APIView):
    """``GET``: the open SSH terminals, oldest first; ``?user=<id>`` for one
    person's."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            rows = _visible(request)
        except _Away:
            return _no_answer()
        if who := request.query_params.get("user"):
            rows = [r for r in rows if str(r["user_id"]) == who]
        return Response({"count": len(rows), "results": rows})


class EndTerminal(APIView):
    """``POST {reason?}``: end one. The person is shown the reason, and it is in
    the machine's change log with who did it."""

    permission_classes = [IsAuthenticated]

    def post(self, request, ref):
        body = request.data if isinstance(request.data, dict) else {}
        # It is drawn in a terminal: no control characters.
        reason = " ".join("".join(
            c if c.isprintable() else " " for c in str(body.get("reason") or "")).split())
        try:
            row = next((r for r in _visible(request) if r["ref"] == ref), None)
            if row is None:
                raise NotFound("This terminal is no longer open.")
            cache.set(END + ref, {"by": request.user.get_username(), "reason": reason[:MAX_REASON],
                                  "tenant_id": row["tenant_id"]}, ASKED)
            until = time.monotonic() + WAIT
            while time.monotonic() < until:
                time.sleep(0.2)
                if ref not in _listed():
                    return Response({"ended": True})
        except (_Away, OSError):
            pass
        return _no_answer()


__all__ = ["EndTerminal", "OpenTerminals", "round_"]
