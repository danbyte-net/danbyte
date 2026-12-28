"""The in-browser SSH terminal - a Channels consumer bridging a browser to a
device or virtual machine shell over asyncssh.

The host is a device (``/ws/ssh/<device_id>/``) or a VM
(``/ws/ssh/vm/<vm_id>/``). Both take the same path below; only the model, the
RBAC slug (``device`` / ``virtualmachine``) and the address fields differ.

Security model (every point re-checked here, never trusted from the URL):

* **Opt-in, fail-closed.** Disabled unless a deployment admin turns on
  ``DeploymentSettings.ssh_terminal_enabled``. ``DANBYTE_TERMINAL_ALLOWED=False``
  on the server forbids it whatever that says (``DeploymentSettings.terminal_on``).
* **Authz at connect time.** The session user must be authenticated, have an
  active tenant, and hold the host type's ``connect`` verb *and* ``view`` on
  the target device or VM in that tenant - checked now, not at enqueue.
* **Which login, and to which machine** is :mod:`monitoring.terminal_login`'s:
  whether this person may use it here, that the machine shows a host key trusted
  for it, and that no secret is read before that. It never reaches the browser.
* **No SSRF pivot.** The host is the device's *own* recorded management IP (a
  VM's primary IP), never a client-supplied host. ``?address=<id>`` picks another
  one out of those :mod:`monitoring.connect_addresses` finds for this person on
  this machine; an id that is none of them connects to nothing.
* **Audited.** Opening and ending a session each write an audit entry.

This module holds the socket until the SSH connection is there. From there the
session is :mod:`monitoring.ssh_sessions`': its limits, its rights while it lives, its end.

The socket protocol is small JSON frames both ways:
  client→server: ``{"t":"i","d":"keystrokes"}`` · ``{"t":"r","cols":C,"rows":R}`` ·
                 ``{"t":"k","k":stamp}`` · ``{"t":"keep"}`` · ``{"t":"end"}`` · ``{"t":"p"}``
  server→client: ``{"t":"o","d":"output","k":stamp?}`` · ``{"t":"ready",…}`` ·
                 ``{"t":"warn","why":"idle","left":s}`` · ``{"t":"error","m":msg}`` ·
                 ``{"t":"end","m":reason,"code":…}`` · ``{"t":"p"}``
"""
from __future__ import annotations

import contextlib
import logging
from urllib.parse import parse_qs

import asyncssh
from channels.db import database_sync_to_async

from auth_api.socket_auth import key_of

from . import terminal_login
from .ssh_sessions import (
    WINDOW,
    Limits,
    SshSession,
    TerminalSocket,
    _int,
    login_facts,
    registry,
    write_log,
)

log = logging.getLogger(__name__)

# WebSocket close codes (4000-4999 = application-defined).
CLOSE_UNAUTH = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_BADREQ = 4400


class SshTerminalConsumer(TerminalSocket):
    _conn = None
    _proc = None
    _awaiting_auth = False
    _ctx = None
    _place = None
    _typed = None
    _accept = ""

    async def connect(self):
        kwargs = self.scope["url_route"]["kwargs"]
        if "vm_id" in kwargs:
            self.host_kind, self.host_id = "virtualmachine", kwargs["vm_id"]
        else:
            self.host_kind, self.host_id = "device", kwargs["device_id"]
        user = self.scope.get("user")
        if user is None or not getattr(user, "is_authenticated", False):
            await self.close(code=CLOSE_UNAUTH)
            return
        session = self.scope.get("session")
        qs = parse_qs(self.scope.get("query_string", b"").decode())
        choice = qs.get("login", [""])[0]
        if not choice:  # before 0.22: one of the host's own, or typed
            choice = "typed" if qs.get("mode", [""])[0] == "interactive" else (
                f"device:{qs.get('credential', [''])[0].strip()}")
        # Which of the machine's addresses, by its id; none is the usual one.
        self._at = qs.get("address", [""])[0]
        # The fingerprint the person agreed to, for this one connection.
        self._accept = qs.get("accept", [""])[0]
        self._cols = _int(qs.get("cols", ["80"])[0], 80)
        self._rows = _int(qs.get("rows", ["24"])[0], 24)

        ctx = await self._load_context(
            user.id, session, self.host_id, choice, kind=self.host_kind, address=self._at)
        # Accept the socket so we can deliver a readable error before closing.
        await self.accept()
        if ctx.get("error"):
            await self._fail(ctx["error"], ctx.get("code"))
            return

        self._place, why = registry.take(user.id, ctx["limits"])
        if why:
            await self._fail(why, code="limit")
            return
        self._ctx = ctx
        if ctx["pick"].source == "typed":
            # The operator supplies their own login; wait for it before touching
            # the device, so no shared credential is involved.
            self._awaiting_auth = True
            self.wait_for_hello()
            await self.say({"t": "need_auth", "username": ctx.get("username", "")})
            return
        await self._start_session()

    async def _start_session(self):
        """Open SSH with the resolved context and start the PTY pumps."""
        ctx = self._ctx
        try:
            await self._open_ssh(ctx, self._cols, self._rows)
        except terminal_login.Refused as exc:
            message = exc.message
            if exc.code == terminal_login.NO_ANSWER and ctx["more_addresses"]:
                message = f"{message} {terminal_login.OTHER_ADDRESS}"
            await self._fail(message, exc.code, **exc.data)
            return
        except (asyncssh.Error, OSError, TimeoutError):
            await self._fail(f"The {ctx['host_noun']} opened no shell.", "unreachable")
            return

        session = SshSession(
            conn=self._conn, proc=self._proc, ctx=ctx, session_key=key_of(self.scope),
            limits=ctx["limits"], place=self._place)
        # The session has them from here.
        self._conn = self._proc = self._place = self._ctx = None
        try:
            await write_log(session.about, "connect", login_facts(session.about))
        except Exception:  # noqa: BLE001 - no shell that nobody can see was opened
            log.exception("ssh terminal: the start could not be logged")
            session.abandon()
            await self._fail("The session could not be written to the change log.")
            return
        # Rights may have gone while the host was answering.
        if not await session.ask_rights():
            await self._fail(session.reason)
            return
        self.ssh = session
        await session.attach(self)
        session.begin()

    async def _open_ssh(self, ctx, cols, rows):
        """Sign in (``monitoring.terminal_login``: the host key first, then the
        secret), then start a shell. Raises on any failure."""
        typed, self._typed = self._typed, None
        self._conn = await terminal_login.open_ssh(
            ctx["pick"], ctx["host"], accept=self._accept, typed=typed, proof=ctx["proof"])
        self._proc = await self._conn.create_process(
            term_type="xterm-256color", term_size=(cols, rows), encoding=None,
            window=WINDOW,
        )

    async def first(self, msg):
        # Interactive login: the operator's own username/password arrive once,
        # here, and are used only for this session - never stored or audited.
        if not self._awaiting_auth or msg.get("t") != "auth":
            return
        self._awaiting_auth = False
        self.heard()
        username = str(msg.get("username") or self._ctx.get("username") or "").strip()
        if not username:
            await self._fail("A username is required.")
            return
        self._ctx["username"] = self._ctx["pick"].username = username
        self._typed = str(msg.get("password") or "")
        await self._start_session()

    async def _fail(self, message, code=None, **data):
        self._let_go()
        if data:
            await self.say({"t": "error", "m": message, "code": code, **data})
            await self.shut()
            return
        await super()._fail(message, code)

    async def disconnect(self, code):
        self._let_go()
        await super().disconnect(code)

    def _let_go(self):
        """What was opened and no session has taken over."""
        registry.give_back(self._place)
        self._place = None
        for thing in (self._proc, self._conn):
            if thing is not None:
                with contextlib.suppress(Exception):
                    thing.close()
        self._proc = self._conn = None

    # ── DB / authz (all sync work runs in the DB thread) ─────────────────────

    @database_sync_to_async
    def _load_context(self, user_id, session, host_id, choice, *, kind="device", address=""):
        """Resolve + authorize everything the SSH connection needs, or return
        ``{"error": msg}``. Runs in a DB thread (no async ORM here). No secret
        is read here, and none is ever in the context."""
        from django.contrib.auth.models import User

        from api.views import _get_active_tenant
        from core.models import DeploymentSettings

        settings = DeploymentSettings.load()
        if not settings.terminal_on:
            return {"error": "The SSH terminal is turned off."}
        try:
            user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return {"error": "Not authorized."}
        # Resolve the active tenant the same way the HTTP layer does - session
        # choice, else the profile's home tenant, else the first allowed - so a
        # fresh login with no explicit tenant switch still resolves one.
        tenant = _get_active_tenant(_ShimRequest(user, session))
        if tenant is None:
            return {"error": "No active tenant."}

        spec = _HOSTS[kind]
        noun = spec["noun"]
        obj, why = may_connect(user, tenant.id, kind, host_id)
        if why:
            return {"error": why}

        from audit.site_capture import entry_site_id

        from . import connect_addresses

        host = spec["address"](obj)
        known = connect_addresses.addresses(user, tenant, kind, obj)
        if address:
            chosen = next((a for a in known if a.id == address.lower()), None)
            if chosen is None:
                return {"error": terminal_login.NO_ADDRESS.format(noun=noun), "code": "address"}
            host = chosen.address
        if not host:
            return {"error": spec["no_address"]}
        try:
            pick = terminal_login.resolve(user, tenant, kind, obj, choice)
        except terminal_login.Refused as exc:
            return {"error": exc.message, "code": exc.code}
        pick.address_id = address

        return {
            "pick": pick,
            "more_addresses": len(known) > 1,
            # Read when the page connects, which it does again after proving it.
            "proof": terminal_login.proof_of(session, user.pk),
            "username": pick.username,
            "login": pick.label,
            "login_logged": pick.logged,
            "login_source": pick.source,
            "login_id": pick.row_id,
            "login_ok": pick.why_not,
            "user_id": user.id,
            "user_name": user.get_username(),
            "tenant_id": tenant.id,
            "tenant_name": tenant.name,
            "site_name": getattr(getattr(obj, "site", None), "name", ""),
            "limits": Limits.of(settings),
            "host_kind": kind,
            "host_noun": noun,
            "host_id": str(obj.id),
            "host_repr": str(obj),
            "site_id": entry_site_id(obj),
            "host": host,
        }


def may_connect(user, tenant_id, kind, host_id):
    """``(host, why not)``. Asked when a session opens and for as long as it
    lives (:func:`monitoring.ssh_sessions.why_not`)."""
    from auth_api import rbac
    from auth_api.permissions import user_tenants

    spec = _HOSTS[kind]
    noun = spec["noun"]
    tenant = user_tenants(user).filter(pk=tenant_id).first()
    if tenant is None:
        return None, "You do not have access to this tenant."
    host = (
        spec["model"]().objects.filter(pk=host_id, tenant_id=tenant.id).first()
        if _is_uuid(host_id) else None
    )
    if host is None:
        return None, f"{noun.capitalize()} not found."
    # The capability verb AND plain view, both re-checked on this row (the
    # row check is also where a site-scoped grant is enforced).
    if not rbac.can_act_on(user, tenant, kind, "connect", host):
        return None, f"You do not have the connect permission for this {noun}."
    if not rbac.can_act_on(user, tenant, kind, "view", host):
        return None, f"You do not have access to this {noun}."
    return host, ""


class _ShimRequest:
    """A minimal request-like object so the WS consumer can reuse the HTTP
    layer's ``_get_active_tenant`` (which reads ``.user``, ``.session``,
    ``.auth``). WS sessions have no DRF token, so ``auth`` is always None."""

    auth = None

    def __init__(self, user, session):
        self.user = user
        self.session = session or {}


def _is_uuid(value) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _device_host(device) -> str:
    """The device's own recorded management IP - never client-supplied. Primary,
    then OOB. Returns the bare address (GenericIPAddressField has no mask)."""
    for ip in (device.primary_ip, device.oob_ip):
        if ip is not None and ip.ip_address:
            return ip.ip_address
    return ""


def _vm_host(vm) -> str:
    """The VM's own recorded primary IP - never client-supplied. A VM has no
    OOB address, so the primary IP is the only candidate."""
    ip = vm.primary_ip
    return ip.ip_address if ip is not None and ip.ip_address else ""


def _device_model():
    from api.models import Device

    return Device


def _vm_model():
    from api.models import VirtualMachine

    return VirtualMachine


# The two host kinds the terminal reaches, keyed on the RBAC slug.
_HOSTS = {
    "device": {
        "model": _device_model,
        "noun": "device",
        "fk": "device_id",
        "address": _device_host,
        "no_address": "This device has no management IP to connect to.",
        "object_type": "api.device",
        "label": "Device",
    },
    "virtualmachine": {
        "model": _vm_model,
        "noun": "virtual machine",
        "fk": "virtual_machine_id",
        "address": _vm_host,
        "no_address": "This virtual machine has no primary IP to connect to.",
        "object_type": "api.virtualmachine",
        "label": "Virtual machine",
    },
}
