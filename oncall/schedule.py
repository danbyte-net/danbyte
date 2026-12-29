"""Who is on call, from the rules alone.

Pure: no database, and no "now" of its own. Everything that asks who is on call
- the page, the badge, the API, the job that keeps the past - asks
:meth:`Rules.spans` or :meth:`Rules.at`. Times in and out are aware; spans are
``[start, end)`` in UTC, in order, without holes or overlaps.

How it works: every moment at which the answer could change (a handover, the
start or end of a shift, of time away, or of the hours of the team or a
rotation) cuts the window
into pieces. Within a piece nothing changes, so it is decided once, at its
start. Pieces with the same answer are joined again.

docs/architecture/on-call.md
"""
from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache

from api.business_hours import _minutes

UTC = dt.UTC
DAY = dt.timedelta(days=1)

ON, GAP, OFF_HOURS = "on", "gap", "off_hours"
ROTATION, SHIFT, COVER, AWAY_COVER = "rotation", "shift", "cover", "away_cover"
#: Why nobody can be reached.
NOBODY, AWAY, ACCOUNT_OFF, NO_EMAIL = "nobody", "away", "account_off", "no_email"
#: The account isn't one of the tenant any more.
NO_ACCESS = "no_access"

#: How far :meth:`Rules.at` looks for the end of what is now, and back for its
#: start: a turn is at most 90 days.
LOOK = 100 * DAY


@lru_cache(maxsize=8192)
def instant(day: dt.date, minutes: int, zone: dt.tzinfo) -> dt.datetime:
    """The moment, in UTC, at which the clock in ``zone`` shows ``minutes`` past
    midnight of ``day`` (1440 is the next midnight). A time the clock jumps over
    is the moment of the jump; a time it shows twice is the first one."""
    naive = dt.datetime.combine(day, dt.time()) + dt.timedelta(minutes=minutes)
    # fold=0 reads a time that comes twice as the first one.
    found = naive.replace(tzinfo=zone).astimezone(UTC)
    if found.astimezone(zone).replace(tzinfo=None) == naive:
        return found
    # Jumped over. Read with the offset before and the one after the jump, the
    # two moments lie on either side of it.
    low = naive.replace(tzinfo=zone, fold=1).astimezone(UTC)
    high = found
    before = low.astimezone(zone).utcoffset()
    while high - low > dt.timedelta(seconds=1):
        middle = (low + (high - low) / 2).replace(microsecond=0)
        if middle <= low:
            break
        if middle.astimezone(zone).utcoffset() == before:
            low = middle
        else:
            high = middle
    return high


@dataclass(frozen=True)
class Rotation:
    """People who take turns of ``days`` days, in the order of ``members``."""

    first: dt.date
    handover: dt.time
    days: int
    members: tuple[Hashable, ...]
    #: The standby of each member's turn, or None. Empty: nobody has one.
    standbys: tuple[Hashable | None, ...] = ()
    #: Those with the same name follow each other; others count beside it.
    name: str = ""
    #: When it counts, as ``Contact.business_hours``; empty is always.
    hours: Mapping = field(default_factory=dict)

    def standby(self, n: int) -> Hashable | None:
        """Of turn ``n``."""
        return self.standbys[n % len(self.members)] if self.standbys else None

    def turn(self, n: int, zone: dt.tzinfo) -> dt.datetime:
        return instant(self.first + dt.timedelta(days=n * self.days),
                       self.handover.hour * 60 + self.handover.minute, zone)

    def number(self, moment: dt.datetime, zone: dt.tzinfo) -> int:
        """Which turn ``moment`` is in; the first is 0."""
        n = (moment.astimezone(zone).date() - self.first).days // self.days
        while self.turn(n, zone) > moment:
            n -= 1
        while self.turn(n + 1, zone) <= moment:
            n += 1
        return n


@dataclass(frozen=True)
class Shift:
    """One person planned by hand. ``made`` decides between two that start
    together: the newest."""

    id: Hashable
    contact: Hashable
    start: dt.datetime
    end: dt.datetime
    cover: bool = False
    made: dt.datetime | None = None


@dataclass(frozen=True)
class Absence:
    contact: Hashable
    start: dt.datetime
    end: dt.datetime
    cover: Hashable | None = None
    made: dt.datetime | None = None
    #: Without a cover only the standby stands in, never the next in the rotation.
    skip_next: bool = False
    id: Hashable | None = None


@dataclass(frozen=True)
class Span:
    start: dt.datetime
    end: dt.datetime
    state: str
    #: Who is on call; in a gap, who should have been.
    contact: Hashable | None = None
    source: str | None = None
    reason: str | None = None
    shift: Hashable | None = None
    instead_of: Hashable | None = None
    #: The name of the rotation it comes from; empty for a shift.
    rotation: str = ""

    @property
    def answer(self) -> tuple:
        """All but the times: two spans in a row with the same one are one."""
        return (self.state, self.contact, self.source, self.reason, self.shift,
                self.instead_of, self.rotation)


def joined(spans) -> list[Span]:
    """Spans in order, with neighbours that say the same made into one."""
    out: list[Span] = []
    for s in spans:
        if s.end <= s.start:
            continue
        if out and out[-1].end == s.start and out[-1].answer == s.answer:
            out[-1] = replace(out[-1], end=s.end)
        else:
            out.append(s)
    return out


_FIRST = dt.datetime.min.replace(tzinfo=UTC)


def _latest(rows):
    """Of several that hold at once: the one that starts last, then the newest."""
    return max(rows, key=lambda r: (r.start, r.made or _FIRST), default=None)


@dataclass(frozen=True)
class Rules:
    """All that decides who is on call for one team."""

    zone: dt.tzinfo
    rotations: tuple[Rotation, ...] = ()
    shifts: tuple[Shift, ...] = ()
    absences: tuple[Absence, ...] = ()
    #: As ``Contact.business_hours``; empty is always.
    hours: Mapping = field(default_factory=dict)
    #: ``{contact: reason}`` for those who can't be reached.
    unreachable: Mapping = field(default_factory=dict)

    @cached_property
    def _lines(self) -> list[tuple[list[dt.datetime], list[Rotation]]]:
        """For each name the moments its rotations take over, and those."""
        lines: dict[str, list[Rotation]] = {}
        for r in sorted(self.rotations, key=lambda r: r.first):
            lines.setdefault(r.name, []).append(r)
        return [([r.turn(0, self.zone) for r in rows], rows) for rows in lines.values()]

    @cached_property
    def _days(self) -> dict:
        return {}

    def _open_on(self, hours, day: dt.date) -> list[tuple[dt.datetime, dt.datetime]]:
        """The spans of ``hours`` on one day."""
        key = (id(hours), day)
        if key not in self._days:
            spans = ([instant(day, _minutes(t), self.zone) for t in span]
                     for span in hours.get(str(day.weekday()), ()))
            self._days[key] = [(a, b) for a, b in spans if a < b]
        return self._days[key]

    def _rotation(self, moment) -> Rotation | None:
        """The rotation that counts. Of several, one with hours goes before one
        without, then the first by name."""
        day = moment.astimezone(self.zone).date()
        found = []
        for starts, rows in self._lines:
            i = bisect_right(starts, moment) - 1
            if i < 0 or not rows[i].members:
                continue
            hours = rows[i].hours
            # A day may end in the next one, where the clocks change at midnight.
            if not hours or any(a <= moment < b for d in (day - DAY, day)
                                for a, b in self._open_on(hours, d)):
                found.append(rows[i])
        return min(found, key=lambda r: (not r.hours, r.name), default=None)

    @cached_property
    def _away(self) -> dict[Hashable, list[Absence]]:
        out: dict[Hashable, list[Absence]] = {}
        for a in self.absences:
            out.setdefault(a.contact, []).append(a)
        return out

    # ── the moments at which something changes ─────────────────────────
    def _open(self, start, end, hours) -> list[tuple[dt.datetime, dt.datetime]]:
        """The ``hours`` that touch the window, joined."""
        day = start.astimezone(self.zone).date() - DAY
        last = end.astimezone(self.zone).date() + DAY
        out: list[tuple[dt.datetime, dt.datetime]] = []
        while day <= last:
            for a, b in self._open_on(hours, day):
                if out and a <= out[-1][1]:
                    out[-1] = (out[-1][0], max(b, out[-1][1]))
                else:
                    out.append((a, b))
            day += DAY
        return out

    def _cuts(self, start, end, hours) -> list[dt.datetime]:
        cuts = {start}
        for a, b in hours:
            cuts |= {a, b}
        for row in (*self.shifts, *self.absences):
            cuts |= {row.start, row.end}
        for starts, rows in self._lines:
            for i, rotation in enumerate(rows):
                until = min(end, starts[i + 1]) if i + 1 < len(rows) else end
                moment = max(start, starts[i])
                if moment >= until:
                    continue
                n = rotation.number(moment, self.zone)
                while (turn := rotation.turn(n, self.zone)) < until:
                    cuts.add(turn)
                    n += 1
                if rotation.hours:
                    for a, b in self._open(moment, until, rotation.hours):
                        cuts |= {a, b}
        return sorted(c for c in cuts if start <= c < end)

    # ── who, at one moment ─────────────────────────────────────────────
    def _absence(self, contact, moment) -> Absence | None:
        return _latest(a for a in self._away.get(contact, ()) if a.start <= moment < a.end)

    def is_away(self, contact, moment) -> bool:
        return self._absence(contact, moment) is not None

    def away_until(self, contact, moment) -> dt.datetime | None:
        """When they are back, by the one that ends last."""
        return max((a.end for a in self._away.get(contact, ()) if a.start <= moment < a.end),
                   default=None)

    def _decide(self, moment, shifts) -> tuple:
        """The :attr:`Span.answer` at ``moment``, inside the team's hours."""
        planned = [s for s in shifts if s.start <= moment < s.end]
        shift = _latest(s for s in planned if s.cover) or _latest(planned)
        order: list = []
        name = ""
        if shift is not None:
            who, source = shift.contact, COVER if shift.cover else SHIFT
        else:
            rotation = self._rotation(moment)
            if rotation is None:
                return (GAP, None, None, NOBODY, None, None, "")
            members, name = rotation.members, rotation.name
            n = rotation.number(moment, self.zone) % len(members)
            who, source = members[n], ROTATION
            order = [*members[n + 1:], *members[:n]]
            if (standby := rotation.standby(n)) is not None:
                order.insert(0, standby)
        made = shift.id if shift is not None else None
        instead_of = None
        away = self._absence(who, moment)
        if away is not None:
            if away.cover is not None and self._absence(away.cover, moment) is None:
                stand_in, source = away.cover, AWAY_COVER
            else:
                stand_in = self._stand_in([who, away.cover, *order], moment)
            if stand_in is None:
                return (GAP, who, source, AWAY, made, None, name)
            who, instead_of = stand_in, who
        reason = self.unreachable.get(who)
        return (GAP if reason else ON, who, source, reason, made, instead_of, name)

    def _stand_in(self, order, moment) -> Hashable | None:
        """The first in ``order`` who isn't away. After somebody who must not be
        followed by the next in the rotation, the standby or nobody."""
        for who in order:
            away = None if who is None else self._absence(who, moment)
            if away is not None and away.skip_next:
                return self.standby(moment)
            if who is not None and away is None:
                return who
        return None

    def order(self, moment: dt.datetime) -> list:
        """The people of the rotation at ``moment`` from the one whose turn it is
        on, without those who are away."""
        rotation = self._rotation(moment)
        if rotation is None:
            return []
        members = rotation.members
        n = rotation.number(moment, self.zone) % len(members)
        return [m for m in (*members[n:], *members[:n]) if self._absence(m, moment) is None]

    def standby(self, moment: dt.datetime) -> Hashable | None:
        """The standby of the turn at ``moment``, or who covers for them."""
        rotation = self._rotation(moment)
        if rotation is None:
            return None
        return self.here(rotation.standby(rotation.number(moment, self.zone)), moment)

    def here(self, who: Hashable | None, moment: dt.datetime) -> Hashable | None:
        """``who``, or who covers for them while they are away."""
        away = None if who is None else self._absence(who, moment)
        if away is None:
            return who
        covered = away.cover is not None and self._absence(away.cover, moment) is None
        return away.cover if covered else None

    def last_resort(self, fallback: Hashable, moment: dt.datetime) -> Hashable:
        """The fallback, or who covers for them. Away without a cover who can be
        reached, they are asked all the same: nobody comes after them."""
        who = self.here(fallback, moment)
        return fallback if who is None or who in self.unreachable else who

    def part_of(self, moment: dt.datetime, *also) -> set:
        """Everybody in a rotation that counts at ``moment`` or a later one, in
        a shift that was loaded, of ``also``, or covering for one of them."""
        people = {m for starts, rows in self._lines for i, r in enumerate(rows)
                  if i + 1 == len(rows) or starts[i + 1] > moment
                  for m in (*r.members, *r.standbys) if m is not None}
        people |= {s.contact for s in self.shifts} | (set(also) - {None})
        return people | {a.cover for a in self.absences
                         if a.contact in people and a.cover is not None}

    # ── what is asked ──────────────────────────────────────────────────
    def _pieces(self, start, end):
        """``(from, to, in the team's hours)``. Nothing changes within one."""
        hours = self._open(start, end, self.hours) if self.hours else []
        opens = [a for a, _ in hours]
        cuts = [*self._cuts(start, end, hours), end]
        for a, b in zip(cuts, cuts[1:], strict=False):
            i = bisect_right(opens, a) - 1
            yield a, b, not self.hours or (i >= 0 and a < hours[i][1])

    def spans(self, start: dt.datetime, end: dt.datetime) -> list[Span]:
        """Who is on call from ``start`` to ``end``, all of it."""
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        if end <= start:
            return []
        shifts = [s for s in self.shifts if s.start < end and s.end > start]
        return joined(
            Span(a, b, *self._decide(a, shifts)) if is_open else Span(a, b, OFF_HOURS)
            for a, b, is_open in self._pieces(start, end))

    def standbys(self, start: dt.datetime, end: dt.datetime) -> list[Span]:
        """Who is on standby from ``start`` to ``end``. Unlike :meth:`spans` this
        has holes: outside the hours, without a standby, and while the standby is
        on call."""
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        if end <= start:
            return []
        shifts = [s for s in self.shifts if s.start < end and s.end > start]
        out = []
        for a, b, is_open in self._pieces(start, end):
            who = self.standby(a) if is_open else None
            if who is not None:
                if self._decide(a, shifts)[1] != who:
                    out.append(Span(a, b, ON, who, rotation=self._rotation(a).name))
        return joined(out)

    def at(self, now: dt.datetime) -> tuple[Span, bool, Span | None]:
        """``(span, ends, next)``: what holds at ``now``; whether it ends within
        :data:`LOOK`; and the first span after it with somebody else, hours the
        team doesn't work left out. After off hours, simply the next one."""
        back, ahead = 8 * DAY, 15 * DAY
        while True:
            first, last = now - back, now + ahead
            spans = self.spans(first, last)
            i = next(n for n, s in enumerate(spans) if s.start <= now < s.end)
            span = spans[i]
            who = None if span.state == GAP else span.contact
            after = next((s for s in spans[i + 1:] if s.state != OFF_HOURS and (
                span.state == OFF_HOURS
                or (None if s.state == GAP else s.contact) != who)), None)
            whole = span.start > first or back >= LOOK
            if whole and (after is not None or ahead >= LOOK):
                return span, span.end < last, after
            if not whole:
                back = min(back * 4, LOOK)
            if after is None:
                ahead = min(ahead * 4, LOOK)
