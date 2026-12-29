"""Which login a browser SSH session signs in with, whether it may be used, and
what has to be true before its password leaves this server.

``ssh_terminal_consumer`` asks :func:`resolve` when the socket opens and
:func:`open_ssh` to connect; ``ssh_sessions`` then has the session and asks
``Pick.why_not`` for as long as it lives. In that order:

1. :func:`resolve` finds the login among those the person may use on this very
   machine: their own (:mod:`monitoring.personal_logins`), one kept on the
   machine, a shared one whose scope covers it, or one they type. An id that is
   none of them reads the same whatever it belongs to.
2. The connection is opened to an address on record - the primary one, or another
   that :mod:`monitoring.connect_addresses` finds for this person on this machine -
   and the machine shows its host key. Who has no key that is trusted for this login gets no further
   (:func:`_verdict`): **no password has been read yet**.
3. Only when the machine asks for it is the login looked up once more, its
   secret read, used, and forgotten.

Which keys are trusted:

* a key **accepted** for the machine at the address and port about to be dialled
  (:mod:`monitoring.host_key_trust`) is trusted for every login. A machine with
  one that shows another is refused for everybody. Accepted for another address
  is not accepted;
* a login **kept here for more than one person** (on the machine, or shared)
  goes nowhere else. Accepting a new key for it accepts it for the machine, so it
  takes the right to change SSH host keys;
* a login **of one's own** asks its owner once per machine, address and key,
  also when the key is accepted: whoever edits the machine's address, writes a
  NAT rule or accepts its keys decides nothing about somebody else's password;
* a **typed** login asks when the key isn't accepted, or when this person last
  typed one for the machine at another address or to another key.

Agreeing sends a kept login somewhere new, so it takes a fresh proof that it's
them (:mod:`auth_api.prove`), for a login of one's own as well. Using one's own
takes a proof too, once in a while (:mod:`auth_api.prove` decides whether).
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import uuid
from dataclasses import dataclass, field

import asyncssh
from channels.db import database_sync_to_async
from django.db import close_old_connections, connections, transaction
from django.utils import timezone

from . import host_key_trust
from .ssh_line import TOO_MUCH, Line

log = logging.getLogger(__name__)

CONNECT_TIMEOUT = 12  # seconds for the connection and the host key
SIGN_IN_TIMEOUT = 40  # and for signing in, a slow secret store included
TYPED_PORT = 22  # a typed login never brings a port of its own
SSH_KINDS = ("ssh_key", "ssh_password")

PICK_ONE = "Pick a login for this {noun}."
NO_KEY = ("The SSH host key of this {noun} is not accepted yet, so Danbyte does not use a saved "
          "login here. {who} can accept the key. You can use a personal login.")
CHANGED = ("The SSH host key of this {noun} has changed. The {noun} may be reinstalled, or another "
           "host answers at this address. No password or key was sent.")
MOVED = ("The SSH host key of this {noun} was accepted for another address or port, so Danbyte does "
         "not use a saved login here. {who} can accept the key. You can use a personal login.")
PROVE = "Confirm it's you to use this login."
REFUSED = "The {noun} refused this login."
NO_ADDRESS = "This {noun} can't be reached at that address any more. Choose another address."
#: The code for an address where nothing answered.
NO_ANSWER = "no_answer"
OTHER_ADDRESS = "You can choose another address."
#: DANBYTE_TERMINAL_ALLOWED
FORBIDDEN = "The SSH terminal is turned off on the server (.env)."


class Refused(Exception):
    """No session, and why, in words; ``code`` and ``data`` are for the page."""

    def __init__(self, message: str, code: str = "", **data):
        super().__init__(message)
        self.message, self.code, self.data = message, code, data


# ─── which logins ────────────────────────────────────────────────────────────


@dataclass
class Pick:
    """One login somebody may use on one machine. Never holds a secret."""

    source: str  # personal, device, shared or typed
    row_id: str
    user_id: int
    tenant_id: object
    host_kind: str
    host_id: str
    name: str = ""
    kind: str = "typed"
    username: str = ""
    port: int = 22
    #: The IPAddress somebody chose instead of the usual one, or "".
    address_id: str = ""

    @property
    def choice(self) -> str:
        return self.source if self.source == "typed" else f"{self.source}:{self.row_id}"

    @property
    def label(self) -> str:
        """For the person who uses it."""
        return {"personal": f"{self.name}, yours", "device": f"{self.name}, this {self.noun}",
                "shared": f"{self.name}, shared"}.get(self.source, "Typed login")

    @property
    def logged(self) -> str:
        """For whoever reads the change log later."""
        return {"personal": f"Personal login {self.name}", "device": self.name,
                "shared": f"Shared login {self.name}"}.get(self.source, "Typed login")

    @property
    def noun(self) -> str:
        return "device" if self.host_kind == "device" else "virtual machine"

    def why_not(self) -> str:
        """"" while this login may go on being used, else why not. Asked in the
        database thread for as long as a session lives; whether the person may
        connect to the machine at all is asked beside it."""
        if self.source == "typed":
            return ""
        now = _find(self)
        if now is None:
            return "The login was removed, or may not be used here any more."
        if (now.kind, now.username, now.port) != (self.kind, self.username, self.port):
            return "The login was changed."
        return ""


def _is_id(value) -> bool:
    try:
        uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return False
    return True


def _host_filter(kind: str, host_id) -> dict:
    return {"device_id" if kind == "device" else "virtual_machine_id": host_id}


def _host_q(kind: str, host_id) -> dict:
    """Both columns, for a row that names one of the two."""
    return {"device_id": host_id if kind == "device" else None,
            "virtual_machine_id": None if kind == "device" else host_id}


def shared_for(user, tenant, host) -> list:
    """The shared logins ``user`` may use on ``host``: the scope covers the
    machine, and a grant with ``use`` covers its site."""
    from auth_api import rbac

    from .credentials import CredentialResolver

    if not user.is_superuser and not rbac.has_action(user, tenant, "sharedcredential", "use"):
        return []
    # Asked per login, at this machine's site: a grant for one login everywhere
    # and one for every login here make no grant for every login everywhere.
    return [row for row in CredentialResolver(tenant, kinds=SSH_KINDS).shared_for(host)
            if rbac.can_act_at_site(user, tenant, "sharedcredential", "use", row,
                                    getattr(host, "site_id", None))]


def _pick(source, row, user, tenant, host_kind, host) -> Pick:
    return Pick(
        source=source, row_id=str(row.pk), user_id=user.pk, tenant_id=tenant.pk,
        host_kind=host_kind, host_id=str(host.pk), name=row.name, kind=row.kind,
        username=row.username or "root", port=row.port or 22)


def available(user, tenant, host_kind: str, host) -> list[tuple[Pick, object]]:
    """Every kept login ``user`` could pick for ``host``: theirs, the
    machine's own, the shared ones. ``[(pick, row)]``."""
    from . import personal_logins
    from .models import DeviceCredential

    rows = [("personal", r) for r in personal_logins.mine(user, tenant)]
    rows += [("device", r) for r in DeviceCredential.objects.filter(
        tenant=tenant, kind__in=SSH_KINDS, **_host_filter(host_kind, host.pk)).order_by("name")]
    rows += [("shared", r) for r in shared_for(user, tenant, host)]
    return [(_pick(source, r, user, tenant, host_kind, host), r) for source, r in rows]


def problem_with(source, row) -> str:
    """Why a login that is there can't be used now, or ""."""
    from . import personal_logins

    if source == "personal":
        return personal_logins.problem(row)
    return "" if row.secret_path else "No password or key is saved for it."


def resolve(user, tenant, host_kind: str, host, choice: str) -> Pick:
    """The login ``choice`` names, if ``user`` may use it on ``host``."""
    noun = "device" if host_kind == "device" else "virtual machine"
    if choice == "typed":
        return Pick("typed", "", user.pk, tenant.pk, host_kind, str(host.pk),
                    username=user.get_username(), port=TYPED_PORT)
    source, _, row_id = (choice or "").partition(":")
    if source in ("personal", "device", "shared") and _is_id(row_id):
        for pick, row in available(user, tenant, host_kind, host):
            if pick.source == source and pick.row_id == str(uuid.UUID(row_id)):
                if why := problem_with(source, row):
                    raise Refused(why, "login")
                return pick
    raise Refused(PICK_ONE.format(noun=noun), "login")


def _find(pick: Pick) -> Pick | None:
    """The same login, looked up again from nothing."""
    from django.contrib.auth import get_user_model

    from .ssh_terminal_consumer import may_connect

    user = get_user_model().objects.filter(pk=pick.user_id, is_active=True).first()
    if user is None:
        return None
    host, why = may_connect(user, pick.tenant_id, pick.host_kind, pick.host_id)
    if why:
        return None
    try:
        return resolve(user, host.tenant, pick.host_kind, host, pick.choice)
    except Refused:
        return None


# ─── the host key ────────────────────────────────────────────────────────────


@dataclass
class HostKeys:
    """What is known about a machine's keys, read before connecting."""

    accepted: dict  # fingerprint -> asyncssh key, for this address and port
    seen: set  # fingerprints observed and accepted by nobody
    elsewhere: set = field(default_factory=set)  # accepted, for another place
    trusted: object = None  # this person's TrustedHost row for this login, best this address
    may_accept: bool = False

    @property
    def algorithms(self) -> list[str]:
        """The accepted keys' algorithms, so a machine with several keys shows
        the one that was accepted."""
        out: list[str] = []
        for key in self.accepted.values():
            out += [a.decode() for a in key.sig_algorithms if a.decode() not in out]
        return out


def host_keys(pick: Pick, address: str) -> HostKeys:
    from django.contrib.auth import get_user_model

    from auth_api import rbac
    from core.models import Tenant

    from .models import SSHHostKey, TrustedHost

    accepted, seen, elsewhere = {}, set(), set()
    for row in SSHHostKey.objects.filter(
            tenant_id=pick.tenant_id, **_host_filter(pick.host_kind, pick.host_id),
    ).prefetch_related("acceptances"):
        places = [(host_key_trust.bare(a.address), a.port) for a in row.acceptances.all()
                  if not a.checks_only]
        if (host_key_trust.bare(address), pick.port) not in places:
            (elsewhere if places or row.uploaded else seen).add(row.fingerprint_sha256)
            continue
        try:
            accepted[row.fingerprint_sha256] = asyncssh.import_public_key(
                f"{row.key_type} {row.public_key}")
        except (asyncssh.KeyImportError, ValueError):
            log.warning("ssh terminal: host key %s can't be read", row.pk)
            accepted[row.fingerprint_sha256] = _Unreadable()
    trusted = None
    if pick.source in ("personal", "typed"):
        rows = list(TrustedHost.objects.filter(
            owner_id=pick.user_id, login_id=pick.row_id or None,
            **_host_q(pick.host_kind, pick.host_id)).order_by("-trusted_at", "-pk"))
        # The one for this address; else the last one, which says that it is new here.
        trusted = next((t for t in rows if host_key_trust.bare(t.address)
                        == host_key_trust.bare(address)), rows[0] if rows else None)
    user = get_user_model().objects.get(pk=pick.user_id)
    tenant = Tenant.objects.get(pk=pick.tenant_id)
    return HostKeys(accepted, seen, elsewhere, trusted,
                    may_accept=rbac.has_action(user, tenant, "sshhostkey", "change"))


class _Unreadable:
    sig_algorithms = ()


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


@dataclass
class Proof:
    """Whether the person proved it's them: just now, which agreeing to a
    machine takes, and lately, which using a login of their own takes."""

    fresh: bool = False
    lately: bool = False
    #: Enough to accept a key for everybody: half an hour after the last one.
    keys: bool = False
    #: Called once a key was, so that it is.
    used: object = None
    #: How long the next one counts, in words, and for more host keys.
    counts: str = ""
    counts_keys: str = ""


def proof_of(session, user_id) -> Proof:
    from importlib import import_module

    from django.conf import settings

    from auth_api import prove

    def used():
        # As it is by now, and only this added: the page works on beside us.
        now = import_module(settings.SESSION_ENGINE).SessionStore(session.session_key)
        prove.used_for_keys(now, user_id)
        now.save()

    fresh = prove.passes(session, user_id)
    return Proof(keys=prove.proved_for_keys(session, user_id), used=used if fresh else None,
                 fresh=fresh, lately=prove.passes(session, user_id, prove.LOGIN),
                 counts=prove.counts(), counts_keys=prove.counts(keys=True))


def _verdict(pick: Pick, keys: HostKeys, address: str, fingerprint: str, key_type: str,
             accept: str, proof: Proof) -> tuple[Refused | None, str]:
    """``(refusal, what to remember)`` for the key a machine just showed:
    remember "", ``person`` or ``machine``. Pure, so it can be asked while the
    connection waits; the rights behind ``machine`` are asked again when it is
    written. ``whole``: agreeing speaks for the machine, not for one person."""
    noun = pick.noun
    shown = {"fingerprint": fingerprint, "key_type": key_type, "address": address,
             "seen": fingerprint in keys.seen}
    prove = Refused(PROVE, "proof_required",
                    to=f"use {pick.name}" if fingerprint in keys.accepted
                    else f"send {pick.name} to {address}", counts=proof.counts)
    accepted = fingerprint in keys.accepted
    if keys.accepted and not accepted:
        return Refused(CHANGED.format(noun=noun), "hostkey_changed", **shown), ""
    agreed = bool(accept) and _same(accept, fingerprint)
    if pick.source in ("personal", "typed"):
        own = pick.source == "personal"
        t = keys.trusted
        if t is not None and (host_key_trust.bare(t.address), t.port, t.fingerprint) == (
                address, pick.port, fingerprint):
            return (prove if own and not proof.lately else None), ""
        if accepted and not own and t is None:
            return None, "person"
        if agreed:
            return (prove, "") if own and not proof.fresh else (None, "person")
        changed = ""
        if t is not None:
            changed = "key" if t.fingerprint != fingerprint else "address"
        elif not accepted and keys.elsewhere:
            changed = "address" if fingerprint in keys.elsewhere else "key"
        return Refused(
            f"Send your login to this {noun}?" if pick.source == "personal"
            else f"This {noun}'s SSH host key is new.",
            "hostkey_confirm", changed=changed, accepted=accepted, whole=False, **shown), ""
    if accepted:
        return None, ""
    moved = fingerprint in keys.elsewhere
    if not keys.may_accept:
        return Refused(MOVED if moved else NO_KEY, "hostkey_nobody", **shown), ""
    if agreed:
        return (None, "machine") if proof.keys else (Refused(
            PROVE, "proof_required", to=f"accept the host key of {address}",
            counts=proof.counts_keys), "")
    return Refused(
        f"This {noun}'s SSH host key was accepted for another address or port." if moved
        else f"The SSH host key of this {noun} is not accepted yet.", "hostkey_confirm",
        changed="address" if moved else "key" if keys.elsewhere or (
            keys.seen and fingerprint not in keys.seen) else "",
        accepted=False, whole=True, **shown), ""


def _note_key(pick: Pick, line: str):
    """The key a machine showed, on its list of observed keys."""
    from core.models import Tenant
    from danbyte_checks.ssh_hostkey import SSHKeyParseError, parse_public_key_line

    from .models import SSHHostKey
    from .ssh_host_keys import record_host_key

    host = _host(pick)
    if host is None:
        return None
    try:
        parsed = parse_public_key_line(line)
    except SSHKeyParseError:
        return None
    tenant = Tenant.objects.get(pk=pick.tenant_id)
    record_host_key(tenant, host, {
        k: parsed[k] for k in ("fingerprint", "key_type", "public_key")})
    return SSHHostKey.objects.filter(
        tenant=tenant, fingerprint_sha256=parsed["fingerprint"],
        **_host_filter(pick.host_kind, pick.host_id)).first()


def _who_accepts(pick: Pick) -> str:
    """Who can accept it, among those the person may know by name."""
    from django.contrib.auth import get_user_model

    host = _host(pick)
    if host is None:
        return ""
    viewer = get_user_model().objects.get(pk=pick.user_id)
    return host_key_trust.Accepters(host.tenant, viewer).of(host)


def _host(pick: Pick):
    from .ssh_terminal_consumer import _HOSTS

    return _HOSTS[pick.host_kind]["model"]().objects.filter(
        pk=pick.host_id, tenant_id=pick.tenant_id).first()


def _accept_for_machine(pick: Pick, line: str, address: str) -> None:
    from django.contrib.auth import get_user_model

    from auth_api import rbac
    from core.models import Tenant

    from .ssh_host_keys import accept_observed

    with transaction.atomic(), _acting(pick.user_id):
        row = _note_key(pick, line)
        user = get_user_model().objects.get(pk=pick.user_id)
        tenant = Tenant.objects.get(pk=pick.tenant_id)
        if row is None or not rbac.can_act_on(user, tenant, "sshhostkey", "change", row):
            raise Refused(NO_KEY, "hostkey_nobody")
        # For the place that was dialled, whatever the record says by now.
        accept_observed(row, address=address, ports=[pick.port], by=user)


def _acting(user_id):
    """The change log's name for what is written in the block."""
    from contextlib import contextmanager

    from django.contrib.auth import get_user_model

    from audit.context import clear_context, set_context

    @contextmanager
    def block():
        set_context(get_user_model().objects.get(pk=user_id), "", "ui")
        try:
            yield
        finally:
            clear_context()

    return block()


# ─── signing in ──────────────────────────────────────────────────────────────


async def _apart(fn, *args):
    """``fn`` in a thread of its own. The database thread is shared by every
    terminal of this process; a secret store that takes its time would hold
    them all up."""

    def run():
        close_old_connections()
        try:
            return fn(*args)
        finally:
            connections.close_all()

    return await asyncio.to_thread(run)


def _still_there(pick: Pick, address: str) -> None:
    """Refuse when the address somebody chose is no longer one of the machine's
    for them, or has become another one. Rules and rights may have gone while the
    host was answering, or a login was typed."""
    from django.contrib.auth import get_user_model

    from .connect_addresses import choose
    from .ssh_terminal_consumer import may_connect

    user = get_user_model().objects.filter(pk=pick.user_id, is_active=True).first()
    host = user and may_connect(user, pick.tenant_id, pick.host_kind, pick.host_id)[0]
    now = host and choose(user, host.tenant, pick.host_kind, host, pick.address_id)
    if not now or now.address != address:
        raise Refused(NO_ADDRESS.format(noun=pick.noun), "address")


def _secret_of(pick: Pick) -> dict:
    """The secret, looked up as if nothing had been checked before."""
    from django.contrib.auth import get_user_model

    from . import personal_logins
    from .models import DeviceCredential, PersonalLogin, SharedCredential
    from .secret_store import SecretStoreDisabled, SecretStoreError

    if why := pick.why_not():
        raise Refused(why, "login")
    model = {"personal": PersonalLogin, "device": DeviceCredential,
             "shared": SharedCredential}[pick.source]
    row = model.objects.get(pk=pick.row_id, tenant_id=pick.tenant_id)
    try:
        if pick.source == "personal":
            return personal_logins.read(row, get_user_model().objects.get(pk=pick.user_id))
        return row.resolve_secret() or {}
    except personal_logins.LoginProblem as exc:
        raise Refused(str(exc), "store") from None
    except SecretStoreDisabled:
        raise Refused(personal_logins.STORE_OFF, "store") from None
    except SecretStoreError as exc:
        log.warning("ssh terminal: secret of %s could not be read: %s", pick.choice,
                    type(exc).__name__)
        raise Refused(personal_logins.STORE_AWAY, "store") from None


class _Client(asyncssh.SSHClient):
    """Says whether the machine is the right one, then gives the secret once."""

    def __init__(self, pick, keys, address, accept, typed, proof):
        self.proof = proof
        self.pick, self.keys, self.address = pick, keys, address
        self.accept, self._typed = accept, typed
        self.refusal: Refused | None = None
        self.remember = ""
        self.line = self.fingerprint = ""
        self._given = False
        self.line_guard: Line | None = None

    def connection_made(self, conn) -> None:
        """Before the first byte: a guard on what this host may use."""
        self.line_guard = conn.danbyte_line = Line(conn)

    def validate_host_public_key(self, host, addr, port, key) -> bool:
        self.line = key.export_public_key().decode()
        self.fingerprint = key.get_fingerprint()
        self.refusal, self.remember = _verdict(
            self.pick, self.keys, self.address, self.fingerprint,
            key.get_algorithm(), self.accept, self.proof)
        return self.refusal is None

    def validate_host_ca_key(self, host, addr, port, key) -> bool:
        return False

    async def _secret(self) -> dict | None:
        """At most once per connection: a refused password is not tried again
        under another name, which is how accounts get locked."""
        if self._given or not self.fingerprint or self.refusal is not None:
            return None
        self._given = True
        try:
            if self.pick.address_id:
                await _apart(_still_there, self.pick, self.address)
            if self.remember == "machine":
                await _apart(_accept_for_machine, self.pick, self.line, self.address)
                if self.proof.used is not None:
                    await _apart(self.proof.used)
            if self.pick.source == "typed":
                typed, self._typed = self._typed, None
                return {"password": typed or ""}
            return await _apart(_secret_of, self.pick)
        except Refused as exc:
            self.refusal = exc
        except Exception:  # noqa: BLE001 - what went wrong is for the log
            log.exception("ssh terminal: the login could not be read")
            self.refusal = Refused("The login could not be read.", "store")
        return None

    async def password(self) -> str | None:
        value = await self._secret()
        return (value or {}).get("password") or None

    async def public_key_auth_requested(self):
        from .personal_logins import LoginProblem, load_key

        if self.pick.kind != "ssh_key":
            return None
        value = await self._secret()
        if value is None:
            return None
        try:
            return load_key(value)
        except LoginProblem as exc:
            self.refusal = Refused(str(exc), "login")
            return None


async def open_ssh(pick: Pick, address: str, *, accept: str = "", typed: str | None = None,
                   proof: Proof | None = None):
    """A signed-in connection to ``address``, or :class:`Refused`. ``accept`` is
    the fingerprint the person agreed to; ``typed`` a password not kept."""
    keys = await database_sync_to_async(host_keys)(pick, address)
    client = _Client(pick, keys, address, accept, typed, proof or Proof())
    options = {
        # Every key is asked of the client: an empty list trusts none.
        "known_hosts": ([], [], []), "client_factory": lambda: client,
        # Nothing of this server's own: no agent, no key files, no config, no ticket.
        "agent_path": None, "client_keys": None, "config": None, "gss_host": None,
        # Off: 100 KB can unpack to 100 MB before anybody can say no.
        "compression_algs": None,
        "connect_timeout": CONNECT_TIMEOUT, "login_timeout": SIGN_IN_TIMEOUT,
        "preferred_auth": "publickey" if pick.kind == "ssh_key"
        else "password,keyboard-interactive",
    }
    if keys.algorithms:
        options["server_host_key_algs"] = keys.algorithms
    if pick.kind != "ssh_key":
        options["password"] = client.password
    conn = None
    try:
        conn = await asyncio.wait_for(
            asyncssh.connect(host=address, port=pick.port, username=pick.username, **options),
            timeout=CONNECT_TIMEOUT + SIGN_IN_TIMEOUT)
        if client.line_guard is None or client.line_guard.why:
            # Cut off by us, which asyncssh takes for an ordinary end.
            raise asyncssh.ConnectionLost("cut off")
    except (asyncssh.Error, OSError, TimeoutError, ValueError) as exc:
        if client.line_guard is not None:
            client.line_guard.cut()
        raise _why(exc, client, keys) from None
    finally:
        client._typed = None
        if client.line:
            await _quietly(_note_key, pick, client.line)
            if client.refusal is not None and client.refusal.code == "hostkey_nobody":
                who = await _quietly(_who_accepts, pick)
                client.refusal.message = client.refusal.message.format(
                    noun=pick.noun, who=who or "A user who may change SSH host keys")
    await _quietly(_opened, pick, address, client)
    return conn


def _why(exc, client: _Client, keys: HostKeys) -> Refused:
    noun = client.pick.noun
    if client.refusal is not None:
        return client.refusal
    if client.line_guard is not None and client.line_guard.why == TOO_MUCH:
        return Refused(TOO_MUCH, "unreachable")
    if isinstance(exc, asyncssh.PermissionDenied):
        return Refused(REFUSED.format(noun=noun), "login_refused")
    if isinstance(exc, asyncssh.KeyExchangeFailed) and keys.accepted and not client.line:
        # It has no key of an accepted kind at all.
        return Refused(CHANGED.format(noun=noun), "hostkey_changed")
    if isinstance(exc, TimeoutError):
        # Before it showed a key nothing was there; after, it is only slow.
        return Refused(f"The {noun} didn't answer at {client.address} in time.",
                       "unreachable" if client.line else NO_ANSWER)
    if isinstance(exc, OSError):
        return Refused(f"The {noun} can't be reached at {client.address}.", NO_ANSWER)
    log.info("ssh terminal: %s", exc)
    return Refused(f"The {noun} ended the connection before anybody signed in.", "unreachable")


async def _quietly(fn, *args):
    """Bookkeeping never costs somebody their session."""
    try:
        return await database_sync_to_async(fn)(*args)
    except Exception:  # noqa: BLE001
        log.exception("ssh terminal: %s failed", fn.__name__)


def _opened(pick: Pick, address: str, client: _Client) -> None:
    """Remember what was used, and what the person agreed to."""
    from .models import LoginChoice, PersonalLogin, TrustedHost
    from .shared_login_hosts import used

    where = _host_q(pick.host_kind, pick.host_id)
    LoginChoice.objects.update_or_create(
        owner_id=pick.user_id, **where, defaults={"choice": pick.choice})
    if client.remember == "person":
        TrustedHost.objects.update_or_create(
            owner_id=pick.user_id, login_id=pick.row_id or None, **where, address=address,
            defaults={"port": pick.port, "fingerprint": client.fingerprint,
                      "trusted_at": timezone.now()})
    if pick.source == "personal":
        PersonalLogin.objects.filter(pk=pick.row_id).update(last_used_at=timezone.now())
    if pick.source == "shared":
        used(pick.row_id, **where)


# ─── what to offer ───────────────────────────────────────────────────────────


def offer(user, tenant, host_kind: str, host, own_only=False) -> dict:
    """The logins to pick from on ``host``, and the obvious one: the one picked
    for it, else the last one used here, else one's own that is offered first
    here, else the only one. ``why``: ``picked``, ``last``, a rule of
    :func:`first_here`, ``only`` or "". ``own_only``: for who may see the
    machine and not connect to it."""
    from auth_api import rbac

    from .models import LoginChoice

    # Connecting with a login takes its name; its user name is for who may see it.
    slugs = {"device": "devicecredential", "shared": "sharedcredential"}
    rows = [(pick, row) for pick, row in available(user, tenant, host_kind, host)
            if pick.source == "personal" or not own_only]
    rules = first_here(user, tenant, host_kind, host)
    out = []
    for pick, row in rows:
        named = pick.source == "personal" or rbac.can_act_on(
            user, tenant, slugs[pick.source], "view", row)
        out.append({
            "choice": pick.choice, "source": pick.source, "name": pick.name,
            "username": pick.username if named else "", "kind": pick.kind, "port": pick.port,
            "problem": problem_with(pick.source, row),
            "rule": rules.get(row.pk, "") if pick.source == "personal" else ""})
    usable = [o["choice"] for o in out if not o["problem"]]
    # By rule, the narrowest first; two by the same one, by name.
    ruled = sorted((o for o in out if o["rule"] and not o["problem"]),
                   key=lambda o: RULES.index(o["rule"]))
    last = "" if own_only else LoginChoice.objects.filter(
        owner=user, **_host_q(host_kind, host.pk)).values_list("choice", flat=True).first()
    best, why = "", ""
    if ruled and ruled[0]["rule"] == "picked":
        best, why = ruled[0]["choice"], "picked"
    elif last in usable or last == "typed":
        best, why = last, "last"
    elif ruled:
        best, why = ruled[0]["choice"], ruled[0]["rule"]
    elif len(usable) == 1 and not own_only:
        best, why = usable[0], "only"
    return {"logins": out, "best": best, "why": why}


#: Why a login of one's own is offered first on a machine, the narrowest first.
RULES = ("picked", "tag", "device_type", "role", "site")


def first_here(user, tenant, host_kind: str, host) -> dict:
    """``{login id: rule}`` for the logins of ``user`` offered first on
    ``host``: picked for it, or by one of its tags, its device type (a VM
    has none), its role or its site."""
    from . import personal_logins
    from .models import LoginPick

    mine = personal_logins.mine(user, tenant)
    found = {
        "picked": LoginPick.objects.filter(
            owner=user, login__in=mine, **_host_q(host_kind, host.pk)).values_list(
                "login_id", flat=True),
        "tag": mine.filter(default_tags__in=host.tags.values("pk")).values_list("pk", flat=True),
        "device_type": mine.filter(default_device_types=host.device_type_id).values_list(
            "pk", flat=True) if getattr(host, "device_type_id", None) else (),
        "role": mine.filter(default_roles=host.role_id).values_list("pk", flat=True)
        if host.role_id else (),
        "site": mine.filter(default_sites=host.site_id).values_list("pk", flat=True)
        if host.site_id else (),
    }
    out: dict = {}
    for rule in RULES:
        for pk in found[rule]:
            out.setdefault(pk, rule)
    return out
