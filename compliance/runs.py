"""The background run that works out a tenant's connection checks (#580).

One :class:`~compliance.models.ComplianceRun` row per tenant says where it
stands. :func:`request_run` queues a run - after an import, when a connection
rule is saved, nightly (``manage.py compliance_connections``) and on *Evaluate
now* - and only one works at a time per tenant: asking while one runs marks
the row, and another follows it. Whoever runs holds the row's ``token``; a run
whose worker died stops moving ``beat_at``, reads as failed after
:data:`STALE_AFTER`, and gives way to the next request. If it was only slow, it
finds its token gone and writes nothing more.

Results replace a rule's old ones in one transaction and only where they
changed.
"""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import (
    CONNECTION_CHECKS,
    CONNECTION_OBJECT_TYPE,
    ComplianceResult,
    ComplianceRule,
    ComplianceRun,
)

log = logging.getLogger("danbyte.compliance")

#: A run that has not moved for this long is dead, and so is one still
#: waiting for a worker.
STALE_AFTER = timedelta(minutes=30)
JOB_TIMEOUT = 25 * 60
STOPPED = "The check stopped before it finished."


class Superseded(Exception):
    """Another run took over."""


def rules_of(tenant):
    return ComplianceRule.objects.filter(
        tenant=tenant, enabled=True, check_type__in=CONNECTION_CHECKS)


def _stale(run, now) -> bool:
    at = run.beat_at if run.status == run.RUNNING else run.requested_at
    return at is None or at < now - STALE_AFTER


def _open(run) -> bool:
    return run.status in (run.QUEUED, run.RUNNING)


def state_of(tenant) -> dict | None:
    """The tenant's run for the page, or None when it has no connection
    rule. A dead run reads as failed."""
    if not rules_of(tenant).exists():
        return None
    run = ComplianceRun.objects.filter(tenant=tenant).first()
    if run is None:
        return {"status": ComplianceRun.IDLE, "finished_at": None, "error": ""}
    dead = _open(run) and _stale(run, timezone.now())
    return {
        "status": run.FAILED if dead else run.status,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "error": STOPPED if dead else run.error,
    }


def request_run(tenant_id) -> bool:
    """Queue a run for the tenant, unless it has no connection rule or one
    is already waiting. Whether a run will follow. Never raises: a caller's
    own work does not depend on it."""
    try:
        return _request(tenant_id)
    except Exception:  # noqa: BLE001
        log.exception("compliance: could not queue the connection checks of %s", tenant_id)
        return False


def _request(tenant_id) -> bool:
    if not rules_of(tenant_id).exists():
        return False
    now = timezone.now()
    with transaction.atomic():
        ComplianceRun.objects.get_or_create(tenant_id=tenant_id)
        run = ComplianceRun.objects.select_for_update().get(tenant_id=tenant_id)
        if _open(run) and not _stale(run, now):
            if run.status == run.RUNNING and not run.again:
                run.again = True
                run.save(update_fields=["again"])
            return True
        _queue(run, now)
    return True


def _queue(run, now) -> None:
    """Mark the locked row queued and enqueue once that is committed."""
    run.status, run.token, run.again = run.QUEUED, uuid.uuid4(), False
    run.requested_at, run.error = now, ""
    run.save()
    tenant_id, token = str(run.tenant_id), str(run.token)
    transaction.on_commit(lambda: _enqueue(tenant_id, token))


def _enqueue(tenant_id: str, token: str) -> None:
    import django_rq

    try:
        django_rq.get_queue("low").enqueue(run_job, tenant_id, token, job_timeout=JOB_TIMEOUT)
    except Exception:  # noqa: BLE001 - no Redis: say so instead of waiting
        log.exception("compliance: could not queue the connection checks of %s", tenant_id)
        ComplianceRun.objects.filter(tenant_id=tenant_id, token=token).update(
            status=ComplianceRun.FAILED, error="The background queue is not reachable.")


def run_job(tenant_id: str, token: str) -> None:
    """RQ entry point. Never raises - the outcome lands on the run's row."""
    now = timezone.now()
    mine = ComplianceRun.objects.filter(tenant_id=tenant_id, token=token)
    if not mine.filter(status=ComplianceRun.QUEUED).update(
        status=ComplianceRun.RUNNING, started_at=now, beat_at=now
    ):
        return  # another request took over, or this one ran already
    error = ""
    try:
        run_checks(tenant_id, token)
    except Superseded:
        return
    except Exception:  # noqa: BLE001
        log.exception("compliance: the connection checks of %s failed", tenant_id)
        error = "The check failed. The server log has the details."
    with transaction.atomic():
        run = ComplianceRun.objects.select_for_update().filter(
            tenant_id=tenant_id, token=token).first()
        if run is None:
            return
        run.status = run.FAILED if error else run.OK
        run.error, run.finished_at = error, timezone.now()
        if run.again:
            finished = run.finished_at
            _queue(run, finished)
        else:
            run.save()


def run_checks(tenant_id, token=None) -> int:
    """Work out every enabled connection rule of the tenant and store the
    results. How many rules were checked."""
    from core.models import Tenant

    from .connections import _Context, compute, spec_of
    from .engine import Plan, _models

    tenant = Tenant.objects.get(pk=tenant_id)
    models = _models()

    def beat():
        if token is not None and not ComplianceRun.objects.filter(
            tenant_id=tenant_id, token=token
        ).update(beat_at=timezone.now()):
            raise Superseded

    rules = list(rules_of(tenant))
    plan = Plan(tenant, rules)
    ctx = _Context(tenant)
    done = 0
    for rule in rules:
        if plan.error(rule):
            continue
        beat()
        spec, at = spec_of(rule), timezone.now()
        found = compute(
            tenant, plan, [rule], lambda t: models[t].objects.filter(tenant=tenant), ctx,
        )[rule.id]
        beat()
        if store(rule, spec, at, found, token):
            done += 1
    return done


def store(rule, spec: str, at, found: dict, token=None) -> bool:
    """Make ``found`` the rule's results. False when the rule is gone."""
    object_type = CONNECTION_OBJECT_TYPE[rule.check_type]
    with transaction.atomic():
        if token is not None and not ComplianceRun.objects.select_for_update().filter(
            tenant_id=rule.tenant_id, token=token
        ).exists():
            raise Superseded
        if not ComplianceRule.objects.select_for_update().filter(pk=rule.pk).exists():
            return False
        have = {r.object_id: r for r in ComplianceResult.objects.filter(rule=rule)}
        ComplianceResult.objects.filter(
            rule=rule, object_id__in=[pk for pk in have if pk not in found]).delete()
        new, changed = [], []
        for pk, (state, facts) in found.items():
            row = have.get(pk)
            if row is None:
                new.append(ComplianceResult(
                    tenant_id=rule.tenant_id, rule=rule, object_type=object_type,
                    object_id=pk, state=state, facts=facts))
            elif (row.state, row.facts, row.object_type) != (state, facts, object_type):
                row.state, row.facts, row.object_type = state, facts, object_type
                changed.append(row)
        ComplianceResult.objects.bulk_create(new, batch_size=2000)
        ComplianceResult.objects.bulk_update(
            changed, ["state", "facts", "object_type"], batch_size=1000)
        ComplianceRule.objects.filter(pk=rule.pk).update(
            checked_at=at, checked_spec=spec, updated_at=F("updated_at"))
    return True


def request_all() -> int:
    """Queue a run for every active tenant with a connection rule."""
    tenants = ComplianceRule.objects.filter(
        enabled=True, check_type__in=CONNECTION_CHECKS, tenant__is_active=True,
    ).order_by().values_list("tenant_id", flat=True).distinct()
    return sum(request_run(t) for t in tenants)
