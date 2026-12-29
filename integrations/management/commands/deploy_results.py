"""Ask AWX how its jobs ended. The scheduler runs it each minute."""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from integrations.awx import ask_due


class Command(BaseCommand):
    help = "Ask AWX how the jobs of deploy runs ended."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def handle(self, *args, **opts):
        with record_run("deploy-results", "Results from AWX") as run:
            n = ask_due()
            line = f"asked about {n['asked']} run(s), {n['lost']} lost launch(es)"
            run.note(line)
        self.stdout.write(line)
