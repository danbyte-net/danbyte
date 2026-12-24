"""Look at every host again for the rules that set tags (#616). Nightly, the scheduler's
automatic-tags job: a read that got too old changes what a rule can tell, and nothing
else would say so.

    manage.py automatic_tags
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run


class Command(BaseCommand):
    help = "Queue a check of all hosts for the rules that set tags."

    def handle(self, *args, **opts):
        import django_rq

        from compliance import auto_tags
        from core.models import Tenant

        with record_run("automatic-tags", "Automatic tags") as run:
            n = 0
            for tenant in Tenant.objects.filter(is_active=True):
                if auto_tags.has_rules(tenant.pk):
                    django_rq.get_queue("low").enqueue(
                        auto_tags.run_all, str(tenant.pk), job_timeout=auto_tags.JOB_TIMEOUT)
                    n += 1
            if not n:
                run.skip("no rules that set tags")
                return
            run.note(f"{n} tenant{'' if n == 1 else 's'} queued")
