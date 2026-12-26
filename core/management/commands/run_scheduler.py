"""Danbyte's periodic jobs, from one long-lived process.

Reads ``core.schedule.SCHEDULE`` and forks a child for each run (``core.beat``),
so a job costs a fork instead of a Python and Django start-up of its own::

    manage.py run_scheduler                  # the beat (container: every task)
    manage.py run_scheduler --bare-metal     # the beat, as danbyte-scheduler.service
    manage.py run_scheduler --list           # what it runs, how often, and where
    manage.py run_scheduler --run dispatch   # one job now, here, in the foreground
    manage.py run_scheduler --request search-reindex   # ask the running beat
    manage.py run_scheduler --once           # one pass, for a cron-driven install

Due-ness is a *slot* comparison, not a timer: each task's slot changes exactly
when it next becomes due, so a scheduler that restarted, or was a few seconds
late, still runs each occurrence once and never twice. Slots live in Redis, so a
restart does not re-send this morning's digest, and two replicas do not send it
twice - the claim is a single atomic GETSET.

``DANBYTE_SCHEDULER_OFF`` (``.env``) names jobs the beat leaves alone. So does the
switch on the Jobs page, which it reads again while it runs (``core.job_switch``).
"""
from __future__ import annotations

import logging
import signal
import time

from django.conf import settings
from django.core.management import get_commands, load_command_class
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import timezone

from core.beat import REQUESTS_KEY, TICK, Beat, run_commands
from core.job_switch import job_states, patient_redis, switched_off
from core.schedule import SCHEDULE, find, scheduler_tasks

log = logging.getLogger("danbyte.scheduler")

#: How often the beat looks for due work.
TICK_SECONDS = TICK
#: How long ``--request`` waits for a scheduler to take it. One that has just
#: started, at the end of an upgrade, loads Django first.
ANSWER_SECONDS = 15
#: How often it looks for finished runs while some are running, so the
#: durations it logs are close to the truth.
REAP_SECONDS = 0.1


class Command(BaseCommand):
    help = "Run Danbyte's periodic jobs from one process."
    # Started once and kept: the system checks belong to the web and migrate.
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument(
            "--bare-metal",
            action="store_true",
            help="Leave the tasks that keep their own systemd timer to it.",
        )
        parser.add_argument("--list", action="store_true",
                            help="Print the schedule and exit.")
        parser.add_argument("--once", action="store_true",
                            help="Run one pass over the schedule, wait for it, and exit.")
        parser.add_argument("--run", metavar="NAME",
                            help="Run one job now in this process, and exit with its result.")
        parser.add_argument("--request", metavar="NAME",
                            help="Ask the running scheduler to start a job now.")

    def handle(self, *args, **opts):
        tasks = scheduler_tasks(opts["bare_metal"])
        if opts["list"]:
            return self._list(opts["bare_metal"])
        if opts["run"]:
            return self._run_by_hand(opts["run"])
        if opts["request"]:
            return self._request(opts["request"], tasks)

        off = frozenset(settings.SCHEDULER_OFF)
        redis = _redis_or_none()
        if redis is None:
            log.warning("scheduler: no Redis - slots kept in memory, so a restart may "
                        "repeat a daily task")
        beat = Beat(tasks, redis=redis, off=off, read_off=_switched_off,
                    connect=_redis_or_none, about={"bare_metal": opts["bare_metal"]},
                    between=not opts["once"])
        _preload(tasks)

        if opts["once"]:
            beat.tick()
            beat.drain(lambda: False)
            beat.say_stopped()
            return

        self._signals = 0

        def on_signal(*_):
            self._signals += 1

        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, on_signal)

        skipped = sorted(t.name for t in tasks if t.name in off)
        self.stdout.write(self.style.SUCCESS(
            f"scheduler: {len(tasks)} task(s)"
            + (f"; off by DANBYTE_SCHEDULER_OFF: {', '.join(skipped)}" if skipped else "")
        ))
        next_tick = 0.0
        while not self._signals:
            if time.monotonic() >= next_tick:
                beat.tick()
                next_tick = time.monotonic() + TICK_SECONDS
            elif beat.running:
                beat.reap()
            time.sleep(REAP_SECONDS if beat.running else TICK_SECONDS)
        beat.say_stopped()
        # A first signal lets running jobs finish (systemd's stop timeout and
        # docker's grace period are the cap); a second one ends them.
        beat.drain(lambda: self._signals > 1)
        self.stdout.write("scheduler: stopped")

    def _list(self, bare_metal: bool) -> None:
        try:
            states = job_states()
        except DatabaseError:
            self.stderr.write("The database does not answer, so jobs that are off on the "
                              "Jobs page are not marked.")
            states = {}
        for task in SCHEDULE:
            if not task.in_container and not bare_metal:
                where = "bare metal only, own timer"
            elif task.own_timer:
                where = "own timer on bare metal"
            else:
                where = "scheduler"
            state, off = states.get(task.name), ""
            if state is None:
                off = "  (off)" if task.name in settings.SCHEDULER_OFF else ""
            elif not state.on and not (bare_metal and task.own_timer):
                off = "  (off on the server, .env)" if state.off_by == "server" else (
                    f"  (off on the Jobs page{', by ' + state.by if state.by else ''}, "
                    f"{timezone.localtime(state.at):%Y-%m-%d %H:%M})")
            self.stdout.write(
                f"{task.name:<22} {task.cadence:<26} {where:<26} "
                f"{', '.join(task.commands)}{off}"
            )

    def _run_by_hand(self, name: str) -> None:
        """The job's commands in this process, holding the same lock as the
        beat, so a hand run and a scheduled one never overlap."""
        task = find(name)
        if task is None:
            raise CommandError(f"no job {name!r}; see run_scheduler --list")
        beat = Beat((task,), redis=_redis_or_none())
        lock = beat._lock(task)
        if lock is False:
            raise CommandError(f"{task.name} is running now; try again when it is done")
        try:
            code = run_commands(task, tag=False)
        finally:
            beat._unlock(lock)
        if code:
            raise CommandError(f"{task.name} failed")

    def _request(self, name: str, tasks) -> None:
        task = find(name)
        if task is None or task not in tasks:
            raise CommandError(f"the scheduler does not run {name!r}; see run_scheduler --list")
        redis = _redis_or_none()
        if redis is None:
            raise CommandError(f"no Redis to reach the scheduler; run it here with --run {name}")
        redis.sadd(REQUESTS_KEY, task.name)
        until = time.monotonic() + ANSWER_SECONDS
        while redis.sismember(REQUESTS_KEY, task.name):
            if time.monotonic() < until:
                time.sleep(0.25)
            # Taken back, unless it was taken just now.
            elif redis.srem(REQUESTS_KEY, task.name):
                raise CommandError(
                    f"no scheduler answers, so {task.name} was not started; look at "
                    f"danbyte-scheduler, or run it here with --run {name}")
        self.stdout.write(f"the scheduler starts {task.name}")


def _switched_off():
    """Read on a connection of its own: the beat keeps none between runs, since a
    fork would share it."""
    from django.db import connection

    try:
        return switched_off()
    finally:
        connection.close()


def _preload(tasks) -> None:
    """Import every command module once, here, so each fork starts with it."""
    commands = get_commands()
    for task in tasks:
        for name in task.commands:
            try:
                load_command_class(commands[name], name)
            except Exception:  # noqa: BLE001 - the run itself reports it
                log.warning("scheduler: %s: command %s does not load", task.name, name)


def _redis_or_none():
    """Redis, or None when it doesn't answer. Never waits long: the beat asks
    between two passes."""
    try:
        connection = patient_redis(1, 5)
        connection.ping()
        return connection
    except Exception:  # noqa: BLE001
        return None
