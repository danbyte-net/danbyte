"""The background-run tick: continue runs whose worker died, start waiting
ones, have expired files removed. One row in core/schedule.py runs it every minute."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from jobs.runs import sweep


class Command(BaseCommand):
    help = "Continue interrupted background runs and remove their expired files."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        out = sweep()
        self.stdout.write(", ".join(f"{k.replace('_', ' ')} {v}" for k, v in out.items()))
