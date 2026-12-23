"""The in-browser SSH terminal - a Channels consumer bridging a browser to a
device or virtual machine shell over asyncssh.

The host is a device (``/ws/ssh/<device_id>/``) or a VM
(``/ws/ssh/vm/<vm_id>/``). Both take the same path below; only the model, the
RBAC slug (``device`` / ``virtualmachine``) and the address fields differ.

Security model (every point re-checked here, never trusted from the URL):

* **Opt-in, fail-closed.** Disabled unless a deployment admin turns on
  ``DeploymentSettings.ssh_terminal_enabled``.
* **Authz at connect time.** The session user must be authenticated, have an
  active tenant, and hold the host type's ``connect`` verb *and* ``view`` on
  the target device or VM in that tenant - checked now, not at enqueue.
* **Credential stays server-side.** The secret is fetched through the
  tenant-scoped, audited :meth:`DeviceCredential.resolve_secret` and used only to
  authenticate the outbound SSH; it is never sent to the browser.
* **No SSRF pivot.** The host is the device's *own* recorded management IP (a
  VM's primary IP), never a client-supplied host.
* **Host identity verified.** The host's recorded :class:`SSHHostKey` rows are
  handed to asyncssh as known-hosts, so a mismatched key aborts **before**
  authentication (no password reaches a spoofed host). A device with no recorded
  key requires an explicit ``accept_new=1`` (the UI's "accept new host" - TOFU
  with human confirmation), mirroring a normal SSH client.
* **Audited.** Opening and ending a session each write an audit entry.

This module picks the login and opens the SSH connection. From there the session
is :mod:`monitoring.ssh_sessions`': its limits, its rights while it lives, its end.

The socket protocol is small JSON frames both ways:
  client→server: ``{"t":"i","d":"keystrokes"}`` · ``{"t":"r","cols":C,"rows":R}`` ·
                 ``{"t":"k","k":stamp}`` · ``{"t":"keep"}`` · ``{"t":"end"}`` · ``{"t":"p"}``
  server→client: ``{"t":"o","d":"output","k":stamp?}`` · ``{"t":"ready",…}`` ·
                 ``{"t":"warn","why":"idle","left":s}`` · ``{"t":"error","m":msg}`` ·
                 ``{"t":"end","m":reason,"code":…}`` · ``{"t":"p"}``
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from urllib.parse import parse_qs

import asyncssh
from channels.db import database_sync_to_async

from .ssh_sessions import (
    WINDOW,
    Limits,
    SshSession,
    TerminalSocket,
    _int,
    key_of,
    login_facts,
    registry,
    write_log,
)

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 12  # seconds to establish the SSH connection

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
        credential_id = (qs.get("credential", [""])[0]).strip()
        self._accept_new = qs.get("accept_new", ["0"])[0] in ("1", "true")
        self._cols = _int(qs.get("cols", ["80"])[0], 80)
        self._rows = _int(qs.get("rows", ["24"])[0], 24)
        interactive = qs.get("mode", [""])[0] == "interactive"

        ctx = await self._load_context(
            user.id, session, self.host_id, credential_id,
            interactive=interactive, kind=self.host_kind,
        )
        # Accept the socket so we can deliver a readable error before closing.
        await self.accept()
        if ctx.get("error"):
            await self._fail(ctx["error"])
            return

        self._place, why = registry.take(user.id, ctx["limits"])
        if why:
            await self._fail(why, code="limit")
            return
        self._ctx = ctx
        if ctx.get("interactive"):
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
            await self._open_ssh(ctx, self._cols, self._rows, self._accept_new)
        except _HostKeyUnknown:
            await self._fail(
                f"First connection to this {ctx['host_noun']} - its SSH host "
                "key isn't on "
                "record yet. Click “Accept new host & retry” to trust the "
                "key it presents; it's recorded so future connections are "
                "verified automatically.",
                code="hostkey_unknown",
            )
            return
        except (asyncssh.HostKeyNotVerifiable, asyncssh.PermissionDenied) as exc:
            # PermissionDenied here is host-key verification failing before auth,
            # or auth itself; either way, do not leak which.
            await self._fail(
                f"Host key verification failed - the key the {ctx['host_noun']} "
                "presented does "
                f"not match the recorded key. Possible interception. ({exc})",
                code="hostkey_mismatch",
            )
            return
        except (asyncssh.Error, OSError, TimeoutError) as exc:
            await self._fail(f"Could not connect: {exc}")
            return

        session = SshSession(
            conn=self._conn, proc=self._proc, ctx=ctx, session_key=key_of(self.scope),
            limits=ctx["limits"], place=self._place)
        # The session has them from here, and the secret is done with.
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

    async def _open_ssh(self, ctx, cols, rows, accept_new):
        """Establish the SSH connection with host-key verification, then start an
        interactive shell with a PTY. Raises on any failure (handled by caller)."""
        known_hosts = ctx["known_hosts_bytes"]  # bytes, or None when no keys on file
        if known_hosts is None and not accept_new:
            raise _HostKeyUnknown()

        connect_kwargs = dict(
            host=ctx["host"],
            port=ctx["port"],
            username=ctx["username"],
            known_hosts=known_hosts,  # bytes → verify+abort before auth; None → TOFU
            connect_timeout=CONNECT_TIMEOUT,
        )
        if ctx["auth_kind"] == "password":
            connect_kwargs["password"] = ctx["password"]
            # Don't fall through to agent/key probing when a password is intended.
            connect_kwargs["client_keys"] = None
        else:
            connect_kwargs["client_keys"] = [ctx["client_key"]]

        self._conn = await asyncio.wait_for(
            asyncssh.connect(**connect_kwargs), timeout=CONNECT_TIMEOUT
        )
        # Record the host key the device presented, so the next connect is
        # verified against it (TOFU on first accept) and it appears in the SSH
        # host-key inventory. Best-effort - never break the session over it.
        try:
            key = self._conn.get_server_host_key()
            if key is not None:
                line = key.export_public_key()
                if isinstance(line, (bytes, bytearray)):
                    line = line.decode()
                await self._record_host_key(ctx, line)
        except Exception:  # noqa: BLE001
            pass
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
        self._ctx["username"] = username
        self._ctx["auth_kind"] = "password"
        self._ctx["password"] = str(msg.get("password") or "")
        await self._start_session()

    async def _fail(self, message, code=None):
        self._let_go()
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
    def _load_context(self, user_id, session, host_id, credential_id,
                      *, interactive=False, kind="device"):
        """Resolve + authorize everything the SSH connection needs, or return
        ``{"error": msg}``. Runs in a DB thread (no async ORM here)."""
        from django.contrib.auth.models import User

        from api.views import _get_active_tenant
        from core.models import DeploymentSettings

        from .models import DeviceCredential, SSHHostKey
        from .secret_store import SecretStoreDisabled, SecretStoreError

        settings = DeploymentSettings.load()
        if not settings.ssh_terminal_enabled:
            return {"error": "The in-browser SSH terminal is disabled."}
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

        host = spec["address"](obj)
        if not host:
            return {"error": spec["no_address"]}
        host_filter = {spec["fk"]: obj.id}

        # Everything except the auth material - shared by both modes.
        ctx = {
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
            "known_hosts_bytes": _known_hosts_bytes(
                host, SSHHostKey.objects.filter(tenant_id=tenant.id, **host_filter)
            ),
        }

        if interactive:
            # No stored credential: the operator authenticates with their own
            # login, supplied over the socket after connect. Default the username
            # to their Danbyte account, but let them override it.
            ctx["interactive"] = True
            ctx["login"] = "Typed login"
            ctx["port"] = 22
            ctx["username"] = user.get_username()
            return ctx

        if not _is_uuid(credential_id):
            return {"error": f"Pick an SSH credential for this {noun}."}
        cred = DeviceCredential.objects.filter(
            pk=credential_id, tenant_id=tenant.id, **host_filter
        ).first()
        if cred is None:
            return {"error": f"Pick an SSH credential for this {noun}."}
        if cred.kind not in (
            DeviceCredential.Kind.SSH_PASSWORD,
            DeviceCredential.Kind.SSH_KEY,
        ):
            return {"error": "That credential is not an SSH credential."}

        try:
            secret = cred.resolve_secret()  # tenant-scoped + audited (reveal)
        except SecretStoreDisabled as exc:
            return {"error": str(exc)}
        except SecretStoreError as exc:
            return {"error": str(exc)}

        ctx["login"] = cred.name
        ctx["login_ok"] = lambda: "" if DeviceCredential.objects.filter(
            pk=cred.pk, tenant_id=tenant.id, **host_filter).exists() else "The login was removed."
        ctx["port"] = cred.port or 22
        ctx["username"] = cred.username or "root"
        if cred.kind == DeviceCredential.Kind.SSH_PASSWORD:
            ctx["auth_kind"] = "password"
            ctx["password"] = (secret or {}).get("password", "")
        else:
            ctx["auth_kind"] = "key"
            try:
                ctx["client_key"] = asyncssh.import_private_key(
                    (secret or {}).get("private_key", ""),
                    passphrase=(secret or {}).get("passphrase") or None,
                )
            except (asyncssh.KeyImportError, ValueError):
                return {"error": "The stored SSH key could not be loaded."}
        return ctx

    @database_sync_to_async
    def _record_host_key(self, ctx, line):
        """Fold the presented host key into the SSH host-key inventory (observed).
        Idempotent per (host, fingerprint); refreshes last_seen otherwise."""
        from core.models import Tenant
        from danbyte_checks.ssh_hostkey import SSHKeyParseError, parse_public_key_line

        from .ssh_host_keys import record_host_key

        try:
            parsed = parse_public_key_line(line)
        except SSHKeyParseError:
            return
        model = _HOSTS[ctx["host_kind"]]["model"]()
        host = model.objects.filter(
            pk=ctx["host_id"], tenant_id=ctx["tenant_id"]
        ).first()
        tenant = Tenant.objects.filter(pk=ctx["tenant_id"]).first()
        if host is not None and tenant is not None:
            record_host_key(
                tenant, host,
                {
                    "fingerprint": parsed["fingerprint"],
                    "key_type": parsed["key_type"],
                    "public_key": parsed["public_key"],
                },
            )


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


class _HostKeyUnknown(Exception):
    """No recorded host key and the client did not opt into trust-on-first-use."""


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


def _known_hosts_bytes(host, keys) -> bytes | None:
    """An OpenSSH known_hosts blob pinning ``host`` to the device's recorded keys,
    or ``None`` when none are on file (caller then requires explicit TOFU).

    asyncssh verifies the server key against this **before** authenticating, so a
    mismatch aborts before the credential is ever sent."""
    lines = [
        f"{host} {k.key_type} {k.public_key}"
        for k in keys
        if k.key_type and k.public_key
    ]
    return ("\n".join(lines) + "\n").encode() if lines else None
