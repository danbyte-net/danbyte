"""One SSH connection's share of the process it lives in.

Every terminal, chat and live view of an install shares one event loop, so a
host that keeps that loop busy takes them all down with it. asyncssh (2.24) does
what a host asks for as fast as it asks: it answers any number of questions
nobody reads the answers to, unpacks 100 MB out of 100 KB, and makes new keys
again and again. :class:`Line` stands between the socket and asyncssh and keeps
one host to its share:

* **time**: at most :data:`SHARE` of the loop's time over a while, whatever it
  sends, and :data:`ALONE` while no other session has anything to read. More than that waits on the wire, where TCP makes the host wait. So it
  covers what isn't listed here;
* **what it makes us write**: with :data:`MAX_UNSENT` bytes of answers unread,
  nothing more is read from it until it has taken them, and when it doesn't for
  :data:`UNSENT_SECONDS`, that is the end of it;
* **new keys**: as many as fit in its time. A careful host asks for them after
  every megabyte, so their number says nothing;
* **channels and questions to sign in**: a few are normal, many end it;
* **what it may leave unfinished**: a packet has a largest size.

Compression is switched off where the connection is made (``terminal_login``):
nothing here sees what a packet unpacks to before it is in memory.

It uses asyncssh's private ``_transport``, ``_inpbuf`` and ``_finish_recv_packet``. If those names go, the
connection is refused rather than left without a guard.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import weakref
from collections import deque

log = logging.getLogger(__name__)

#: Of the loop's time, for one connection, and how much may be used at a stretch.
SHARE = 0.2
ALONE = 0.8
#: Seconds after its last data that a session still counts as wanting the loop.
WANTS = 1.0
STRETCH = 0.05
#: What making new keys takes at most, here (measured: 2 to 20 ms). It happens
#: outside the reading that is timed.
KEYS_COST = 0.02
#: Fed to asyncssh at once, so one read is never a long stop.
SLICE = 16 * 1024
MAX_UNSENT = 128 * 1024
UNSENT_SECONDS = 20
#: One packet at most, with room for the next header (asyncssh takes 256 KB).
MAX_UNFINISHED = 512 * 1024

#: How often within a minute, by message number (RFC 4250): a channel of its own
#: (a client is sent none), questions while signing in.
KEXINIT, CHANNEL_OPEN, INFO_REQUEST, BANNER = 20, 90, 60, 53
PER_MINUTE = {CHANNEL_OPEN: 20, INFO_REQUEST: 10, BANNER: 20}

TOO_MUCH = "The host asked for more than one connection may use."
DEAF = "The host stopped taking what was sent to it."


class Line:
    #: All of this process.
    open: weakref.WeakSet = weakref.WeakSet()

    def __init__(self, conn):
        self.conn = conn
        self.wire = conn._transport
        self._feed = conn.data_received
        # Called after every packet, whichever part of asyncssh took it.
        self._finish = conn._finish_recv_packet
        assert isinstance(conn._inpbuf, bytes | bytearray) and self.wire is not None
        self.loop = asyncio.get_running_loop()
        #: Why the guard cut it, or "".
        self.why = ""
        #: Told once with the reason, when there is a session to end.
        self.on_cut = None
        self._held: deque[bytes] = deque()
        self._stops: set[str] = set()
        self._debt = 0.0
        self._at = time.monotonic()
        self._turn: asyncio.TimerHandle | asyncio.Handle | None = None
        self._deaf: asyncio.TimerHandle | None = None
        self._counts: dict[int, deque[float]] = {k: deque() for k in PER_MINUTE}
        conn.data_received = self._received
        conn._finish_recv_packet = self._packet
        conn.pause_writing = self._unread
        conn.resume_writing = self._taken
        self.wire.set_write_buffer_limits(high=MAX_UNSENT)
        self._wanted = 0.0
        Line.open.add(self)

    @property
    def share(self) -> float:
        """Of the loop's time, now: together never more than :data:`ALONE`."""
        since = time.monotonic() - WANTS
        others = sum(1 for x in Line.open if x is not self and not x.why and x._wanted > since)
        return min(SHARE, ALONE / (others + 1)) if others else ALONE

    # ── reading ─────────────────────────────────────────────────────────────

    def stop(self, reason: str) -> None:
        """Read nothing more until :meth:`go` with the same reason."""
        self._stops.add(reason)
        with contextlib.suppress(Exception):
            self.wire.pause_reading()

    def go(self, reason: str) -> None:
        self._stops.discard(reason)
        if not self._stops and not self._held and not self.why:
            with contextlib.suppress(Exception):
                self.wire.resume_reading()
        self._next()

    def _received(self, data: bytes, datatype=None) -> None:
        if self.why or not data:
            return
        self._wanted = time.monotonic()
        view = memoryview(data)
        self._held.extend(bytes(view[i:i + SLICE]) for i in range(0, len(view), SLICE))
        self._work()

    def _next(self, wait: float = 0) -> None:
        if self._turn is None and self._held and not self.why and self._ready():
            self._turn = self.loop.call_later(wait, self._work_again)

    def _ready(self) -> bool:
        # A shell nobody reads from stops the wire, not what already came.
        return "unread" not in self._stops

    def _work_again(self) -> None:
        self._turn = None
        self._work()

    def _work(self) -> None:
        if self._turn is not None or not self._held or self.why or not self._ready():
            return
        began, share = time.monotonic(), self.share
        self._debt = max(0.0, self._debt - (began - self._at) * share)
        self._at = began
        self._feed(self._held.popleft())
        self._debt += time.monotonic() - began
        if len(self.conn._inpbuf) > MAX_UNFINISHED:
            self.cut(TOO_MUCH)
            return
        if self._held:
            self.stop("held")
            self._next(self._debt / share if self._debt > STRETCH else 0)
        elif self._debt > STRETCH:
            self.stop("held")
            self.loop.call_later(self._debt / share, self.go, "held")
        else:
            self.go("held")

    def _packet(self, pkttype, *args, **kwargs):
        if pkttype == KEXINIT:
            self._debt += KEYS_COST
        seen = self._counts.get(pkttype)
        if seen is not None:
            now = time.monotonic()
            seen.append(now)
            while seen and seen[0] < now - 60:
                seen.popleft()
            if len(seen) > PER_MINUTE[pkttype]:
                self.cut(TOO_MUCH)
        return self._finish(pkttype, *args, **kwargs)

    # ── writing ─────────────────────────────────────────────────────────────

    @property
    def unsent(self) -> int:
        try:
            return int(self.wire.get_write_buffer_size())
        except Exception:  # noqa: BLE001 - closed
            return 0

    def _unread(self) -> None:
        self.stop("unread")
        if self._deaf is None:
            self._deaf = self.loop.call_later(UNSENT_SECONDS, self.cut, DEAF)

    def _taken(self) -> None:
        if self._deaf is not None:
            self._deaf.cancel()
            self._deaf = None
        self.go("unread")

    # ── the end ─────────────────────────────────────────────────────────────

    def cut(self, why: str = "") -> None:
        """At once: what is queued is dropped, not sent."""
        first, self.why = not self.why, self.why or why or "closed"
        self._held.clear()
        for timer in (self._turn, self._deaf):
            if timer is not None:
                timer.cancel()
        self._turn = self._deaf = None
        with contextlib.suppress(Exception):
            self.conn.abort()
        with contextlib.suppress(Exception):
            self.wire.abort()
        if first and why:
            log.warning("ssh line: cut off %s: %s", self.conn.get_extra_info("peername"), why)
            if self.on_cut is not None:
                self.on_cut(why)
