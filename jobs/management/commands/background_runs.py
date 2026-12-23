"""The background-run tick: continue runs whose worker died, start waiting
ones, have expired files removed, and pick up follow-up work that was left behind. One row in core/schedule.py runs it every minute."""
from __future__ import annotations

import logging

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from jobs import followups
from jobs.runs import sweep

log = logging.getLogger("danbyte.jobs")


class Command(BaseCommand):
    help = "Continue interrupted background runs and remove their expired files."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("background-runs", "Continue interrupted work") as run:
            from vulnerabilities.jobs import sweep as changed_hosts

            out = sweep()
            for name, step in (("put_back", followups.repair), ("changed_hosts", changed_hosts)):
                try:
                    out[name] = step()
                except Exception:  # noqa: BLE001 - Redis away: next minute
                    log.warning("background tick: %s failed", name, exc_info=True)
            said = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in out.items())
            self.stdout.write(said)
            run.note(said)
