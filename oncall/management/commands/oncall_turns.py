"""Write down who is on call, for the past in the schedule.

Run every minute by the scheduler's oncall job.

    manage.py oncall_turns
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from oncall import turns


class Command(BaseCommand):
    help = "Write down who is on call."
    # Run by the scheduler: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("oncall", "On-call turns") as run:
            r = turns.record()
            msg = f"{r['teams']} team(s), {r['changes']} change(s), {r['failed']} failed"
            self.stdout.write(self.style.SUCCESS(msg))
            run.note(msg, **r)
