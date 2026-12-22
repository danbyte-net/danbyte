"""Planned-change services: resolve a target, stage a change set, apply it.

Kept out of the viewset because three surfaces need the same logic - the
serializer (to compute ``stale``), create (to diff and snapshot) and apply (to
re-validate and write).

Applying writes through the **target's own viewset** (:mod:`api.object_writes`),
never ``setattr`` and never the bare serializer. The serializer holds the
cross-field rules (a device must fit its rack) and the tenant and site fences;
the viewset adds what a save does besides: a new device gets the ports of its
type, a prefix its gateway, a stack member its port names.
"""
from __future__ import annotations

from django.apps import apps
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.object_writes import CREATE, UPDATE, write
from audit.context import cause
from compliance import whatif
from core.trial import KeptLocal, inside_only

from .diffing import (
    _display_of,
    current_write_value,
    json_safe,
    stale_keys,
    validate_payload,
)
from .models import PlannedChangeKind, PlannedChangeState


class StaleValue(Exception):
    """The live object moved since the plan was written.

    Carries what changed so the caller can offer "it's X now - apply anyway?"
    rather than a bare validation error.
    """

    def __init__(self, keys, live_display):
        super().__init__("The object changed since this was planned.")
        self.keys = keys
        self.live_display = live_display


ACCESS_NOT_PLANNED = "Users, groups and permissions are changed directly, not planned."


def is_access_type(object_type: str) -> bool:
    """Users, groups and permissions (``object_types.ACCESS_TYPES``).

    They are never planned: applying writes through the target's serializer,
    and for these that skips the deployment-admin gate their own endpoints
    enforce - and staging needs no right on the target, so an Operator could
    queue "make me an administrator" for an admin to click Apply.
    """
    from auth_api.object_types import WILDCARD_EXCLUDED

    return (object_type or "").rsplit(".", 1)[-1].lower() in WILDCARD_EXCLUDED


def model_for_label(object_type: str):
    try:
        return apps.get_model(object_type)
    except (LookupError, ValueError):
        return None


def resolve_target(pc):
    """The live target row, or None when the label doesn't resolve, the row is
    gone, or this is a create. Deliberately unscoped - callers gate with
    ``_can_act_on_object``."""
    if pc.kind == PlannedChangeKind.CREATE or pc.object_id is None:
        return None
    model = model_for_label(pc.object_type)
    if model is None:
        return None
    return model._default_manager.filter(pk=pc.object_id).first()


def lock_target(model, pk):
    """The live row of ``pk`` locked until the transaction ends, or None: what
    was checked is what is written, whoever saves the object meanwhile."""
    return model._base_manager.select_for_update(of=("self",)).filter(pk=pk).first()


def is_stale(pc) -> bool:
    """Computed, never stored: a column would need a writer, and the only honest
    writer is a hook on every save of every audited model. Apply re-checks this
    synchronously and refuses with a 409, which is stronger than a flag that can
    go out of date."""
    if pc.state != PlannedChangeState.PLANNED:
        return False
    if pc.kind != PlannedChangeKind.UPDATE:
        return False  # nothing to be stale against
    obj = resolve_target(pc)
    if obj is None:
        return False
    return bool(stale_keys(obj, pc.before))


def probe(pc, request, *, force=False, rules=None):
    """What the compliance rules would say after applying ``pc``: applied for
    real, looked at, and undone (compliance.whatif). None without rules, or
    for a staged blueprint, whose objects are its own. Call it inside a
    transaction."""
    rules = whatif.rules_for(pc.tenant) if rules is None else rules
    model = model_for_label(pc.object_type)
    if not rules or model is None or pc.object_type == "blueprints.blueprintdeployment":
        return None
    watch = whatif.Watch(pc.tenant, rules)
    new = set()
    try:
        with inside_only(), transaction.atomic():
            if pc.kind != PlannedChangeKind.CREATE:
                watch.starts([(pc.object_type, pc.object_id)], ())
            _write_planned(pc, request, force=force)
            if pc.kind == PlannedChangeKind.CREATE:
                new.add(str(pc.object_id))
            watch.wrote([(pc.object_type, pc.object_id)])
            raise _Undo
    except _Undo:
        pass
    except KeptLocal:
        return None  # it would reach a server; no rule is about what lives there
    finally:
        pc.refresh_from_db()
    return watch.compare(watch.live()), new


class _Undo(Exception):
    pass


@transaction.atomic
def apply_change(pc, request, *, force=False, check=False, past_rule=""):
    """Write the planned change into Danbyte's record and mark the plan applied.

    Every check fails closed. Raises ``ValidationError``/``PermissionDenied``, or
    ``StaleValue`` when the premise has changed and ``force`` is not set.

    A compliance rule set to block that would newly fail raises
    ``whatif.Blocked``, unless ``past_rule`` gives a reason and the caller holds
    ``override_block``. With ``check``, any rule that would newly fail raises
    ``whatif.WouldFail`` first, so a person can decide.

    This updates *Danbyte's* record only - pushing the change to hardware is the
    separate automation/deploy path.
    """
    # The row's state as it is now, held: a second click on Apply waits here
    # and then finds the change applied.
    pc.state = (
        type(pc)._base_manager.select_for_update().filter(pk=pc.pk)
        .values_list("state", flat=True).first() or PlannedChangeState.CANCELLED
    )
    if pc.state != PlannedChangeState.PLANNED:
        raise ValidationError(
            "This change was already applied."
            if pc.state == PlannedChangeState.APPLIED
            else "This change was cancelled."
        )
    # Also refuses a row staged before planning turned these types away.
    if is_access_type(pc.object_type):
        raise ValidationError(ACCESS_NOT_PLANNED)
    if pc.object_type == "blueprints.blueprintdeployment":
        # A staged blueprint deployment: the blueprint run makes its objects
        # (blueprints.staging), with Deploy's own checks.
        from blueprints import staging

        return staging.apply_staged(pc, request)
    past, rules = _ask_rules(pc, request, force, check, str(past_rule or "").strip()[:500])
    if not past:
        return _write_planned(pc, request, force=force)
    with cause(f"Planned change {pc.label}, past a rule that blocks it: {past}"):
        done = _write_planned(pc, request, force=force, past=past)
    from .notifications import enqueue, send_past_rule

    args = (str(pc.pk), request.user.pk, rules, past)
    transaction.on_commit(lambda: enqueue(send_past_rule, *args))
    return done


def _write_planned(pc, request, *, force=False, past=""):
    if pc.kind == PlannedChangeKind.CREATE:
        return _apply_create(pc, request, past=past)
    return _apply_update(pc, request, force=force, past=past)


def _ask_rules(pc, request, force, check, reason) -> tuple[str, list]:
    """The reason to go past blocking rules and those (``[id, name]``), "" and
    none when none is in the way."""
    rules = whatif.rules_for(pc.tenant, blocking=not check)
    got = probe(pc, request, force=force, rules=rules) if rules else None
    if got is None:
        return "", []
    found, new = got
    if whatif.blocking(found):
        if not reason:
            raise whatif.Blocked(found, new)
        if not whatif.may_override(request.user, pc.tenant):
            raise PermissionDenied(
                "You need the right to put a change live past a blocking rule.")
        return reason, [list(r) for r in dict.fromkeys(
            (e["rule_id"], e["rule"]) for e in whatif.blocking(found))]
    if check and found["failing"]:
        raise whatif.WouldFail(found, new)
    return "", []


def _target_gate(request, pc, action):
    from audit.api import _can_act_on_object

    if not _can_act_on_object(request, pc.object_type, str(pc.object_id), action):
        raise PermissionDenied(
            f"You do not have permission to {action} this "
            f"{pc.object_type.split('.')[-1]}."
        )


def _apply_update(pc, request, *, force=False, past=""):
    from audit.api import _can_act_on_object, _object_site_id

    # The TARGET's change permission, row- and site-scoped. Holding rights on
    # the task is not permission to rewrite a device.
    _target_gate(request, pc, "change")

    model = model_for_label(pc.object_type)
    obj = lock_target(model, pc.object_id)
    if obj is None:
        raise ValidationError("The target object no longer exists.")

    drifted = stale_keys(obj, pc.before)
    overwritten = {k: current_write_value(obj, k) for k in drifted}
    if drifted and not force:
        raise StaleValue(
            drifted,
            {
                k: _display_of(model, k, v) for k, v in overwritten.items()
            },
        )

    with transaction.atomic():
        obj = write(pc.tenant, request.user, model, UPDATE,
                    data=pc.payload, pk=obj.pk, outer=request)

        # Re-check AFTER the write: a plan that sets site_id could otherwise
        # push the object out of the applier's own scope. Raising here rolls the
        # write back with it.
        if not _can_act_on_object(
            request, pc.object_type, str(pc.object_id), "change"
        ):
            raise PermissionDenied(
                "This change would move the object outside your permission scope."
            )

        if force and drifted:
            # Record what was actually overwritten, not the stale premise.
            pc.before = {**pc.before, **json_safe(overwritten)}
        _finish(pc, request, _object_site_id(pc.object_type, str(pc.object_id)))
        _journal(pc, request, obj, past=past)
    return pc


def _apply_create(pc, request, *, past=""):
    """Create the planned object. Gated on **add**, not change - making a new
    interface is not the same right as editing an existing one."""
    from audit.api import _can_act_on_object, _object_site_id
    from auth_api import rbac

    from .models import TaskLink

    model = model_for_label(pc.object_type)
    if model is None:
        raise ValidationError({"object_type": "Unknown object type."})
    slug = model._meta.model_name
    if not rbac.has_action(request.user, pc.tenant, slug, "add"):
        raise PermissionDenied(f"You do not have permission to add a {slug}.")

    with transaction.atomic():
        obj = write(pc.tenant, request.user, model, CREATE,
                    data=pc.payload, outer=request)
        # Re-check the saved row, as a create through its API does: the
        # add grant's sites must reach where it landed (a cable: every
        # end). Raising here rolls the create back.
        if not _can_act_on_object(request, pc.object_type, str(obj.pk), "add"):
            raise PermissionDenied(
                f"This {slug} would be outside your permission scope."
            )

        pc.created_object_id = obj.pk
        pc.object_id = obj.pk
        site_id = _object_site_id(pc.object_type, str(obj.pk))
        _finish(pc, request, site_id)
        # The task now touches a real object - say so in Linked objects.
        if pc.task_id is not None:
            TaskLink.objects.get_or_create(
                task=pc.task, object_type=pc.object_type, object_id=obj.pk,
                defaults={"tenant": pc.tenant, "object_site_id": site_id},
            )
        _journal(pc, request, obj, created=True, past=past)
    return pc


def _save_scoped(ser, model, tenant):
    """Save a new object, stamping the tenant when the model carries one (most
    do; components inherit it through their device)."""
    if any(f.name == "tenant" for f in model._meta.fields):
        return ser.save(tenant=tenant)
    return ser.save()


def _finish(pc, request, site_id):
    pc.object_site_id = site_id
    pc.state = PlannedChangeState.APPLIED
    pc.applied_at = timezone.now()
    pc.applied_by = request.user if request.user.is_authenticated else None
    pc.save(update_fields=[
        "before", "object_id", "created_object_id", "object_site_id", "state",
        "applied_at", "applied_by", "updated_at",
    ])


def _journal(pc, request, obj, *, created=False, past=""):
    """Leave a note on the TARGET saying why it changed.

    The change-log entry is automatic (audited model + a normal save), but it
    can't know the change came from a task. This is the bit that makes the
    object's own history explain itself.
    """
    from audit.models import JournalEntry, JournalKind

    lines = [
        f"{d.get('label') or d['field']}: "
        f"{d.get('from') or '-'} → {d.get('to') or '-'}"
        for d in (pc.display or [])
    ]
    if pc.task_id is not None:
        what = "Created from" if created else "Applied planned change from"
        body = f"{what} task «{pc.task.title}»"
    else:
        what = "Created by" if created else "Applied"
        body = f"{what} planned change «{pc.label}»"
    if lines:
        body += ": " + "; ".join(lines)
    if past:
        body += f". Past a rule that blocks it: {past}"
    user = request.user if request.user.is_authenticated else None
    JournalEntry.objects.create(
        tenant=pc.tenant,
        object_type=pc.object_type,
        object_id=str(obj.pk),
        object_site_id=pc.object_site_id,
        created_by=user,
        author_name=getattr(user, "username", "") or "",
        kind=JournalKind.INFO,
        comments=body,
    )


__all__ = [
    "ACCESS_NOT_PLANNED",
    "StaleValue",
    "apply_change",
    "is_access_type",
    "is_stale",
    "model_for_label",
    "probe",
    "resolve_target",
    "validate_payload",
]
