"""Enqueue all due checks. Run every minute by a systemd timer (the
minute-resolution beat) - the scheduler's ``dispatch`` job. Between two of its
runs the scheduler does short rounds with ``--between``.

    manage.py dispatch_checks            # enqueue onto RQ
    manage.py dispatch_checks --sync     # run inline (no worker needed)
    manage.py dispatch_checks --between  # only hand out what is due
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from monitoring.scheduler import dispatch, dispatch_between


class Command(BaseCommand):
    help = "Enqueue worker jobs for every check that is due."
    # Run by a timer: skip the URL import and checks (core.tests_timer_commands).
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument(
            "--sync",
            action="store_true",
            help="Run due checks inline instead of enqueuing onto RQ.",
        )
        parser.add_argument(
            "--between",
            action="store_true",
            help="A short round between two runs: hand out what is due and nothing else. "
                 "Not listed on the Jobs page.",
        )

    def handle(self, *args, **opts):
        if opts["between"]:
            dispatch_between(sync=opts["sync"])
            return
        with record_run("dispatch", "Check engine (dispatch)") as run:
            result = dispatch(sync=opts["sync"])
            # Watched-endpoint TLS polling piggybacks the minute beat - isolated
            # from the IP check engine and guarded so it can never block dispatch.
            try:
                from monitoring.watched_endpoints import run_due_watched_endpoints

                run_due_watched_endpoints()
            except Exception:  # noqa: BLE001
                import logging

                logging.getLogger("monitoring.watched_endpoints").exception(
                    "watched-endpoint poll pass failed"
                )
            # Batched raw status-change mini-digests also ride the minute beat;
            # each channel fires only once its own interval has elapsed. Guarded.
            try:
                from monitoring.notify import run_due_status_change_digests

                run_due_status_change_digests()
            except Exception:  # noqa: BLE001
                import logging

                logging.getLogger("monitoring.notify").exception(
                    "status-change digest pass failed"
                )
            run.note(
                f"dispatched {result['due']} due check(s) in {result['jobs']} job(s)",
                due=result["due"],
                jobs=result["jobs"],
            )
            self.stdout.write(
                self.style.SUCCESS(
                    f"dispatched {result['due']} due check(s) in {result['jobs']} job(s)"
                )
            )
