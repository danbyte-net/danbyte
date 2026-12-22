"""Write the rules the frontend's tests check its buttons against
(``frontend/src/lib/change-set-writes.fixture.json``)."""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Write the change set rules for the frontend's tests."

    def handle(self, *args, **options):
        from planning.tests_change_set_writes import FIXTURE, payload

        FIXTURE.write_text(json.dumps(payload(), indent=1, sort_keys=True) + "\n")
        self.stdout.write(str(FIXTURE))
