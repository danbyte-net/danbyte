"""Keep every active SLA's figures current.

Run every 15 minutes by the scheduler's sla job: recomputes each agreement's open
period, closes the period that ended, recomputes closed periods while
exclusions may still be added, and freezes them after the grace window.
Then sends the scheduled reports that are due (monitoring.sla_schedule).

    manage.py sla_compute
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from monitoring import sla, sla_schedule


class Command(BaseCommand):
    help = "Recompute SLA figures and close finished periods."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("sla-compute", "Compute SLA figures") as run:
            r = sla.refresh()
            r.update(sla_schedule.run_due())
            msg = f"{r['agreements']} agreement(s), {r['failed']} failed"
            if r["reports_sent"] or r["reports_failed"]:
                msg += f"; {r['reports_sent']} report(s) sent, {r['reports_failed']} failed"
            self.stdout.write(self.style.SUCCESS(msg))
            run.note(msg, **r)
