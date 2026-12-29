"""Deploy dispatch - launch an AWX/AAP job template, or POST a signed payload to
a generic webhook. Runs on the RQ low queue; records a DeployRun. All failures
are contained so a deploy problem never breaks the originating request/save.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid

from django.db import transaction

from core.batch_memo import remember
from core.ssrf import safe_get, safe_post, safe_request  # SSRF-guarded outbound

from . import awx

logger = logging.getLogger("danbyte.deploy")

#: The event of the scheduled drift check. A run with it only looks: it is
#: always a dry run, and only a target marked for it takes it.
DRIFT = "drift"


def _device_payload(tenant, device_ids):
    """A small, stable payload describing what to deploy."""
    return {
        "tenant": tenant.slug,
        "device_ids": [str(d) for d in device_ids],
        "limit": ",".join(str(d) for d in device_ids),
    }


# ── built-in automation providers ────────────────────────────────────────────
# Each is run(target, payload, event) -> (status, detail), with the status
# "launched", "failed" or "unknown" (it may have started), or None to leave the
# run as it is. Registered below so a plugin can add more (or override) via
# integrations.providers.


def _awx_asks_for_job_type(url, headers, target) -> bool | None:
    """Whether the job template lets a launch choose its job type (*Prompt on
    launch*). AWX starts one that doesn't as the template says, and only lists
    ``job_type`` under ``ignored_fields``, so it is read before. None when AWX
    doesn't show the template."""
    resp = safe_get(url, headers=headers, timeout=15, verify=target.ssl_verify)
    if resp.status_code != 200:
        return None
    return bool(resp.json().get("ask_job_type_on_launch"))


def _claim(run, target) -> bool:
    """Mark the run as sent, once and only while it waits. A job of ours that
    runs a second time, or a run cancelled meanwhile, gets False."""
    if run is None:
        return True
    from django.utils import timezone

    return bool(type(run).objects.filter(
        pk=run.pk, status="queued", sent_at__isnull=True,
    ).update(sent_at=timezone.now(), sent_to=awx.clean_url(target.base_url)))


def _keep_job(run, **fields) -> None:
    """The job number, and when to ask how it is."""
    if run is None:
        return
    from django.utils import timezone

    type(run).objects.filter(pk=run.pk).update(
        next_ask_at=timezone.now() + awx.PAUSES[0][1], **fields)


def _awx_provider(target, payload, event):
    from .script_targets import current_dispatch

    ctx = current_dispatch.get()
    run = ctx.run if ctx is not None else None
    if not target.job_template_id:
        return "failed", "The target has no job template, so nothing was started."
    url = (
        target.base_url.rstrip("/")
        + f"/api/v2/job_templates/{target.job_template_id}/launch/"
    )
    headers = awx.headers(target)
    body = {"extra_vars": payload}
    how = ""
    if event == DRIFT:
        try:
            asks = _awx_asks_for_job_type(url, headers, target)
        except Exception as exc:  # noqa: BLE001 - nothing was started
            return "failed", awx.why(exc)
        if asks is None:
            return "failed", "AWX did not show the job template."
        if asks:
            body["job_type"] = "check"
            how = " in check mode"
        else:
            how = " with the job type of its template"
    if not _claim(run, target):
        return None, "This run was sent already."
    try:
        resp = safe_post(
            url,
            json=body,
            headers=headers,
            timeout=15,
            verify=target.ssl_verify,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("AWX launch (%s): %s", target.name, type(exc).__name__)
        if awx.never_sent(exc):
            return "failed", f"{awx.why(exc)} No job was started."
        _keep_job(run)
        return "unknown", f"{awx.why(exc)} The job may be running."
    code = resp.status_code
    if code >= 500 or code == 408:
        _keep_job(run)
        return "unknown", f"AWX returned {code}. The job may be running."
    if code not in (200, 201, 202):
        reason = awx.said(resp, target)
        return "failed", f"AWX returned {code}{': ' + reason if reason else '.'}"
    try:
        job = resp.json()
        number = str(job["id"])[:32] if job.get("id") else ""
    except (ValueError, AttributeError, KeyError):
        number = ""
    if not number:
        _keep_job(run)
        return "unknown", "AWX did not return a job number. The job may be running."
    kind = "workflow_job" if job.get("type") == "workflow_job" else "job"
    _keep_job(run, job_id=number, job_type=kind)
    detail = f"AWX job launched{how} (job {number})."
    ignored = job.get("ignored_fields")
    if isinstance(ignored, dict) and "extra_vars" in ignored:
        detail += (" AWX ignored the variables: turn on Prompt on launch for them in the "
                   "job template.")
    return "launched", detail


def _webhook_provider(target, payload, event):
    body = json.dumps(payload).encode()
    headers = {
        "Content-Type": "application/json",
        "X-Danbyte-Event": f"deploy.{event}",
        "X-Danbyte-Delivery": str(uuid.uuid4()),
    }
    if target.token:
        sig = hmac.new(target.token.encode(), body, hashlib.sha512).hexdigest()
        headers["X-Danbyte-Signature"] = f"sha512={sig}"
    resp = safe_post(
        target.base_url, data=body, headers=headers, timeout=15,
        verify=target.ssl_verify,
    )
    if 200 <= resp.status_code < 300:
        return "launched", f"Webhook accepted ({resp.status_code})."
    return "failed", f"Webhook returned {resp.status_code}."


def _register_builtin_providers():
    from .providers import register_automation_provider
    from .script_targets import script_provider

    register_automation_provider("awx", _awx_provider)
    register_automation_provider("webhook", _webhook_provider)
    register_automation_provider("script", script_provider)


_register_builtin_providers()


def _vm_payload(tenant, vm_ids):
    """The provision payload: the intended VMs' build specs, re-read now.

    Ids are re-filtered to the target's tenant and to VMs still intended -
    the job runs later than the request, and a VM can be moved, deleted or
    un-ticked in between. ``device_ids``/``limit`` carry the VM ids too, for
    runners that only read those keys; ``object_type`` says what they are.
    """
    from api.models import VirtualMachine
    from api.vm_build import vm_build_spec

    vms = list(
        VirtualMachine.objects.filter(tenant=tenant, intended=True, id__in=vm_ids)
        .select_related("cluster", "device", "represents_device")
        .order_by("name")
    )
    ids = [str(v.id) for v in vms]
    return {
        "tenant": tenant.slug,
        "device_ids": ids,
        "limit": ",".join(ids),
        "object_type": "virtualmachine",
        "object_ids": ids,
        "represents_device_ids": [
            str(v.represents_device_id) for v in vms if v.represents_device_id
        ],
        "virtual_machines": [vm_build_spec(v) for v in vms],
    }


def _dispatch_user(user_id):
    """The user who started the deploy, re-read now: one deactivated since
    the enqueue starts nothing."""
    if not user_id:
        return None
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(pk=user_id, is_active=True).first()


def dispatch_deploy(target_id, device_ids, event="manual", run_id=None,
                    object_type="device", user_id=None, pipeline=None, dry_run=False):
    """Fire the target. Returns a small result dict and updates the DeployRun.
    ``user_id`` is who started the deploy (Deploy pressed, or the change's
    author); a script target runs as them when the script runs as its caller.
    ``pipeline`` is the step context of a pipeline run (``pipeline_run_id``,
    ``step``, ``dry_run``, ``steps``), added to the payload after the target's
    extra vars so a target cannot override it. ``dry_run`` asks a single
    target deploy to only report what it would do."""
    from .models import AutomationTarget, DeployRun
    from .script_targets import DispatchContext, current_dispatch

    target = AutomationTarget.objects.select_related("tenant").filter(
        id=target_id
    ).first()
    run = DeployRun.objects.filter(id=run_id).first() if run_id else None

    def finish(status, detail):
        if run is not None and status is not None:
            from django.utils import timezone

            # Conditional: a script started by this dispatch may already have
            # finished (inline, or on another worker) and set the final status.
            # A job that AWX is asked about has not finished yet.
            busy = status == "unknown" or (
                status == "launched"
                and DeployRun.objects.filter(pk=run.pk).exclude(job_id="").exists()
            )
            DeployRun.objects.filter(pk=run.pk, status="queued").update(
                status=status, detail=detail[:2000],
                finished_at=None if busy else timezone.now(),
            )
        return {"ok": status == "launched", "status": status, "detail": detail}

    if target is None or not target.enabled:
        return finish("failed", "Target missing or disabled.")
    if event == DRIFT:
        # Read now: the job may have waited, and a failed run can be retried.
        if not target.drift_check:
            return finish("failed", "This target is not used for drift checks.")
        dry_run = True

    if object_type == "virtualmachine":
        base = _vm_payload(target.tenant, device_ids)
        if not base["object_ids"]:
            return finish(
                "failed", "No intended virtual machine of this tenant is left to provision."
            )
    else:
        base = _device_payload(target.tenant, device_ids)
    payload = {**base, "event": event}
    payload.update(target.extra_vars or {})
    if run is not None:
        # So a webhook runner can report the outcome to
        # /api/deploy-runs/<run_id>/result/, and a job in AWX can be found
        # again. Not the target's extra vars' to change.
        payload["run_id"] = str(run.id)
    if pipeline:
        payload.update(pipeline)
    elif dry_run:
        payload["dry_run"] = True
    if event == DRIFT:
        payload["event"] = DRIFT  # not the target's extra vars' to change

    # Select the provider by kind; an unknown kind degrades to the generic
    # webhook rather than crashing (plugins register their own via
    # integrations.providers.register_automation_provider).
    from .providers import automation_provider

    provider = automation_provider(target.kind) or automation_provider("webhook")

    token = current_dispatch.set(DispatchContext(
        run=run, user=_dispatch_user(user_id), device_ids=list(base["device_ids"]),
        object_type=base.get("object_type") or "device",
        pipeline=pipeline or ({"dry_run": True} if dry_run else None),
    ))
    try:
        status, detail = provider(target, payload, event)
        return finish(status, detail)
    except Exception as exc:  # noqa: BLE001
        logger.warning("deploy dispatch error (%s): %s", target.name, exc)
        return finish("failed", str(exc))
    finally:
        current_dispatch.reset(token)


def enqueue_deploy(target, device_ids, *, event="manual", attempt=1, retry_of=None,
                   object_type="device", user=None, dry_run=False):
    """Create a DeployRun and enqueue the dispatch on the low queue. Returns the
    run (so the API can report it). ``attempt``/``retry_of`` link a re-dispatch
    back to the run it retries. ``object_type`` names what the ids are
    (``virtualmachine`` for a provision). ``user`` started the deploy. Never
    raises."""
    from .models import DeployRun

    user_id = str(user.pk) if getattr(user, "is_authenticated", False) else None

    run = DeployRun.objects.create(
        tenant=target.tenant, target=target, target_name=target.name,
        event=event, device_ids=[str(d) for d in device_ids], status="queued",
        attempt=attempt, retry_of=retry_of, object_type=object_type, dry_run=bool(dry_run),
    )
    try:
        from jobs import followups

        followups.enqueue(
            dispatch_deploy, str(target.id), [str(d) for d in device_ids],
            kind="deploy", tenant_id=target.tenant_id,
            event=event, run_id=str(run.id), object_type=object_type, user_id=user_id,
            dry_run=bool(dry_run),
        )
    except Exception:  # noqa: BLE001
        # Redis down etc. - run dispatch inline so the deploy still happens.
        try:
            dispatch_deploy(str(target.id), [str(d) for d in device_ids],
                            event=event, run_id=str(run.id), object_type=object_type,
                            user_id=user_id, dry_run=bool(dry_run))
        except Exception:  # noqa: BLE001
            logger.exception("inline deploy dispatch failed")
    return run


# ─── auto-dispatch on change (P2.5) ──────────────────────────────────────────
# Opt-in: an AutomationTarget with auto_on_change=True fires a deploy whenever a
# matching object in its tenant is saved. Best-effort - wrapped so a deploy (or a
# down Redis) can never break the originating save, exactly like webhooks.


def _slug_for(instance):
    from auth_api.object_types import slug_for_model

    try:
        return slug_for_model(type(instance))
    except Exception:  # noqa: BLE001
        return None


def target_covers(target, slug: str) -> bool:
    """object_types defaults to [device] when unset."""
    from auth_api.object_types import announced

    return announced(target.object_types or ["device"], slug)


def auto_fire(instance, slug: str | None = None) -> None:
    """Find auto_on_change targets for the instance's tenant + object type and
    enqueue a deploy for that single object. Never raises."""
    try:
        tenant_id = getattr(instance, "tenant_id", None)
        if tenant_id is None:
            return
        slug = slug or _slug_for(instance)
        if not slug:
            return
        from .models import AutomationTarget

        on_change = remember(
            ("auto targets", tenant_id), [AutomationTarget],
            lambda: list(AutomationTarget.objects.filter(
                tenant_id=tenant_id, enabled=True, auto_on_change=True)))
        targets = [t for t in on_change if target_covers(t, slug)]
        from .pipelines import auto_pipelines

        pipelines = auto_pipelines(tenant_id, slug)
        if not targets and not pipelines:
            return
        object_id = getattr(instance, "pk", None)
        if object_id is None:
            return
        from audit.context import current_user

        # The change's author: a script target that runs as its caller runs
        # as them. Read now - the commit hook may run outside the request.
        author = current_user()
        # After commit (#357): a rolled-back change must not be pushed to a
        # device, and the job must read the change as saved.
        transaction.on_commit(
            lambda: _auto_enqueue(targets, object_id, author, pipelines, slug)
        )
    except Exception:  # noqa: BLE001 - never break the originating save
        logger.exception("auto-deploy dispatch failed")


def _auto_enqueue(targets, object_id, author=None, pipelines=(), slug="device") -> None:
    for t in targets:
        try:
            enqueue_deploy(t, [object_id], event="auto", user=author)
        except Exception:  # noqa: BLE001
            logger.exception("auto-deploy dispatch failed (%s)", t.name)
    from .pipelines import start

    for p in pipelines:
        try:
            start(p, [object_id], object_type=slug, trigger="on_change", user=author)
        except Exception:  # noqa: BLE001
            logger.exception("auto-deploy pipeline failed (%s)", p.name)


def _on_auto_save(sender, instance, created, **kwargs):
    auto_fire(instance)


def connect() -> None:
    """Connect post_save for every tenant-scoped registered object type that an
    AutomationTarget could plausibly deploy. Targets self-filter via
    object_types; today only `device` is meaningful, but wiring the whole
    registry keeps it future-proof and cheap (the filter short-circuits)."""
    from django.db.models.signals import post_save

    from auth_api.object_types import _registry

    from .models import (
        AutomationTarget,
        DeployPipeline,
        DeployPipelineRun,
        DeployPipelineStep,
        DeployRun,
        Webhook,
    )

    skip = {AutomationTarget, DeployRun, Webhook, DeployPipeline, DeployPipelineRun,
            DeployPipelineStep}
    for slug, entry in _registry().items():
        model = entry["model"]
        if model in skip:
            continue
        if not any(f.name == "tenant" for f in model._meta.concrete_fields):
            continue
        post_save.connect(
            _on_auto_save, sender=model, dispatch_uid=f"autodeploy_save_{slug}"
        )
