"""Regular expressions somebody typed, matched under a deadline.

Python's ``re`` has none: ``^(a+)+$`` against forty letters keeps a process
busy for hours, and with it a web worker (#202, #606). So a pattern that comes
from a form, a file or the database is compiled and matched here and nowhere
else; ``core/tests_patterns.py`` reads the code and fails on one that isn't.

    problem = patterns.check(text)            # on save: "" or what is wrong
    found = patterns.compile(text).search(value)

A match has :data:`EACH` seconds, and everything inside one :func:`budget` (a
web request has one) a sum together, so many slow patterns are no slower than
one. Past it :class:`SlowPattern` is raised, whose text is for the reader.

The deadline is the ``regex`` package's. An Outpost comes without it; there a
timer signal stops ``re``, which only the main thread can have, and that is
where an Outpost runs its checks.
"""
from __future__ import annotations

import contextlib
import re
import signal
import threading
import time
from contextvars import ContextVar

try:
    import regex
except ImportError:  # an Outpost
    regex = None

#: Seconds one match may take.
EACH = 0.2
#: And all of them together inside one budget.
TOTAL = 2.0
#: A match this quick costs a budget nothing: a preview that sorts a hundred
#: thousand names by ordinary rules isn't slow for its patterns.
QUICK = 0.005
#: Seconds a pattern that keeps running out of time is left alone, outside a
#: budget: a job that tries it on ten thousand names would take an hour.
REST = 60
STRIKES = 5

#: How long a pattern may be with its repeats written out. ``regex`` does that when it
#: compiles, which no deadline stops: ``((a{999}){999}){999}`` takes all memory.
SIZE = 20_000

TOO_BIG = "This pattern repeats too much; simplify it."
TOO_SLOW = "This pattern takes too long to match; simplify it."

IGNORECASE = re.IGNORECASE


class PatternError(ValueError):
    """Not a regular expression, or one that can't be used here."""


class SlowPattern(PatternError):
    """Stopped at the deadline."""

    def __init__(self, message: str = TOO_SLOW):
        super().__init__(message)


class _Budget:
    def __init__(self, seconds: float):
        self.left = seconds


_budget: ContextVar[_Budget | None] = ContextVar("pattern_budget", default=None)
#: ``pattern -> (times it ran out, when last)``.
_strikes: dict[str, tuple[int, float]] = {}


@contextlib.contextmanager
def budget(seconds: float = TOTAL):
    """All matches inside together take no longer than ``seconds``."""
    token = _budget.set(_Budget(seconds))
    try:
        yield
    finally:
        _budget.reset(token)


class Pattern:
    """A compiled pattern whose every match has the deadline."""

    def __init__(self, compiled, text: str):
        self._rx, self.pattern = compiled, text

    @property
    def groupindex(self):
        return self._rx.groupindex

    @property
    def groups(self) -> int:
        return self._rx.groups

    def search(self, text: str):
        return self._run("search", text)

    def fullmatch(self, text: str):
        return self._run("fullmatch", text)

    def sub(self, replacement: str, text: str) -> str:
        return self._run("sub", replacement, text)

    def _run(self, how: str, *args):
        now = _budget.get()
        times, last = _strikes.get(self.pattern, (0, 0.0))
        if now is None and times >= STRIKES and time.monotonic() - last < REST:
            raise SlowPattern
        seconds = EACH if now is None else min(EACH, now.left)
        if seconds <= 0:
            raise SlowPattern
        started = time.monotonic()
        try:
            return _with_deadline(getattr(self._rx, how), args, seconds)
        except TimeoutError:
            if now is None:
                if len(_strikes) > 1000:
                    _strikes.clear()
                fresh = times + 1 if started - last < REST else 1
                _strikes[self.pattern] = (fresh, started)
            raise SlowPattern from None
        except _ERRORS as exc:  # a replacement that names a missing group
            raise PatternError(str(exc)) from None
        finally:
            took = time.monotonic() - started
            if now is not None and took > QUICK:
                now.left -= took


_ERRORS = (re.error, IndexError) + ((regex.error,) if regex else ())


def _with_deadline(run, args, seconds: float):
    if regex is not None:
        return run(*args, timeout=seconds)
    if threading.current_thread() is not threading.main_thread():
        raise PatternError("Patterns can't be matched here without the regex package.")

    def stop(*_):
        raise TimeoutError

    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        return run(*args)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _written_out(pattern: str) -> int:
    """The length of ``pattern`` with its repeats written out."""
    from re import _parser

    try:
        return _length(_parser.parse(pattern))
    except re.error:
        # Something only ``regex`` knows, such as \\p{L}: as if all repeats were nested.
        size = max(len(pattern), 1)
        for low, high in re.findall(r"\{(\d*),?(\d*)\}", pattern):
            size *= max(int(low or 1), int(high or 1), 1)
        return size


def _length(node) -> int:
    if isinstance(node, tuple) and len(node) == 3 and isinstance(node[0], int) \
            and isinstance(node[1], int) and hasattr(node[2], "data"):
        low, high, inside = node   # of a repeat
        times = low if high == _ENDLESS else high
        return max(times, 1) * _length(inside)
    if isinstance(node, (tuple, list)) or hasattr(node, "data"):
        return max(sum(_length(n) for n in node), 1)
    return 1


_ENDLESS = re._constants.MAXREPEAT if hasattr(re, "_constants") else None


def compile(pattern: str, flags: int = 0) -> Pattern:  # noqa: A001 - like re's
    """``pattern`` ready to match, or :class:`PatternError`."""
    engine = regex or re
    try:
        if regex is not None and _written_out(pattern) > SIZE:
            raise PatternError(TOO_BIG)
        return Pattern(engine.compile(pattern, _flags(engine, flags)), pattern)
    except RecursionError:
        raise PatternError(TOO_BIG) from None
    except (*_ERRORS, OverflowError) as exc:
        raise PatternError(str(exc)) from None


def _flags(engine, flags: int) -> int:
    return engine.IGNORECASE if flags & re.IGNORECASE else 0


def check(pattern: str, flags: int = 0) -> str:
    """What to say about ``pattern`` when it is saved, or "". It has to be one
    for ``re`` too, which is what an Outpost has, and get through a few texts
    made to be hard on it."""
    try:
        rx = compile(pattern, flags)
        re.compile(pattern, flags)
    except (PatternError, re.error, OverflowError, RecursionError) as exc:
        if str(exc) == TOO_BIG:
            return TOO_BIG
        return f"Not a valid regular expression: {exc}."
    with budget(EACH):
        try:
            for text in _hard(pattern):
                rx.search(text)
        except PatternError as exc:
            return str(exc)
    return ""


def _hard(pattern: str) -> list[str]:
    """Long runs of what the pattern is about, ending in something it isn't."""
    letters = list(dict.fromkeys([*(c for c in pattern if c.isalnum()), *"a0 -."]))[:20]
    runs = [c * 100 for c in letters]
    runs += ["a0" * 50, "a " * 50, "a.b-" * 25]
    lead = [c for c in re.findall(r"^\^?([A-Za-z0-9 ]+)", pattern)]
    return [f"{first}{run}\n!" for run in runs for first in ("", *lead)]
