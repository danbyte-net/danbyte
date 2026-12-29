"""The engine behind ``manage.py run_scheduler``: one process, a fork per run.

Every periodic job used to be a systemd timer that started its own Python and
Django - about 1.5 s of CPU before the job did anything, eight times a minute.
The beat loads Django once and forks for each run instead, which costs a few
milliseconds. A fork, not a thread, so a run that crashes, leaks or hangs takes
only itself down, and can be told apart from the others in ``ps`` and the logs.

The rules each run keeps:

- One run of a task at a time. A task still running when its next slot comes
  round skips that slot, as a systemd oneshot does; a Redis lock extends that
  to a second scheduler and to ``run_scheduler --run`` by hand.
- A task may have short rounds between its runs (``ScheduledTask.between``). A
  round is left out while the task or another round runs, and never holds up
  the run itself.
- A slow or failing run holds up no other task: each is its own process, and
  the beat only starts and reaps them.
- Every line says which task it belongs to: the beat logs start and finish with
  the task's name, and a child prefixes its own output with ``[name]``.
"""
from __future__ import annotations

import io
import json
import logging
import math
import os
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from django.core.management import call_command

from core.job_switch import ALIVE_EVERY, ALIVE_KEY, ALIVE_TTL, LAST_KEY, LAST_TTL
from core.schedule import ScheduledTask

log = logging.getLogger("danbyte.scheduler")

#: Slot keys outlive a daily task's gap, but not so long that a removed task
#: leaves rubbish in Redis for ever. The key is the one the container
#: scheduler has always used, so its history carries over.
SLOT_KEY = "danbyte:schedule:{unit}"
SLOT_TTL = 14 * 24 * 3600
#: Held while a run is alive and refreshed by the beat, so a beat that died
#: frees it within this many seconds.
LOCK_KEY = "danbyte:schedule:running:{name}"
LOCK_TTL = 90
LOCK_REFRESH = 20
#: ``run_scheduler --request NAME`` adds to this set; the beat starts each.
REQUESTS_KEY = "danbyte:schedule:requests"
#: A daily task the beat has no history for runs only this close to its time.
#: The first start after an upgrade must not send this morning's digest again.
CATCH_UP_GRACE = 10 * 60
#: Seconds between two passes (run_scheduler).
TICK = 1
#: How long a task waits for the one it runs after (dispatch after
#: materialise) when both fall due in the same pass.
AFTER_WAIT = 30
#: Seconds between two looks for a Redis that is away. It also looks when a job
#: is due, so that a second scheduler that found it already isn't doubled.
FIND_EVERY = 30
#: Seconds for which it takes the switches of the Jobs page as read.
OFF_REFRESH = 10


def local_now() -> datetime:
    """The host's wall clock, as systemd's OnCalendar= reads it."""
    return datetime.now().astimezone()


@dataclass
class Run:
    task: ScheduledTask
    pid: int
    started: float
    reason: str
    lock: object | None = None


@dataclass
class Beat:
    tasks: tuple[ScheduledTask, ...]
    redis: object | None = None
    #: DANBYTE_SCHEDULER_OFF, and what reads the switches of the Jobs page.
    off: frozenset[str] = frozenset()
    read_off: Callable[[], frozenset[str]] | None = None
    #: Connects to Redis again after it was away.
    connect: Callable[[], object | None] | None = None
    #: Whether it does the short rounds between two runs.
    between: bool = True
    #: What it says of itself while it runs (core.job_switch.scheduler).
    about: dict = field(default_factory=dict)
    #: Starts a run and returns its pid; tests swap it.
    spawn: object = None
    running: dict[str, Run] = field(default_factory=dict)
    _seen: dict[str, str] = field(default_factory=dict)
    _memory: dict[str, str] = field(default_factory=dict)
    _waiting: dict[str, float] = field(default_factory=dict)
    _refreshed: float = 0.0
    #: Rounds that failed: not tried again before the next run of their task.
    _failed: set[str] = field(default_factory=set)
    _switched_off: frozenset[str] = frozenset()
    _off_read: float = -math.inf
    _said_alive: float = -math.inf
    _sought: float = -math.inf
    _since: float = field(default_factory=time.time)

    def __post_init__(self):
        if self.spawn is None:
            self.spawn = fork_run

    # ── one pass ─────────────────────────────────────────────────────────────
    def tick(self, now: datetime | None = None) -> None:
        """Reap what finished, then start what is due. Cheap: Redis is asked
        only when a task's slot changes, plus one read for requests."""
        now = now or local_now()
        self.reap()
        self._find_redis()
        self._refresh_locks()
        self._say_alive()
        for task in self.tasks:
            self._consider(task, now)
            if self.between and task.round:
                self._consider_round(task, now)
        self._requests()

    def _consider(self, task: ScheduledTask, now: datetime) -> None:
        slot = task.slot(now)
        if slot is None or self._seen.get(task.unit) == slot:
            return
        if task.after and task.after in self.running:
            since = self._waiting.setdefault(task.unit, time.monotonic())
            if time.monotonic() - since < AFTER_WAIT:
                return
        self._waiting.pop(task.unit, None)
        self._seen[task.unit] = slot
        if task.name in self.off:
            return
        if self._is_switched_off(task):
            # Taken all the same: what was missed while it was off is not made
            # up for when it is on again, or after a restart.
            self._claim(task, slot)
            return
        if task.unit in self.running:
            run = self.running[task.unit]
            log.warning(
                "scheduler: %s is still running (pid %d, %.0fs); this run is skipped",
                task.name, run.pid, time.monotonic() - run.started,
            )
            return
        previous = self._claim(task, slot)
        if previous is False:
            return
        if previous is None and task.at and _late(task, now):
            # No history (a fresh install, the first start after the timers,
            # a flushed Redis): today's run may well have happened already.
            log.info("scheduler: %s next runs at %s", task.name, ", ".join(task.at))
            return
        self.start(task, "schedule")
        late = self.running.get(task.round.unit) if task.round else None
        if late and time.monotonic() - late.started >= task.every:
            log.warning("scheduler: %s is still running (pid %d, %.0fs)",
                        late.task.name, late.pid, time.monotonic() - late.started)

    def _consider_round(self, task: ScheduledTask, now: datetime) -> None:
        """A short round, when nothing of this task runs. Without Redis there is
        none: it could not hand its work to the workers."""
        rnd = task.round
        slot = rnd.slot(now)
        if self._seen.get(rnd.unit) == slot:
            return
        self._seen[rnd.unit] = slot
        if int(slot) % (task.every // rnd.every) == 0:
            self._failed.discard(rnd.unit)  # the run itself is due now
            return
        if (task.name in self.off or rnd.unit in self._failed or self.redis is None
                or task.unit in self.running or rnd.unit in self.running
                or self._is_switched_off(task) or self._runs_elsewhere(task)):
            return
        if self._claim(rnd, slot) is not False and self.redis is not None:
            self.start(rnd, "schedule")

    def _is_switched_off(self, task: ScheduledTask) -> bool:
        """Whether somebody switched it off on the Jobs page. Read again when it
        is older than OFF_REFRESH and something is due, so a click counts from the
        next run on. A database that is away changes nothing."""
        if self.read_off is None or task.fixed:
            return False
        if time.monotonic() - self._off_read >= OFF_REFRESH:
            self._off_read = time.monotonic()
            try:
                self._switched_off = self.read_off()
            except Exception:  # noqa: BLE001
                log.warning("scheduler: can't read which jobs are off", exc_info=True)
        return task.name in self._switched_off

    def start(self, task: ScheduledTask, reason: str) -> bool:
        lock = self._lock(task)
        if lock is False:
            log.log(logging.DEBUG if task.quiet else logging.WARNING,
                    "scheduler: %s is already running elsewhere; this run is skipped", task.name)
            return False
        try:
            pid = self.spawn(task)
        except Exception:  # noqa: BLE001 - out of processes, say; the next slot tries again
            log.exception("scheduler: %s could not start", task.name)
            self._unlock(lock)
            if task.quiet:
                self._failed.add(task.unit)
            return False
        self.running[task.unit] = Run(task, pid, time.monotonic(), reason, lock)
        log.log(logging.DEBUG if task.quiet else logging.INFO,
                "scheduler: %s started (pid %d%s)", task.name, pid,
                "" if reason == "schedule" else f", {reason}")
        return True

    def reap(self) -> None:
        for unit, run in list(self.running.items()):
            try:
                pid, status, usage = os.wait4(run.pid, os.WNOHANG)
            except ChildProcessError:
                pid, status, usage = run.pid, 255 << 8, None
            if pid == 0:
                continue
            code = os.waitstatus_to_exitcode(status)
            took = time.monotonic() - run.started
            cpu = f", cpu {usage.ru_utime + usage.ru_stime:.2f}s" if usage else ""
            if code == 0:
                log.log(logging.DEBUG if run.task.quiet else logging.INFO,
                        "scheduler: %s finished in %.1fs%s", run.task.name, took, cpu)
            elif code < 0:
                log.error("scheduler: %s was killed by signal %d after %.1fs%s",
                          run.task.name, -code, took, cpu)
            else:
                log.error("scheduler: %s failed (exit %d) after %.1fs%s",
                          run.task.name, code, took, cpu)
            if code and run.task.quiet:
                self._failed.add(unit)
            self._unlock(run.lock)
            del self.running[unit]

    def _say_alive(self) -> None:
        if time.monotonic() - self._said_alive < ALIVE_EVERY:
            return
        self._said_alive = time.monotonic()
        if self.redis is None:
            return
        try:
            self.redis.set(ALIVE_KEY, json.dumps({
                **self.about, "off": sorted(self.off), "since": self._since}), ex=ALIVE_TTL)
            self.redis.set(LAST_KEY, time.time(), ex=LAST_TTL)
        except Exception:  # noqa: BLE001
            self._lost_redis()

    def say_stopped(self) -> None:
        if self.redis is not None:
            try:
                self.redis.delete(ALIVE_KEY)
                self.redis.set(LAST_KEY, time.time(), ex=LAST_TTL)
            except Exception:  # noqa: BLE001 - it ends by itself
                pass

    # ── stopping ─────────────────────────────────────────────────────────────
    def drain(self, stop_waiting) -> None:
        """Wait for the running jobs to finish; ``stop_waiting()`` turning
        true sends them SIGTERM instead."""
        if self.running:
            log.info("scheduler: waiting for %s", ", ".join(
                r.task.name for r in self.running.values()))
        signalled = False
        while self.running:
            if stop_waiting() and not signalled:
                for run in self.running.values():
                    _kill(run.pid, signal.SIGTERM)
                signalled = True
            self.reap()
            self._refresh_locks()
            time.sleep(0.2)

    # ── Redis: slots, locks, requests ────────────────────────────────────────
    def _claim(self, task: ScheduledTask, slot: str):
        """The slot this task ran in last, or False when this occurrence is
        not ours to run (already run, or taken by another scheduler)."""
        key = SLOT_KEY.format(unit=task.unit)
        self._find_redis(due=True)
        if self.redis is not None:
            try:
                previous = _decode(self.redis.getset(key, slot))
                self.redis.expire(key, SLOT_TTL)
                return False if previous == slot else previous
            except Exception:  # noqa: BLE001
                self._lost_redis()
        previous = self._memory.get(key)
        self._memory[key] = slot
        return False if previous == slot else previous

    def _lock(self, task: ScheduledTask):
        if self.redis is None:
            return None
        try:
            lock = self.redis.lock(LOCK_KEY.format(name=task.name), timeout=LOCK_TTL,
                                   blocking=False, thread_local=False)
            return lock if lock.acquire() else False
        except Exception:  # noqa: BLE001
            self._lost_redis()
            return None

    def _runs_elsewhere(self, task: ScheduledTask) -> bool:
        try:
            return bool(self.redis.exists(LOCK_KEY.format(name=task.name)))
        except Exception:  # noqa: BLE001
            self._lost_redis()
            return True

    def _unlock(self, lock) -> None:
        if lock is None:
            return
        try:
            lock.release()
        except Exception:  # noqa: BLE001 - expired, or Redis is gone
            pass

    def _refresh_locks(self) -> None:
        if self.redis is None or time.monotonic() - self._refreshed < LOCK_REFRESH:
            return
        self._refreshed = time.monotonic()
        for run in self.running.values():
            if run.lock is not None:
                try:
                    run.lock.reacquire()
                except Exception:  # noqa: BLE001
                    pass

    def _requests(self) -> None:
        if self.redis is None:
            return
        try:
            names = self.redis.spop(REQUESTS_KEY, 32) or []
        except Exception:  # noqa: BLE001
            self._lost_redis()
            return
        by_name = {t.name: t for t in self.tasks}
        for name in map(_decode, names):
            task = by_name.get(name)
            if task is None:
                log.warning("scheduler: %s was asked for but is not one of this "
                            "scheduler's tasks", name)
            elif task.unit in self.running:
                log.info("scheduler: %s was asked for but is already running", name)
            else:
                self.start(task, "asked for")

    def _lost_redis(self) -> None:
        log.exception("scheduler: Redis unavailable, keeping slots in memory")
        self.redis, self._sought = None, -math.inf

    def _find_redis(self, due: bool = False) -> None:
        """Go back to Redis when it is there again (#618). Not in a thread: a
        fork while one holds a lock would hang the child. ``connect`` gives up
        after a second, and usually is refused at once."""
        if self.redis is not None or self.connect is None:
            return
        if time.monotonic() - self._sought < (TICK if due else FIND_EVERY):
            return
        self._sought = time.monotonic()
        redis = self.connect()
        if redis is None:
            return
        self.redis = redis
        try:
            self._hand_over()
        except Exception:  # noqa: BLE001
            self._lost_redis()
        if self.redis is None:
            return
        # At once: the Jobs page and other schedulers go by it.
        self._said_alive = -math.inf
        log.info("scheduler: uses Redis (again)")

    def _hand_over(self) -> None:
        """What was kept in memory goes to Redis: the slots, so that a restart or
        another scheduler doesn't run them again, and a lock for each job that
        still runs."""
        for key, slot in list(self._memory.items()):
            there = _decode(self.redis.get(key))
            if there is None or _order(there) < _order(slot):
                self.redis.set(key, slot, ex=SLOT_TTL)
            del self._memory[key]
        for run in self.running.values():
            if run.lock is not None:
                try:
                    run.lock.reacquire()
                    continue
                except Exception:  # noqa: BLE001 - it ran out while Redis was away
                    pass
            # Another scheduler may run the same job by now, and hold it.
            run.lock = self._lock(run.task) or None


def _order(slot: str):
    """Slots of one job, by time: numbers for one that runs every few minutes,
    else a date and a time."""
    return (1, int(slot), "") if slot.isdecimal() else (0, 0, slot)


def _late(task: ScheduledTask, now: datetime) -> bool:
    """True when the daily slot ``now`` falls in began a while ago."""
    passed = [t for t in sorted(task.at) if now.strftime("%H:%M") >= t]
    hh, mm = map(int, passed[-1].split(":"))
    began = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return (now - began).total_seconds() > CATCH_UP_GRACE


def _decode(value):
    return value.decode() if isinstance(value, bytes) else value


def _kill(pid: int, sig: int) -> None:
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass


# ── the run itself ───────────────────────────────────────────────────────────

class _Tagged(io.TextIOBase):
    """A command's stdout/stderr, each line prefixed with the task's name."""

    def __init__(self, name: str, stream):
        self.prefix = f"[{name}] "
        self.stream = stream
        self.buf = ""

    def write(self, text: str) -> int:
        self.buf += text
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            self.stream.write(self.prefix + line + "\n")
        return len(text)

    def flush(self) -> None:
        if self.buf:
            self.stream.write(self.prefix + self.buf + "\n")
            self.buf = ""
        self.stream.flush()

    def isatty(self) -> bool:
        return False


def _tag_log_records(name: str) -> None:
    factory = logging.getLogRecordFactory()

    def tagged(*args, **kwargs):
        record = factory(*args, **kwargs)
        record.msg = f"[{name}] {record.msg}"
        return record

    logging.setLogRecordFactory(tagged)


def run_commands(task: ScheduledTask, *, tag: bool = True) -> int:
    """Run a task's commands in order, in this process. One failing does not
    stop the rest (each records its own run on the Jobs page). 0 or 1."""
    out = _Tagged(task.name, sys.stdout) if tag else sys.stdout
    err = _Tagged(task.name, sys.stderr) if tag else sys.stderr
    failed = False
    for command in task.commands:
        try:
            call_command(*command.split(), stdout=out, stderr=err)
        except (Exception, SystemExit):  # noqa: BLE001
            log.exception("scheduler: %s: %s failed", task.name, command)
            failed = True
        finally:
            for stream in (out, err):
                try:
                    stream.flush()
                except Exception:  # noqa: BLE001
                    pass
    return 1 if failed else 0


def fork_run(task: ScheduledTask) -> int:
    """Run the task in a child of this process; the child's pid."""
    from django.db import connections

    # The child opens its own database connections; one shared with the
    # parent would be closed under it.
    connections.close_all()
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid:
        return pid
    code = 70
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, signal.SIG_DFL)
        _tag_log_records(task.name)
        code = run_commands(task)
    except BaseException:  # noqa: BLE001
        try:
            log.exception("scheduler: %s crashed", task.name)
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            connections.close_all()
            sys.stdout.flush()
            sys.stderr.flush()
        finally:
            os._exit(code)
