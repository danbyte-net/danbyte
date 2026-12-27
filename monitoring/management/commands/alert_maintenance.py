"""Run periodic alert maintenance - renotify, escalation, flap dampening (A5),
and the messages to whoever is on call (oncall.steps, oncall.teams).

Run every minute by the scheduler's alert-maintenance job.

    manage.py alert_maintenance
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from monitoring.escalation import run_alert_maintenance
from oncall import steps, teams


class Command(BaseCommand):
    help = "Renotify / escalate / flap-dampen firing alerts, and tell whoever is on call."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("alert-maintenance", "Alert maintenance") as run:
            # Each on its own: what one can't do must not keep the other from it.
            try:
                r = run_alert_maintenance()
            finally:
                try:
                    oncall = steps.run_all()
                finally:
                    teams.run_all()
            self.stdout.write(
                self.style.SUCCESS(
                    f"alert maintenance: {r['flapping']} flapping, "
                    f"{r['escalated']} escalated, {r['renotified']} renotified"
                    f", {oncall['mails']} on-call mails"
                )
            )
            run.note(
                f"{r['flapping']} flapping, {r['escalated']} escalated, "
                f"{r['renotified']} renotified, {oncall['mails']} on-call mails"
                + (f", on-call failed for {oncall['failed']} tenants" if oncall["failed"] else ""),
                flapping=r["flapping"],
                escalated=r["escalated"],
                renotified=r["renotified"],
                oncall_mails=oncall["mails"],
            )
