"""Delete closed problems the tenant doesn't keep any longer (Settings of
problems). Part of the daily job that deletes old data."""
from __future__ import annotations

import calendar

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.scheduled_runs import record_run
from problems.models import Problem, ProblemSettings


def months_ago(now, months: int):
    n = now.year * 12 + now.month - 1 - months
    year, month = n // 12, n % 12 + 1
    return now.replace(year=year, month=month,
                       day=min(now.day, calendar.monthrange(year, month)[1]))


def prune(now) -> int:
    gone = 0
    for row in ProblemSettings.objects.filter(
            keep_closed_months__isnull=False, tenant__deleting_at__isnull=True):
        old = Problem.objects.filter(
            tenant=row.tenant_id, solved_at__lt=months_ago(now, row.keep_closed_months),
        ).exclude(status__in=Problem.OPEN)
        for problem in old.iterator():
            problem.delete()
            gone += 1
    return gone


class Command(BaseCommand):
    help = "Delete closed problems older than each tenant keeps them."

    def handle(self, *args, **options):
        with record_run("prune-problems", "Prune problems") as run:
            gone = prune(timezone.now())
            said = f"deleted {gone} closed problem(s)"
            if gone:
                run.note(said, deleted=gone)
            else:
                run.skip("no closed problems past what is kept")
            if options["verbosity"]:
                self.stdout.write(said)
