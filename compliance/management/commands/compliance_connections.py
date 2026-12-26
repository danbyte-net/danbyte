"""Queue the connection checks of every tenant that has any (#580). Nightly,
the scheduler's compliance-connections job.

    manage.py compliance_connections
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from compliance.runs import request_all
from core.scheduled_runs import record_run


class Command(BaseCommand):
    help = "Queue the uplink, power and single-point-of-failure checks."

    def handle(self, *args, **opts):
        with record_run("compliance-connections", "Connection checks") as run:
            n = request_all()
            if not n:
                run.skip("no connection rules")
                return
            run.note(f"{n} tenant{'' if n == 1 else 's'} queued")
