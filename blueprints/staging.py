"""Stage a deployment as a planned change (docs/features/blueprints.md#staging-a-deployment).

A blueprint's objects refer to each other (a cable to a device that does
not exist yet, an address on an interface the same run adds), and a planned
create holds ids, so one planned create per object can't express a
deployment. Staging records it as **one** planned change instead: a
create of the deployment itself (``object_type`` ``blueprints.blueprintdeployment``,
``object_id`` the planned deployment row). Applying it runs the blueprint
with the stored body and values, through the same engine and the same gate
as Deploy: ``deploy`` on the blueprint at the site, *view* on every
blueprint it includes, and ``add`` on every type it makes, checked by the
person applying, at that moment. Included blueprints are made from the
bodies the review used, kept on the planned deployment.

Cancelling or deleting the planned change deletes the planned deployment:
nothing was made, so there is nothing to keep a record of.
"""
from __future__ import annotations

import copy

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import engine, schema
from .models import BlueprintDeployment

OBJECT_TYPE = "blueprints.blueprintdeployment"


def is_staged(pc) -> bool:
    return getattr(pc, "object_type", "") == OBJECT_TYPE


def _title(blueprint, site) -> str:
    return f"Deploy {blueprint.name} at {site.name}"[:120]


def stage(request, tenant, blueprint, site, location, values, token, meta: dict,
          overrides=None, adopt=None):
    """Record a reviewed deploy as a planned change. ``meta``: the planned
    change's validated ``task``, ``title``, ``planned_for``, ``responsible``,
    ``note``. ``overrides`` and ``adopt`` are the review's choices, kept for
    the apply. Raises :class:`engine.Conflict` when the review moved."""
    from auth_api import rbac
    from planning import access
    from planning.models import PlannedChange, PlannedChangeKind

    if not rbac.has_action(request.user, tenant, "plannedchange", "add"):
        raise PermissionDenied("You don't have permission to plan changes.")
    access.check_site(request.user, tenant, site.pk, "add")
    # The review, as Deploy would run it: the gate, every add, the token.
    overrides, adopt = engine._clean_choices(overrides, adopt)
    plan = engine.run(request, tenant, blueprint, site, location, values,
                      overrides=overrides, adopt=adopt)
    if not plan.ok or not token or token != plan.token:
        raise engine.Conflict(engine._conflict_reason(token, plan.token), plan)
    checked, _ = schema.check_values(blueprint.parameters or [], values)
    with transaction.atomic():
        dep = BlueprintDeployment.objects.create(
            tenant=tenant, blueprint=blueprint, blueprint_name=blueprint.name,
            blueprint_version=blueprint.version, body=blueprint.body, site=site,
            location=location, values=checked, summary={**plan.summary, "parts": plan.parts},
            overrides=overrides, adopt=adopt, includes=plan.includes,
            created_by=request.user, state=BlueprintDeployment.PLANNED,
        )
        pc = PlannedChange.objects.create(
            tenant=tenant, kind=PlannedChangeKind.CREATE, object_type=OBJECT_TYPE,
            object_id=dep.pk, object_site_id=site.pk,
            task=meta.get("task"), title=meta.get("title") or _title(blueprint, site),
            planned_for=meta.get("planned_for"),
            responsible=meta.get("responsible", request.user),
            note=meta.get("note") or "",
            payload={"blueprint": str(blueprint.pk), "version": blueprint.version},
            display=[{
                "field": "blueprint", "label": "Deploy",
                "from": "",
                "to": f"{blueprint.name} v{blueprint.version} at {site.name}: "
                      f"{schema.summary_text(plan.summary)}",
            }],
            created_by=request.user,
        )
    return dep, pc


def _is_upgrade(pc) -> bool:
    return getattr(pc, "kind", "") == "upgrade"


def planned_change_of(deployment):
    from planning.models import PlannedChange

    return (PlannedChange.objects.filter(object_type=OBJECT_TYPE, object_id=deployment.pk)
            .exclude(kind="upgrade").order_by("-created_at").first())


def _blueprint_as_planned(dep):
    """The blueprint row with the body and version that were staged: what
    was reviewed is what is made."""
    if dep.blueprint is None:
        raise ValidationError(
            "The blueprint was deleted after this was planned. Cancel the change.")
    bp = copy.copy(dep.blueprint)
    bp.body = dep.body
    bp.version = dep.blueprint_version
    return bp


def apply_problem(pc, request) -> str:
    """Why applying would be refused, or "" (the apply-many preview)."""
    from api.views import _get_active_tenant
    from planning.models import PlannedChangeState

    if _is_upgrade(pc):
        from . import upgrade

        return upgrade.apply_problem(pc, request)
    if pc.state != PlannedChangeState.PLANNED:
        return "No longer open."
    dep = BlueprintDeployment.objects.filter(pk=pc.object_id, tenant_id=pc.tenant_id).first()
    if dep is None or dep.state != BlueprintDeployment.PLANNED:
        return "No longer open."
    tenant = _get_active_tenant(request)
    try:
        from planning import access

        access.check_site(request.user, tenant, pc.object_site_id, "change")
        bp = _blueprint_as_planned(dep)
        plan = engine.run(request, tenant, bp, dep.site, dep.location, dep.values,
                          overrides=dep.overrides, adopt=dep.adopt, includes=dep.includes)
    except (ValidationError, PermissionDenied) as exc:
        return _first(exc.detail)
    if not plan.ok:
        return _plan_problem(plan)
    return ""


def apply_staged(pc, request):
    """Make the objects now. Every check of Deploy runs again, for the
    person applying; anything that fails leaves nothing behind."""
    from api.views import _get_active_tenant
    from planning.models import PlannedChangeState, TaskLink
    from planning.planned_changes import _journal

    if _is_upgrade(pc):
        # A staged upgrade of an applied deployment (blueprints.upgrade).
        from . import upgrade

        return upgrade.apply_staged(pc, request)
    tenant = _get_active_tenant(request)
    if tenant is None or pc.tenant_id != tenant.pk:
        raise PermissionDenied("This change is not in the active tenant.")
    with transaction.atomic():
        dep = (BlueprintDeployment.objects.select_for_update()
               .filter(pk=pc.object_id, tenant=tenant).first())
        if dep is None or dep.state != BlueprintDeployment.PLANNED:
            raise ValidationError("This deployment is no longer planned.")
        bp = _blueprint_as_planned(dep)
        plan = engine.run(request, tenant, bp, dep.site, dep.location, dep.values,
                          overrides=dep.overrides, adopt=dep.adopt, includes=dep.includes)
        if not plan.ok:
            raise ValidationError(_plan_problem(plan))
        try:
            engine.run(request, tenant, bp, dep.site, dep.location, dep.values,
                       commit=True, token=plan.token, overrides=dep.overrides,
                       adopt=dep.adopt, deployment=dep, includes=dep.includes)
        except engine.Conflict as conflict:
            raise ValidationError(_plan_problem(conflict.plan) or conflict.reason) from None
        dep.refresh_from_db()
        dep.state = BlueprintDeployment.APPLIED
        dep.save(update_fields=["state", "updated_at"])
        pc.created_object_id = dep.pk
        pc.state = PlannedChangeState.APPLIED
        pc.applied_at = timezone.now()
        pc.applied_by = request.user if request.user.is_authenticated else None
        pc.save(update_fields=["created_object_id", "state", "applied_at", "applied_by",
                               "updated_at"])
        if pc.task_id is not None:
            TaskLink.objects.get_or_create(
                task=pc.task, object_type=OBJECT_TYPE, object_id=dep.pk,
                defaults={"tenant": pc.tenant, "object_site_id": dep.site_id},
            )
        _journal(pc, request, dep, created=True)
    return pc


def _plan_problem(plan) -> str:
    if plan.value_errors:
        k, v = next(iter(plan.value_errors.items()))
        return f"{k}: {v}"
    if plan.errors:
        return plan.errors[0]["message"]
    for o in plan.objects:
        if o.get("errors"):
            return f"{o['name']}: {o['errors'][0]}"
    return ""


def _first(detail) -> str:
    if isinstance(detail, dict):
        detail = next(iter(detail.values()), "")
    if isinstance(detail, list):
        detail = detail[0] if detail else ""
    return str(detail)


# ── A cancelled or deleted planned change takes its planned deployment ─

def _drop_planned(sender, instance, **kwargs):
    if not is_staged(instance) or instance.object_id is None:
        return
    if kwargs.get("signal") is post_save and instance.state != "cancelled":
        return
    BlueprintDeployment.objects.filter(
        pk=instance.object_id, tenant_id=instance.tenant_id,
        state=BlueprintDeployment.PLANNED).delete()


def connect():
    from planning.models import PlannedChange

    post_save.connect(_drop_planned, sender=PlannedChange,
                      dispatch_uid="blueprints-staged-cancel")
    post_delete.connect(_drop_planned, sender=PlannedChange,
                        dispatch_uid="blueprints-staged-delete")


__all__ = ["OBJECT_TYPE", "apply_problem", "apply_staged", "is_staged", "stage"]
