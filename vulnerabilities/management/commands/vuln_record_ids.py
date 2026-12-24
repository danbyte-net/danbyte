"""File Debian's, Ubuntu's and Alpine's records under their CVE (#451): the
stored ones from before 0.22, and what an older worker still writes during an
upgrade (:mod:`vulnerabilities.record_ids`). Then match the tenants again whose
matches were made by the rules of an older release, once. Works for a minute at most and
goes on with the next run.

    manage.py vuln_record_ids
    manage.py vuln_record_ids --dry-run
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from vulnerabilities import record_ids


class Command(BaseCommand):
    help = "File the distributions' vulnerability records under their CVE."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true",
                            help="Only count what would move.")
        parser.add_argument("--seconds", type=float, default=record_ids.SECONDS,
                            help="Stop after this long.")

    def handle(self, *args, **opts):
        if opts["dry_run"]:
            n = record_ids.waiting()
            self.stdout.write(
                f"{n['records']:,} records would move: {n['renamed']:,} get their CVE's id, "
                f"{n['merged']:,} are merged into a record that is there. "
                f"{n['matches']:,} matches and {n['exceptions']:,} exceptions hang on them.")
            return
        with record_run("vuln-record-ids", "File vulnerability records under their CVE") as run:
            counts = record_ids.work(opts["seconds"])
            said = record_ids.said(counts)
            # Once the records are where they belong.
            again = 0 if counts.get("left") else record_ids.catch_up()
            if again:
                said += f". Matching {again} {'tenant' if again == 1 else 'tenants'} again"
            self.stdout.write(said)
            run.note(said, **counts, matched_again=again)
