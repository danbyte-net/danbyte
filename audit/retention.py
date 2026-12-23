"""Change-log retention - delete entries past CHANGELOG_RETENTION_DAYS.

Append-only audit data grows forever otherwise. Default 730 days (2 years);
``CHANGELOG_RETENTION_DAYS=0`` disables pruning. Deletes in bounded batches so a
large backlog never holds one giant transaction.
"""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import ChangeLogEntry

_BATCH = 5000


def _retention_days() -> int:
    """Days to keep audit entries. The admin Deployment setting wins; fall back
    to the CHANGELOG_RETENTION_DAYS env/setting (default 730)."""
    try:
        from core.models import DeploymentSettings

        return int(DeploymentSettings.load().changelog_retention_days)
    except Exception:  # noqa: BLE001 - table missing during early migrate, etc.
        return int(getattr(settings, "CHANGELOG_RETENTION_DAYS", 730))


def _access_days(ordinary: int) -> int:
    """Days to keep the entries about who may do what. Never less than the
    others: a shorter time would lose exactly these first."""
    try:
        from core.models import DeploymentSettings

        days = int(DeploymentSettings.load().access_log_retention_days)
    except Exception:  # noqa: BLE001 - as above: keep them
        return 0
    return 0 if not days or not ordinary else max(days, ordinary)


def _routine_days() -> int:
    """Days to keep the entries of syncs and polls (audit.bookkeeping)."""
    try:
        from core.models import DeploymentSettings

        return int(DeploymentSettings.load().routine_log_retention_days)
    except Exception:  # noqa: BLE001 - as above
        return 0


def prune(now=None) -> dict:
    now = now or timezone.now()
    days = _retention_days()
    access_days = _access_days(days)
    routine = _older_than(now, _routine_days(), routine=True)
    return {
        "routine_deleted": routine,
        "deleted": routine + _older_than(now, days, access=False)
        + _older_than(now, access_days, access=True),
        "retention_days": days, "access_retention_days": access_days,
    }


def _older_than(now, days: int, **which) -> int:
    if not days:
        return 0
    cutoff = now - timedelta(days=days)
    total = 0
    while True:
        ids = list(
            ChangeLogEntry.objects.filter(timestamp__lt=cutoff, **which).values_list(
                "id", flat=True
            )[:_BATCH]
        )
        if not ids:
            break
        deleted, _ = ChangeLogEntry.objects.filter(id__in=ids).delete()
        total += deleted
        if len(ids) < _BATCH:
            break
    return total
