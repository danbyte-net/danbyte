"""The life of a browser SSH session: how long it lasts, who may hold it, and
how a page that was reloaded finds it again.

A session belongs to the server, not to the socket that opened it. The socket
(:class:`TerminalSocket`) is a window on it: one at a time, and when it goes
away without a word the session waits a few minutes for the same person in the
same signed-in browser session to come back (:class:`SshResumeConsumer`).

How a login is chosen and whether it may be used is not decided here. That is
``ssh_terminal_consumer``, which opens the SSH connection and hands it over with
a context (``ctx``). This module reads from it:

* ``user_id``, ``user_name``, ``tenant_id``, ``tenant_name``, ``site_name``,
  ``host``, ``host_kind``, ``host_id``, ``host_repr``, ``host_noun``, ``site_id``;
* ``username``, the account on the machine; ``login``, what the list calls the
  login ("AD admin, yours"), and ``login_logged``, what the change log does
  ("personal login AD admin"). Never a secret;
* ``login_ok``, optional: a function without arguments that says why the login
  may not be used any more, or "". It is asked with the rights, in the database
  thread, for as long as the session lives.

What holds, each with its test in ``tests_ssh_sessions``:

* **Rights are asked again** every :data:`RECHECK_SECONDS`: the feature is on, the
  person active and signed in with the browser session it started in, and still
  allowed to connect to and view the host. No answer (a database that is away) is
  no, after :data:`MAX_UNSURE` tries.
* **Picking up** needs the sign-in cookie of the same browser session AND a
  secret only the tab that opened the session was told, sent as a message and
  never in an address. The server keeps its hash. Every refusal reads the same.
* **Bounded**: sessions per person and in all, time without input, a longest
  life, time without a window, what is kept to show again (in memory only) and
  what is on its way to a browser that doesn't keep up.

Sessions live in this process's memory. Danbyte runs one WebSocket process
(services/danbyte-ws.service); a restart ends them, and says so.
"""
from __future__ import annotations

import asyncio
import codecs
import contextlib
import hashlib
import hmac
import json
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass

import asyncssh
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer

from auth_api.socket_auth import key_of, signed_in_user

from . import terminal_list

log = logging.getLogger(__name__)

#: How often the rights are read again and the clocks are looked at.
RECHECK_SECONDS = 10
TICK_SECONDS = 1
MAX_UNSURE = 3
#: A warning this long before the end.
IDLE_WARNING = 60
LIFE_WARNING = 5 * 60
#: For the typed login, and for the secret of a session to pick up.
HELLO_SECONDS = 60

READ_CHUNK = 16 * 1024
#: Kept to show again after a reload: characters, the newest.
KEEP_CHARS = 256 * 1024
#: Output is stamped once per MARK_CHARS and the browser returns the stamps. With
#: MAX_MARKS of them out nothing more is read, so a program that floods its
#: terminal waits for the browser, as it does over ssh.
MARK_CHARS = 64 * 1024
MAX_MARKS = 4
#: And never faster than this, also with nobody looking.
MAX_RATE = 4 * 1024 * 1024
#: One message from the browser, and what the host has not taken yet.
MAX_INPUT = 256 * 1024
MAX_PENDING_INPUT = 1024 * 1024

#: For a polite goodbye; then the connection is dropped.
CLOSE_SECONDS = 3

#: What the host may send ahead of us, passed to ``create_process``.
WINDOW = 256 * 1024

#: Tells a page that comes back after a restart why its session is gone.
BOOT = secrets.token_hex(4)

GONE = "This terminal is closed."


@dataclass(frozen=True)
class Limits:
    per_person: int = 5
    total: int = 50
    idle: int = 30 * 60
    life: int = 8 * 60 * 60
    #: Without a window. 0: a session ends with its page.
    keep: int = 2 * 60

    @classmethod
    def of(cls, settings) -> Limits:
        return cls(
            per_person=settings.ssh_terminal_per_person,
            total=settings.ssh_terminal_total,
            idle=settings.ssh_terminal_idle_minutes * 60,
            life=settings.ssh_terminal_max_minutes * 60,
            keep=settings.ssh_terminal_keep_minutes * 60,
        )


class Registry:
    """The sessions of this process, and the places taken by those that are
    still signing in."""

    def __init__(self):
        self.sessions: dict[str, SshSession] = {}
        self._places: dict[object, int] = {}
        self._ending: set[asyncio.Task] = set()
        self._told_of_shutdown = False
        self._listing: asyncio.Task | None = None

    def take(self, user_id: int, limits: Limits):
        """A place, or why there is none. Nothing is awaited between the count
        and the taking, so two at once can't both have the last one."""
        mine = sum(1 for u in self._places.values() if u == user_id)
        if mine >= limits.per_person:
            return None, (f"You have {mine} open terminals, the most allowed. "
                          "Close one first.")
        if len(self._places) >= limits.total:
            return None, "Too many terminals are open. Try again later."
        place = object()
        self._places[place] = user_id
        return place, ""

    def give_back(self, place) -> None:
        self._places.pop(place, None)

    def find(self, session_id, token, user_id, session_key) -> SshSession | None:
        """The session, if this person in this browser session holds its
        secret. A wrong id and a wrong secret take the same path."""
        found = self.sessions.get(session_id) if isinstance(session_id, str) else None
        given = _hash(token if isinstance(token, str) else "")
        right = hmac.compare_digest(given, found.token_hash if found else _hash("\0"))
        if found is None or not right or not session_key:
            return None
        if found.user_id != user_id or found.session_key != session_key:
            return None
        return found

    def later(self, coro) -> asyncio.Task:
        """Run on, whatever happens to the caller."""
        task = asyncio.get_running_loop().create_task(coro)
        self._ending.add(task)
        task.add_done_callback(self._ending.discard)
        return task

    def be_listed(self) -> None:
        """Keep the administrators' list while there are sessions."""
        if self._listing is None or self._listing.done():
            self._listing = asyncio.get_running_loop().create_task(self._list())

    async def _list(self) -> None:
        while True:
            told = list(self.sessions.values())
            await terminal_list.round_(told)
            if not told and not self.sessions:
                return  # the list says so, and none began meanwhile
            await asyncio.sleep(terminal_list.EVERY)

    async def end_all(self, reason: str, code: str) -> None:
        for session in list(self.sessions.values()):
            session.end(reason, code)
        if self._ending:
            await asyncio.wait(list(self._ending), timeout=5)

    def watch_shutdown(self) -> None:
        """When daphne is stopped, end the sessions first: the page is told and
        the change log has the end. A killed process can do neither."""
        if self._told_of_shutdown:
            return
        self._told_of_shutdown = True
        import sys

        reactor = sys.modules.get("twisted.internet.reactor")
        if reactor is None or not reactor.running:
            return  # not under daphne: a test
        from twisted.internet.defer import Deferred

        loop = asyncio.get_running_loop()

        def stop():
            return Deferred.fromFuture(asyncio.ensure_future(
                self.end_all("Danbyte is being restarted or upgraded.", "restart"), loop=loop))

        reactor.addSystemEventTrigger("before", "shutdown", stop)


registry = Registry()


class SshSession:
    def __init__(self, *, conn, proc, ctx, session_key, limits, place):
        # Only what the session needs from here on: the context it was opened
        # with holds the secret, and is not kept.
        self.about = {k: ctx.get(k) for k in _ABOUT}
        self.login_ok = ctx.get("login_ok")
        self.conn, self.proc = conn, proc
        #: The guard terminal_login put on the connection.
        self.line = getattr(conn, "danbyte_line", None)
        self.user_id, self.session_key = ctx["user_id"], session_key
        self.limits, self.place = limits, place
        self.id = secrets.token_urlsafe(16)
        #: What the administrators' list calls it. Opens nothing.
        self.ref = secrets.token_hex(12)
        self.token = secrets.token_urlsafe(32)
        self.token_hash = _hash(self.token)
        self.started_at = time.time()
        self.input_at: float | None = None
        self._start = self._last_input = self._checked = _now()
        self._alone_since: float | None = None
        self._unsure = 0
        self._warned = ""
        self.resumed = 0
        # The window: ``holder`` has claimed it, ``out`` may be written to.
        self.holder = self.out = None
        self.claimed = False
        self._kept: deque[str] = deque()
        self._kept_chars = 0
        self._marks: deque[str] = deque()
        self._since_mark = 0
        self._room = asyncio.Event()
        self._room.set()
        self._writing = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []
        self.ended, self.reason, self._ended_by = False, "", ""

    # ── the window ──────────────────────────────────────────────────────────

    async def attach(self, socket) -> bool:
        """Show the session in ``socket``. False when it has a window already:
        two would type into one shell without knowing of each other."""
        if self.ended or self.holder is not None:
            return False
        self.holder, self._alone_since = socket, None
        again = self.claimed
        async with self._writing:
            await socket.say({"t": "ready", **self.described(), "again": again,
                              **({} if again else {"token": self.token})})
            if again:
                self.resumed += 1
                await socket.say({"t": "replay", "d": "".join(self._kept)})
            else:
                # Told once. From here only the page knows it.
                self.token = None
            self._warned = ""
            self.out = socket
        return True

    def detach(self, socket) -> None:
        """The window went away without ending the session."""
        if self.holder is not socket:
            return
        self.holder = self.out = None
        self._marks.clear()
        self._since_mark = 0
        self._room.set()
        if not self.limits.keep or not self.claimed:
            # A page that never answered was not told the secret for certain.
            self.end("The page was closed.", "closed")
            return
        self._alone_since = _now()

    def described(self) -> dict:
        a = self.about
        return {
            "id": self.id, "boot": BOOT, "started": self.started_at,
            "host": {"kind": a["host_kind"], "id": a["host_id"], "name": a["host_repr"],
                     "address": a["host"]},
            "login": a["login"] or a["username"], "username": a["username"],
            "tenant": {"id": str(a["tenant_id"]), "name": a["tenant_name"] or ""},
            "site": a["site_name"] or "",
            "keep": self.limits.keep,
        }

    # ── from the browser ────────────────────────────────────────────────────

    def told(self, msg: dict) -> None:
        self.claimed = True
        kind = msg.get("t")
        if kind == "i":
            data = msg.get("d")
            if isinstance(data, str) and data:
                self._type(data)
        elif kind == "keep":
            self._last_input = _now()
        elif kind == "r":
            with contextlib.suppress(asyncssh.Error, OSError):
                self.proc.change_terminal_size(_int(msg.get("cols"), 80), _int(msg.get("rows"), 24))
        elif kind == "k":
            # Only a stamp that arrived can be returned, so a page that claims to
            # keep up without reading can't make the server buffer for it.
            if self._marks and msg.get("k") == self._marks[0]:
                self._marks.popleft()
                self._room.set()
        elif kind == "end":
            self.end("You ended the session.", "ended")

    def _type(self, data: str) -> None:
        raw = data.encode("utf-8", "replace")
        if len(raw) > MAX_INPUT or self._pending_input() > MAX_PENDING_INPUT:
            self.end("Too much was typed or pasted at once.", "input")
            return
        self._last_input, self.input_at = _now(), time.time()
        with contextlib.suppress(asyncssh.Error, OSError):
            self.proc.stdin.write(raw)

    def _pending_input(self) -> int:
        channel = getattr(self.proc.stdin, "channel", None)
        sent = self.line.unsent if self.line is not None else 0
        try:
            return sent + int(channel.get_write_buffer_size())
        except (AttributeError, TypeError, ValueError):
            return sent

    # ── to the browser ──────────────────────────────────────────────────────

    def begin(self) -> None:
        hold_the_line(self)
        registry.sessions[self.id] = self
        registry.watch_shutdown()
        registry.be_listed()
        loop = asyncio.get_running_loop()
        self._tasks = [loop.create_task(self._pump()), loop.create_task(self._watch())]

    async def _pump(self) -> None:
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        window, read = _now(), 0
        try:
            while True:
                await self._room.wait()
                data = await self.proc.stdout.read(READ_CHUNK)
                if not data:
                    break
                await self._write(decode(data))
                read += len(data)
                spent = _now() - window
                if read / MAX_RATE > spent:
                    await asyncio.sleep(read / MAX_RATE - spent)
                if spent > 1:
                    window, read = _now(), 0
        except (asyncssh.Error, OSError):
            self.end("The connection to the host was lost.", "lost")
            return
        self.end("The host closed the session.", "exit")

    async def _write(self, text: str) -> None:
        if not text:
            return
        async with self._writing:
            self._kept.append(text)
            self._kept_chars += len(text)
            while self._kept_chars > KEEP_CHARS and len(self._kept) > 1:
                self._kept_chars -= len(self._kept.popleft())
            if self.out is None:
                return
            frame = {"t": "o", "d": text}
            self._since_mark += len(text)
            if self._since_mark >= MARK_CHARS:
                self._since_mark = 0
                frame["k"] = secrets.token_hex(8)
                self._marks.append(frame["k"])
                if len(self._marks) >= MAX_MARKS:
                    self._room.clear()
            await self.out.say(frame)

    # ── the clocks and the rights ───────────────────────────────────────────

    async def _watch(self) -> None:
        while not self.ended:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await self._look()
            except Exception:  # noqa: BLE001 - never leave a shell without its guard
                log.exception("ssh session: the check failed")
                self.end("Danbyte could not check your permissions.", "rights")

    async def _look(self) -> None:
        now, lim = _now(), self.limits
        if self._alone_since is not None and now - self._alone_since >= lim.keep:
            return self.end("The page did not come back in time.", "alone")
        if now - self._start >= lim.life:
            return self.end("The terminal reached its longest time open.", "life")
        if now - self._last_input >= lim.idle:
            return self.end("There was no input for too long.", "idle")
        if now - self._checked >= RECHECK_SECONDS:
            self._checked = now
            await self.ask_rights()
        await self._warn(now)

    async def ask_rights(self) -> bool:
        """Ask again whether this session may go on; end it when not."""
        try:
            why, code, limits = await still_allowed(self)
            self._unsure = 0
        except Exception:  # noqa: BLE001 - the database is away, or anything else
            self._unsure += 1
            log.warning("ssh session: rights unknown (%s of %s)", self._unsure, MAX_UNSURE,
                        exc_info=True)
            if self._unsure < MAX_UNSURE:
                return not self.ended
            why, code, limits = "Danbyte could not check your permissions.", "rights", None
        if why:
            self.end(why, code)
            return False
        self.limits = limits
        return not self.ended

    async def _warn(self, now: float) -> None:
        idle = self.limits.idle - (now - self._last_input)
        life = self.limits.life - (now - self._start)
        what = ""
        if life <= min(LIFE_WARNING, self.limits.life / 4):
            what = "life"
        if idle <= min(IDLE_WARNING, self.limits.idle / 2) and idle < life:
            what = "idle"
        if what == self._warned or self.out is None:
            return
        self._warned = what
        await self.out.say({"t": "warn", "why": what,
                            "left": round(idle if what == "idle" else life) if what else 0})

    # ── the end ─────────────────────────────────────────────────────────────

    def end(self, reason: str, code: str, by: str = "") -> None:
        """Once, from anywhere. The shell goes first, and the place with it.
        ``by``: the administrator who ended it, for the change log."""
        if self.ended:
            return
        self._ended_by = by
        self.ended, self.reason = True, reason
        registry.sessions.pop(self.id, None)
        registry.give_back(self.place)
        self._room.set()
        self._hang_up()
        registry.later(self._finish(reason, code))

    def _hang_up(self) -> None:
        for close in (self.proc.close, self.conn.close):
            with contextlib.suppress(Exception):
                close()
        if self.line is not None:
            # A host that takes nothing would keep the goodbye, and the socket.
            asyncio.get_running_loop().call_later(CLOSE_SECONDS, self.line.cut)

    def abandon(self) -> None:
        """Before it began: nothing to tell, nothing to log."""
        self.ended = True
        registry.give_back(self.place)
        self._hang_up()

    async def _finish(self, reason: str, code: str) -> None:
        current = asyncio.current_task()
        for task in self._tasks:
            if task is not current:
                task.cancel()
        socket, self.holder, self.out = self.holder, None, None
        if socket is not None:
            await socket.say({"t": "end", "m": reason, "code": code})
            await socket.shut()
        self._kept.clear()
        try:
            await write_log(self.about, "disconnect", {
                **login_facts(self.about),
                "lasted": _lasted(time.time() - self.started_at),
                "ended": reason, "ended_by": self._ended_by,
                **({"picked_up_again": self.resumed} if self.resumed else {}),
            })
        except Exception:  # noqa: BLE001
            log.exception("ssh session: its end could not be logged")


#: What of the opening context a session keeps.
_ABOUT = ("user_id", "user_name", "tenant_id", "tenant_name", "site_id", "site_name", "host",
          "host_kind", "host_id", "host_repr", "host_noun", "username", "login", "login_logged",
          "login_source", "login_id")


def login_facts(about: dict) -> dict:
    """Which login, as whoever reads the change log later understands it."""
    return {"host": about["host"], "connected_as": about["username"],
            "login": about.get("login_logged") or about.get("login")}


# ─── the sockets ─────────────────────────────────────────────────────────────

class TerminalSocket(AsyncWebsocketConsumer):
    """A window on a session: what both ways of getting one share."""

    # Point-to-point: no groups. An unconfigured alias, or Channels runs a Redis
    # receive loop whose timeout on an idle channel would close the socket.
    channel_layer_alias = "ssh-terminal-none"

    ssh: SshSession | None = None
    _hello: asyncio.Task | None = None

    async def say(self, frame: dict) -> None:
        with contextlib.suppress(Exception):  # the socket may be gone
            await self.send(json.dumps(frame))

    async def shut(self) -> None:
        with contextlib.suppress(Exception):
            await self.close()

    async def _fail(self, message, code=None):
        await self.say({"t": "error", "m": message, "code": code})
        await self.shut()

    def wait_for_hello(self) -> None:
        """A socket that asks for something doesn't wait for it for ever."""
        async def late():
            await asyncio.sleep(HELLO_SECONDS)
            await self._fail("Nothing was sent in time.", code="timeout")

        self._hello = asyncio.create_task(late())

    def heard(self) -> None:
        if self._hello is not None:
            self._hello.cancel()
            self._hello = None

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data or len(text_data) > 2 * MAX_INPUT:
            return
        try:
            msg = json.loads(text_data)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if msg.get("t") == "p":  # is anybody there?
            await self.say({"t": "p"})
        elif self.ssh is not None:
            if self.ssh.holder is self:
                self.ssh.told(msg)
        else:
            await self.first(msg)

    async def first(self, msg: dict) -> None:
        """A message before there is a session."""

    async def disconnect(self, code):
        self.heard()
        if self.ssh is not None:
            self.ssh.detach(self)


class SshResumeConsumer(TerminalSocket):
    """``/ws/ssh/resume/``: a page that was reloaded, or lost its connection,
    picks its session up again."""

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not getattr(user, "is_authenticated", False):
            await self.close(code=4401)
            return
        await self.accept()
        self.wait_for_hello()

    async def first(self, msg):
        if msg.get("t") != "resume" or self._hello is None:
            return
        self.heard()
        found = registry.find(msg.get("id"), msg.get("token"), self.scope["user"].pk,
                              key_of(self.scope))
        # Before anything of it is shown.
        if found is None or not await found.ask_rights():
            await self.say({"t": "gone", "m": GONE, "boot": BOOT})
            await self.shut()
        elif await found.attach(self):
            self.ssh = found
        else:
            await self.say({"t": "busy"})
            await self.shut()


# ─── the database ────────────────────────────────────────────────────────────

@database_sync_to_async
def still_allowed(session: SshSession):
    """``(why not, code, limits)``: the reason is "" while the session may go on."""
    return why_not(session.user_id, session.session_key, session.about, session.login_ok)


def why_not(user_id, session_key, about, login_ok=None):
    from core.models import DeploymentSettings

    from .ssh_terminal_consumer import may_connect
    from .terminal_login import FORBIDDEN

    settings = DeploymentSettings.load()
    if not settings.terminal_on:
        if settings.ssh_terminal_enabled:
            return FORBIDDEN, "off", None
        return "An administrator turned off the SSH terminal.", "off", None
    user = signed_in_user(user_id, session_key)
    if user is None:
        return "You were signed out.", "signed_out", None
    if why := may_connect(user, about["tenant_id"], about["host_kind"], about["host_id"])[1]:
        return why, "rights", None
    if login_ok is not None and (why := login_ok()):
        return why, "login", None
    return "", "", Limits.of(settings)


@database_sync_to_async
def write_log(about: dict, action: str, facts: dict) -> None:
    """On the machine's own change log. What was typed or shown never is."""
    from django.contrib.auth import get_user_model

    from audit import events

    from .ssh_terminal_consumer import _HOSTS

    # Ended because the account was deleted: the entry keeps the name.
    there = get_user_model().objects.filter(pk=about["user_id"]).exists()
    spec = _HOSTS[about["host_kind"]]
    events.write(
        action, facts, via="ui",
        tenant_id=about["tenant_id"], user_id=about["user_id"] if there else None,
        user_name=about["user_name"],
        object_type=spec["object_type"], object_label=spec["label"],
        object_id=about["host_id"], object_repr=about["host_repr"],
        object_site_id=about.get("site_id"))


def hold_the_line(session) -> None:
    """Let a pause in reading stop the host. asyncssh (2.24) pauses the channel
    only: it goes on taking in data, and grants the whole window again for every
    piece that is read, so a host that sends faster than we read fills the
    server's memory. Pausing the connection itself stops it at the sender. There
    is one shell on it, so nothing else waits. And a host that wants more than its
    share (:mod:`monitoring.ssh_line`) ends its own session."""
    line, channel = session.line, getattr(session.proc, "channel", None)
    if line is None or channel is None:
        return
    channel.pause_reading = lambda: line.stop("shell")
    channel.resume_reading = lambda: line.go("shell")
    line.on_cut = lambda why: session.end(why, "lost")


# ─── small things ────────────────────────────────────────────────────────────

_now = time.monotonic


def _hash(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8", "replace")).digest()


def _int(value, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return n if 0 < n <= 1000 else default


def _lasted(seconds: float) -> str:
    minutes, s = divmod(max(0, round(seconds)), 60)
    hours, m = divmod(minutes, 60)
    if hours:
        return f"{hours} h {m} min"
    return f"{m} min {s} s" if m else f"{s} s"

