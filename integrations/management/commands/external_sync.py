"""Enqueue due external syncs (Windows DHCP/DNS, hypervisors, ServiceNow,
Catalyst Center).

Run every minute by the scheduler's external-sync job.

    manage.py external_sync
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from integrations.sync_tasks import enqueue_due_syncs


class Command(BaseCommand):
    help = "Enqueue due Windows DHCP/DNS, virtualization, ServiceNow and Catalyst Center syncs."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("external-sync", "External sync (DHCP/DNS)") as run:
            r = enqueue_due_syncs()
            self.stdout.write(
                self.style.SUCCESS(f"external sync: {r['windows_queued']} windows, "
                f"{r['virt_queued']} virt, {r['servicenow_queued']} servicenow, "
                f"{r['catalyst_queued']} catalyst queued")
            )
            run.note(
                f"{r['windows_queued']} windows, {r['virt_queued']} virt, "
                f"{r['servicenow_queued']} servicenow, {r['catalyst_queued']} catalyst", **r
            )
