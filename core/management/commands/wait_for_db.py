"""Wait until the database accepts connections, then exit 0.

    manage.py wait_for_db                # wait up to 120 s
    manage.py wait_for_db --timeout 30

Run before a service that gives up when Postgres is still starting, such as
the dev runserver after a reboot: its startup check fails once and it then
waits for a file change instead of retrying. Exits 1 when the timeout
passes, so systemd's own restart takes over.
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, connections


class Command(BaseCommand):
    help = "Wait until the database accepts connections."
    requires_system_checks: list = []

    def add_arguments(self, parser):
        parser.add_argument("--timeout", type=float, default=120.0,
                            help="Seconds to wait before giving up (default 120).")
        parser.add_argument("--interval", type=float, default=1.0,
                            help="Seconds between attempts (default 1).")

    def handle(self, *args, **opts):
        deadline = time.monotonic() + max(opts["timeout"], 0.0)
        conn = connections["default"]
        last = None
        while True:
            try:
                conn.ensure_connection()
                return
            except OperationalError as exc:
                last = exc
                conn.close()
            if time.monotonic() >= deadline:
                raise CommandError(f"Database not ready: {last}")
            time.sleep(opts["interval"])
