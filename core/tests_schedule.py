"""The schedule table and the systemd units must agree.

Docker installs had no scheduler at all for a while: the timers lived only in
``services/``, the compose stack never grew an equivalent, and the gap was
invisible because a check that never ran looks much like a check that ran and
found nothing. ``core.schedule.SCHEDULE`` is now the single answer to "what runs
periodically", and these tests hold the two deployment shapes to it.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from core.schedule import SCHEDULE, ScheduledTask, container_schedule, scheduler_tasks, timer_tasks

SERVICES = Path(__file__).resolve().parent.parent / "services"


def _exec_commands(unit: str) -> list[str]:
    """The management commands a unit's ExecStart lines invoke."""
    text = (SERVICES / f"{unit}.service").read_text()
    return re.findall(r"^ExecStart=.*?manage\.py\s+(\S+)", text, re.MULTILINE)


def _make_list(var: str) -> list[str]:
    makefile = (SERVICES.parent / "Makefile").read_text()
    return re.search(rf"^{var}\s*:=\s*(.*)$", makefile, re.MULTILINE).group(1).split()


def _on_calendar(unit: str) -> str:
    text = (SERVICES / f"{unit}.timer").read_text()
    found = re.findall(r"^OnCalendar=(.+)$", text, re.MULTILINE)
    assert len(found) == 1, f"{unit}.timer must declare exactly one OnCalendar"
    return found[0].strip()


def _schedule_from_calendar(spec: str) -> ScheduledTask:
    """Parse the two OnCalendar shapes Danbyte uses into table terms.

    Anything else fails loudly rather than being waved through - a new shape
    means this parser (and the container scheduler) needs to learn it.
    """
    minutes = re.fullmatch(r"\*:0/(\d+)", spec)
    if minutes:
        return ScheduledTask(unit="", commands=(), every=int(minutes.group(1)) * 60)
    daily = re.fullmatch(r"\*-\*-\* (\d{2}):(\d{2}):00", spec)
    if daily:
        return ScheduledTask(unit="", commands=(), at=(f"{daily.group(1)}:{daily.group(2)}",))
    stepped = re.fullmatch(r"\*-\*-\* (\d{2})/(\d+):(\d{2}):00", spec)
    if stepped:
        start, step, minute = int(stepped.group(1)), int(stepped.group(2)), stepped.group(3)
        return ScheduledTask(
            unit="",
            commands=(),
            at=tuple(f"{h:02d}:{minute}" for h in range(start, 24, step)),
        )
    raise AssertionError(f"Unrecognised OnCalendar {spec!r}")


class ScheduleParityTests(SimpleTestCase):
    def test_every_timer_is_an_own_timer_task(self):
        units = {p.stem for p in SERVICES.glob("*.timer")}
        self.assertEqual(units, {t.unit for t in timer_tasks()})

    def test_each_timer_matches_its_entry(self):
        for task in timer_tasks():
            with self.subTest(task.unit):
                self.assertEqual(task.commands, tuple(_exec_commands(task.unit)))
                parsed = _schedule_from_calendar(_on_calendar(task.unit))
                self.assertEqual(task.every, parsed.every)
                self.assertEqual(tuple(sorted(task.at)), tuple(sorted(parsed.at)))

    def test_the_makefile_installs_every_timer(self):
        """``install-services``, ``install-prod-services`` and the upgrader's
        ``link-units`` link and enable ``TIMERS``: a unit missing there never
        runs on bare metal, on a fresh install or after an upgrade."""
        self.assertEqual(set(_make_list("TIMERS")), {t.unit for t in timer_tasks()})

    def test_the_scheduler_runs_everything_else_on_bare_metal(self):
        on_metal = {t.unit for t in scheduler_tasks(bare_metal=True)}
        self.assertEqual(on_metal | {t.unit for t in timer_tasks()}, {t.unit for t in SCHEDULE})
        self.assertFalse(on_metal & {t.unit for t in timer_tasks()})
        unit = (SERVICES / "danbyte-scheduler.service").read_text()
        self.assertIn("manage.py run_scheduler --bare-metal", unit)
        self.assertIn("danbyte-scheduler", _make_list("SHARED_SERVICES"))

    def test_kept_timers_are_the_separate_ones(self):
        """Backups, the code-writing units and the upgrade stay timers."""
        self.assertEqual(
            {t.unit for t in timer_tasks()},
            {"danbyte-backups", "danbyte-prune", "danbyte-acme-renew", "danbyte-auto-upgrade"},
        )

    def test_retired_timers_are_gone_and_never_reused(self):
        """An upgrade takes RETIRED_TIMERS away: one of them back in TIMERS
        would be removed again by every upgrade."""
        retired = set(_make_list("RETIRED_TIMERS"))
        self.assertTrue(retired)
        self.assertFalse(retired & set(_make_list("TIMERS")))
        for unit in retired:
            self.assertFalse((SERVICES / f"{unit}.timer").exists(), unit)
            self.assertFalse((SERVICES / f"{unit}.service").exists(), unit)
        # Each is a job the scheduler runs now.
        self.assertLessEqual(retired, {t.unit for t in scheduler_tasks(bare_metal=True)})

    def test_the_jobs_page_lists_the_snmp_poll_beat(self):
        from jobs.views import SCHEDULED_TASKS

        self.assertIn("snmp-poll", {t["name"] for t in SCHEDULED_TASKS})

    def test_the_jobs_page_lists_the_oxidized_sync_beat(self):
        """The row's name is the one ``oxidized_sync`` records its runs under
        (#385)."""
        from jobs.views import SCHEDULED_TASKS

        self.assertIn("oxidized-sync", {t["name"] for t in SCHEDULED_TASKS})

    def test_the_jobs_page_lists_the_update_check_beat(self):
        """The release list the update check reads is filled in the background
        (#478); its row is the name ``update_check`` records runs under."""
        from jobs.views import SCHEDULED_TASKS

        self.assertIn("update-check", {t["name"] for t in SCHEDULED_TASKS})

    def test_the_vulnerability_refresh_is_scheduled_and_listed(self):
        """Server-mode vulnerability fetch (#451): a daily unit, run in
        containers too, with a Jobs page row named as ``vuln_refresh``
        records its runs."""
        from jobs.views import SCHEDULED_TASKS

        task = next(t for t in SCHEDULE if t.unit == "danbyte-vuln-refresh")
        self.assertEqual(task.commands, ("vuln_refresh", "vuln_maintenance"))
        self.assertEqual(task.at, ("05:50",))
        self.assertTrue(task.in_container)
        self.assertIn("vuln-refresh", {t["name"] for t in SCHEDULED_TASKS})
        # Exception expiry and the match purge (#451) ride the same unit,
        # with their own Jobs row, and run even when the fetch fails.
        self.assertIn("vuln-maintenance", {t["name"] for t in SCHEDULED_TASKS})
        self.assertIn(task, scheduler_tasks(bare_metal=True))

    def test_containers_skip_only_the_upgrade_beat(self):
        """A container upgrades by replacing its image, so it must not run the
        upgrader - but it has to run everything else the timers do."""
        skipped = {t.unit for t in SCHEDULE} - {t.unit for t in container_schedule()}
        self.assertEqual(skipped, {"danbyte-auto-upgrade"})

    def test_dispatch_waits_for_materialise(self):
        """What makes a fresh install measure something on its first pass
        instead of reporting "0 due" until the next materialise."""
        dispatch = next(t for t in SCHEDULE if t.unit == "danbyte-dispatch")
        self.assertEqual(dispatch.after, "danbyte-materialise")

    def test_every_after_names_a_task(self):
        units = {t.unit for t in SCHEDULE}
        for task in SCHEDULE:
            if task.after:
                self.assertIn(task.after, units, task.unit)


class SlotTests(SimpleTestCase):
    """Due-ness is a slot comparison - the property that makes a restarted or
    late scheduler run each occurrence exactly once."""

    def test_interval_slot_changes_once_per_interval(self):
        task = ScheduledTask(unit="x", commands=(), every=300)
        base = datetime(2026, 8, 13, 10, 0, 0)
        self.assertEqual(task.slot(base), task.slot(base + timedelta(seconds=299)))
        self.assertNotEqual(task.slot(base), task.slot(base + timedelta(seconds=301)))

    def test_daily_task_is_not_due_before_its_time(self):
        task = ScheduledTask(unit="x", commands=(), at=("07:00",))
        self.assertIsNone(task.slot(datetime(2026, 8, 13, 6, 59)))
        self.assertIsNotNone(task.slot(datetime(2026, 8, 13, 7, 0)))

    def test_daily_task_holds_one_slot_for_the_rest_of_the_day(self):
        """The restart case: coming back at 09:00 must not re-send the 07:00
        digest, and midnight must start a fresh slot."""
        task = ScheduledTask(unit="x", commands=(), at=("07:00",))
        morning = task.slot(datetime(2026, 8, 13, 7, 0))
        self.assertEqual(morning, task.slot(datetime(2026, 8, 13, 9, 0)))
        self.assertEqual(morning, task.slot(datetime(2026, 8, 13, 23, 59)))
        self.assertNotEqual(morning, task.slot(datetime(2026, 8, 14, 7, 0)))

    def test_multiple_times_each_get_their_own_slot(self):
        task = ScheduledTask(unit="x", commands=(), at=("00:00", "04:00"))
        self.assertNotEqual(
            task.slot(datetime(2026, 8, 13, 1, 0)),
            task.slot(datetime(2026, 8, 13, 5, 0)),
        )



    def test_interval_slots_follow_the_local_clock(self):
        """*:0/30 means :00 and :30 on the host's clock, as OnCalendar= has it,
        in a half-hour time zone too."""
        from datetime import timezone as tz

        task = ScheduledTask(unit="x", commands=(), every=1800)
        india = tz(timedelta(hours=5, minutes=30))
        self.assertEqual(task.slot(datetime(2026, 8, 13, 10, 0, tzinfo=india)),
                         task.slot(datetime(2026, 8, 13, 10, 29, 59, tzinfo=india)))
        self.assertNotEqual(task.slot(datetime(2026, 8, 13, 10, 29, 59, tzinfo=india)),
                            task.slot(datetime(2026, 8, 13, 10, 30, tzinfo=india)))
