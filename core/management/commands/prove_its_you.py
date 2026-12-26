"""See or set how often people prove it's them, on the server.

For an install where no superuser can answer the question any more: an identity
provider that doesn't say when somebody signed in, say. Whoever can run this can
read the database and its key, so it asks nothing. It is logged, and the
superusers are told, as when it is changed in the browser.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from auth_api.prove_setting import ORDER, change, in_words


class Command(BaseCommand):
    help = "Show or set when Danbyte asks a person to prove it's them."

    def add_arguments(self, parser):
        parser.add_argument("--ask", choices=ORDER)
        parser.add_argument("--minutes", type=int, help="How long one proof counts, 1 to 60.")

    def handle(self, *args, ask=None, minutes=None, **options):
        from audit.context import cause
        from core.models import DeploymentSettings

        now = DeploymentSettings.load()
        if minutes is not None and not 1 <= minutes <= 60:
            raise CommandError("--minutes is 1 to 60.")
        if ask or minutes:
            with cause("manage.py prove_its_you"):
                change(ask or now.prove_ask, minutes or now.prove_minutes)
            now.refresh_from_db()
        self.stdout.write(in_words(now.prove_ask, now.prove_minutes))
