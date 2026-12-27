"""Keep PagerDuty and Danbyte the same: who acknowledged what, and what failed
before (monitoring.pagerduty_sync).

Run every minute by the scheduler's pagerduty job.

    manage.py pagerduty_sync
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from monitoring import pagerduty_sync


class Command(BaseCommand):
    help = "Read acknowledgements from PagerDuty, and send what it missed."
    # Run by the scheduler: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("pagerduty", "PagerDuty") as run:
            r = pagerduty_sync.run_all()
            msg = (f"{r['channels']} channel(s), {r['read']} acknowledged in PagerDuty, "
                   f"{r['sent']} sent, {r['failed']} failed")
            self.stdout.write(self.style.SUCCESS(msg))
            run.note(msg, **r)
