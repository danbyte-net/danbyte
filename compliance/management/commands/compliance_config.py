"""Queue what the configuration rules of every tenant haven't looked at yet (#464). Nightly,
the scheduler's compliance-config job.

    manage.py compliance_config
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from compliance.config_rules import all_tenants, night
from core.scheduled_runs import record_run


class Command(BaseCommand):
    help = "Queue the devices the configuration rules have to read."

    def handle(self, *args, **opts):
        with record_run("compliance-config", "Configuration rules") as run:
            tenants = all_tenants()
            if not tenants:
                run.skip("no configuration rules")
                return
            n = failed = 0
            for tenant_id in tenants:
                try:
                    n += night(tenant_id)
                except Exception as exc:  # noqa: BLE001 - the other tenants go on
                    failed += 1
                    self.stderr.write(f"{tenant_id}: {type(exc).__name__}")
            run.note(f"{n:,} to read" + (f", {failed} tenants failed" if failed else ""))
