"""Delete stored device config versions past each tenant's retention.

Run daily by danbyte-prune.timer.

    manage.py prune_stored_configs
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run
from integrations.stored_configs import prune


class Command(BaseCommand):
    help = "Prune stored device config versions per the tenant retention settings."

    def handle(self, *args, **opts):
        with record_run("prune-stored-configs", "Prune stored configs") as run:
            r = prune()
            msg = f"pruned {r['deleted']} stored config version(s) in {r['tenants']} tenant(s)"
            if r["deleted"]:
                run.note(msg, deleted=r["deleted"], tenants=r["tenants"])
            else:
                run.skip("no stored config versions past retention")
            self.stdout.write(msg)
