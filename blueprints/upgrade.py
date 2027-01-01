"""Upgrade a deployment to a newer version of its blueprint
(docs/features/blueprints.md#upgrading-a-deployment).

Review, then apply, like a deploy. The deployment's own body is rendered
again with its values (its includes replayed as stored), and the target
version is rendered with the same values plus any new parameter (its
includes found now). Each new step is matched to an object the deployment
recorded: by ``ref`` (which carries its include path) first, then by kind
and rendered name, then by position as the last resort. Each row is:

* **new** - made through its create API, with picks and the adopt offer,
  as a deploy makes it;
* **changed** - the fields the blueprint now renders differently, written
  through the object's own viewset (``change`` on it);
* **conflict** - such a field that was also edited by hand after the last
  apply (it differs from the old render too): the hand edit is kept unless
  the row is ticked to overwrite;
* **gone** - recorded, but no longer in the blueprint: kept unless ticked,
  and then deleted only by Remove's rules (made by it, unchanged, holding
  nothing that stays), in Remove's order;
* **same** - nothing to do.

All or nothing, in one transaction, with the conflict token of a deploy:
what the review read, then what the run picked, adopted, wrote and removed.
Every entry in the change log reads *Upgraded deployment #12 to v5*. The
deployment moves to the new version, body, values and includes; a
:class:`~blueprints.models.BlueprintDeploymentRevision` keeps the old ones.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from types import SimpleNamespace

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from core import trial

from . import drift, engine, floor, schema, teardown
from . import includes as including
from . import lookup as existing
from . import parts as partlist
from .models import (
    Blueprint,
    BlueprintDeployment,
    BlueprintDeploymentObject,
    BlueprintDeploymentRevision,
    BlueprintVersion,
)

NEW, CHANGED, CONFLICT, GONE, SAME = "new", "changed", "conflict", "gone", "same"
STATES = (NEW, CHANGED, CONFLICT, GONE, SAME)

#: Ref fields an upgrade can point elsewhere on an object it already has,
#: by the key of the create body.
_REF_WRITES = {("device", "rack"): "rack_id", ("prefix", "vlan"): "vlan_id",
               ("ip", "prefix"): "prefix_id", ("tray", "floor_plan"): "floor_plan_id"}

#: The most row keys a request may tick.
MAX_TICKS = 1000


class Conflict(engine.Conflict):
    """Something changed since the review; carries the fresh one."""


class _Rollback(Exception):
    pass


@dataclass
class UpgradeResult:
    ok: bool
    token: str = ""
    problem: str = ""
    errors: list = field(default_factory=list)
    value_errors: dict = field(default_factory=dict)
    from_version: int = 0
    to_version: int = 0
    #: The parameters to ask for: the new ones, and any whose kept value
    #: the new version refuses. ``values`` prefills them.
    parameters: list = field(default_factory=list)
    values: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)
    #: Existing objects the new rows use or change.
    others: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    summary: dict = field(default_factory=dict)
    parts: dict = field(default_factory=lambda: {k: [] for k in partlist.EMPTY})
    checks: list = field(default_factory=list)
    includes: dict = field(default_factory=dict)
    deployment: BlueprintDeployment | None = None
    #: The values as checked, kept by a staged upgrade.
    checked: dict = field(default_factory=dict, repr=False)
    #: What the review plans to write, overwrite and remove, and the stamp of
    #: each object it overwrites: a staged upgrade applies only this.
    planned: str = field(default="", repr=False)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "token": self.token,
            "problem": self.problem,
            "errors": self.errors,
            "value_errors": self.value_errors,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "parameters": self.parameters,
            "values": self.values,
            "rows": self.rows,
            "others": self.others,
            "counts": self.counts,
            "summary": self.summary,
            "summary_text": schema.summary_text(self.summary),
            "parts": self.parts,
            "checks": self.checks,
            "includes": including.public_groups(self.includes),
        }


# ── What there is to upgrade to ──────────────────────────────────────────

def target_of(deployment: BlueprintDeployment, version: int | None = None) -> Blueprint:
    """The blueprint as the version to upgrade to: its current one, or a
    saved version from the deployment's own up."""
    bp = deployment.blueprint
    if bp is None:
        raise ValidationError({"detail": "The blueprint was deleted; there is nothing to "
                                         "upgrade to."})
    out = copy.copy(bp)
    if version is None or version == bp.version:
        return out
    if version < deployment.blueprint_version:
        raise ValidationError({"version": f"Pick v{deployment.blueprint_version} or newer."})
    kept = BlueprintVersion.objects.filter(blueprint=bp, version=version).first()
    if kept is None:
        raise ValidationError({"version": f"{bp.name} has no v{version}."})
    out.body = kept.body
    out.version = kept.version
    return out


def available(request, tenant, deployment) -> dict | None:
    """``{to, behind, includes}`` when the blueprint, or a blueprint it
    includes without a pinned version, has a newer version than the one
    deployed; else None. Only included blueprints the caller may view count."""
    bp = deployment.blueprint
    if deployment.state != BlueprintDeployment.APPLIED or bp is None:
        return None
    behind = []
    rows = (deployment.includes or {}).get("blueprints") if isinstance(
        deployment.includes, dict) else None
    if rows:
        live = including.Live(request, tenant)
        for row in rows:
            if not isinstance(row, dict) or row.get("requested") is not None:
                continue
            child = live.find(str(row.get("slug") or ""))
            if child is not None and str(child.pk) == row.get("id") and \
                    child.version > int(row.get("version") or 0):
                behind.append({"slug": child.slug, "name": child.name,
                               "from": int(row.get("version") or 0), "to": child.version})
    if bp.version <= deployment.blueprint_version and not behind:
        return None
    return {"to": bp.version, "behind": max(0, bp.version - deployment.blueprint_version),
            "includes": behind}


def check_gate(request, tenant, deployment, target) -> None:
    """Who may upgrade: whoever may deploy the blueprint at the site."""
    if deployment.tenant_id != tenant.pk:
        raise PermissionDenied("This deployment is not in the active tenant.")
    engine.check_gate(request, tenant, target, deployment.site, deployment.location)


def _state_problem(deployment) -> str:
    if deployment.state == BlueprintDeployment.PLANNED:
        return "This deployment is planned; nothing was made yet."
    if deployment.state == BlueprintDeployment.REMOVED:
        return "This deployment was removed."
    return ""


def _keys(raw) -> set[str]:
    if not isinstance(raw, (list, tuple, set)):
        return set()
    return {str(k)[:64] for k in list(raw)[:MAX_TICKS] if isinstance(k, str)}


# ── Matching old to new ──────────────────────────────────────────────────

@dataclass
class _Entry:
    """One object the deployment recorded, with the step it was made from."""

    item: BlueprintDeploymentObject
    obj: object | None
    step: schema.Step | None
    path: str

    @property
    def kind(self) -> str:
        return self.item.kind

    @property
    def ref(self) -> str:
        return self.item.ref


def _net(text) -> str:
    import ipaddress

    try:
        return str(ipaddress.ip_network(str(text), strict=False))
    except ValueError:
        return str(text)


def _host(text) -> str:
    import ipaddress

    try:
        return str(ipaddress.ip_interface(str(text)).ip)
    except ValueError:
        return str(text)


def _dev(v) -> str:
    if isinstance(v, dict):
        return f"existing:{v.get('device') or v.get('existing')}"
    return str(v or "")


def name_key(step: schema.Step) -> tuple | None:
    """``(kind, include path, rendered name)``, or None when the step has
    no name to know it by (a picked prefix, an unnamed VLAN)."""
    f = step.fields
    k = step.kind
    if k in ("rack", "device", "floor_plan"):
        n = f.get("name")
    elif k == "tile":
        n = f"{_dev(f['rack'])} {_dev(f['floor_plan'])}"
    elif k == "tray":
        n = f"{f['name']} {_dev(f['floor_plan'])}"
    elif k == "interface":
        n = f"{_dev(f.get('device'))} {f.get('name')}" if f.get("name") else None
    elif k == "vlan":
        n = f.get("vid") if f.get("vid") is not None else f.get("name")
    elif k == "prefix":
        n = _net(f["prefix"]) if f.get("prefix") else None
    elif k == "ip":
        n = _host(f["address"]) if f.get("address") else None
    elif k == "cable":
        a, b = f.get("a") or {}, f.get("b") or {}
        n = (f"{_dev(a)}:{a.get('port')}-{_dev(b)}:{b.get('port')}"
             if a and b else f.get("label"))
    else:
        n = None
    if n in (None, ""):
        return None
    return (k, schema.path_of(step), str(n))


def _entry_key(e: _Entry) -> tuple | None:
    if e.step is not None:
        return name_key(e.step)
    # Not rendered any more (the old body fails): a rack or device by the
    # name it was made with.
    if e.kind in ("rack", "device") and e.item.name:
        return (e.kind, e.path, e.item.name)
    return None


def match(steps, entries) -> dict[int, tuple[_Entry, str]]:
    """``{new step index: (entry, how)}``; ``how`` is ``ref``, ``name`` or
    ``position``. A name matches only when it is unique on both sides."""
    pairs: dict[int, tuple[_Entry, str]] = {}
    used: set[int] = set()
    by_ref: dict[tuple, list[_Entry]] = {}
    for e in entries:
        if e.ref:
            by_ref.setdefault((e.kind, e.ref), []).append(e)
    for i, s in enumerate(steps):
        if not s.ref:
            continue
        found = [e for e in by_ref.get((s.kind, s.ref), []) if id(e) not in used]
        if len(found) == 1:
            pairs[i] = (found[0], "ref")
            used.add(id(found[0]))

    def rest_new():
        return [(i, s) for i, s in enumerate(steps) if i not in pairs]

    def rest_old():
        return [e for e in entries if id(e) not in used]

    new_keys = Counter(name_key(s) for _, s in rest_new())
    old_keys = Counter(_entry_key(e) for e in rest_old())
    by_key = {_entry_key(e): e for e in rest_old()}
    for i, s in rest_new():
        k = name_key(s)
        if k is None or new_keys[k] != 1 or old_keys[k] != 1:
            continue
        e = by_key[k]
        pairs[i] = (e, "name")
        used.add(id(e))

    # By position only what the old body still renders at that position
    # (never a kept leftover parked past the end), made by the deployment,
    # without a ref on either side, in the same include.
    by_pos = {e.item.position: e for e in rest_old()
              if e.step is not None and e.item.role == BlueprintDeploymentObject.CREATED}
    for i, s in rest_new():
        e = by_pos.get(i)
        if e is None or e.kind != s.kind or e.ref or s.ref or \
                schema.path_of(e.step) != schema.path_of(s):
            continue
        pairs[i] = (e, "position")
        used.add(id(e))
    return pairs


# ── Writing a changed object ─────────────────────────────────────────────

def writable(kind: str, fname: str) -> bool:
    ftype = schema.KINDS[kind].get(fname, "")
    return (fname in engine._PLAIN[kind] or ftype.startswith("catalog:")
            or (kind, fname) in _REF_WRITES
            # Written by _floor_body.
            or kind == "tile" or (kind, fname) == ("cable", "floor_plan"))


def _floor_body(step, fields, obj, body, ref) -> None:
    """The rest of the body of a tile, a tray or a routed cable. ``ref``
    finds the object a field of the step names, or None."""
    f = step.fields
    if step.kind == "cable":
        if "floor_plan" in fields:
            body["route_on"] = ref("floor_plan")
        return
    plan = ref("floor_plan") if "floor_plan" in fields else obj.floor_plan
    if plan is None:
        return
    if step.kind == "tray":
        if {"points", "floor_plan"} & set(fields):
            floor.check_points(plan, body.get("points", obj.points))
        if "tray_type" in fields:
            from api import tray_types

            # The new type fills in the rest: not over what the blueprint
            # says, nor over what was changed by hand.
            hand = tray_types.by_hand(obj)
            for name in tray_types.FIELDS:
                if f.get(name) is not None or name in hand:
                    body.setdefault(name, getattr(obj, name))
        return
    rack = ref("rack") if "rack" in fields else obj.rack
    if rack is None:
        return
    to = floor.tile_body(
        plan, rack, *(f[n] if n in fields else getattr(obj, n) for n in ("x", "y")),
        floor.FACES[f["faces"]] if "faces" in fields else obj.orientation)
    if {"rack", "faces"} & set(fields):
        body.update(to)
    else:
        body.update(x=to["x"], y=to["y"])
    if "floor_plan" in fields:
        body["floor_plan_id"] = str(plan.pk)
    if "rack" in fields:
        body.update(link_kind="rack", link_id=str(rack.pk))


def _write_body(step, fields, made, lookup, obj) -> dict:
    """The PATCH body for ``fields`` of ``step`` on ``obj``, keyed like a
    create body."""
    kind = step.kind
    body: dict = {}
    errors: dict = {}

    def ref(fname):
        v = step.fields[fname]
        if isinstance(v, dict):
            found, msg = existing.find(lookup, schema.KINDS[kind][fname][4:], v["existing"])
        else:
            found = made.get(v)
            msg = None if found is not None else f"{v} was not made (see its error)."
        if msg:
            errors[fname] = msg
        return found

    for fname in fields:
        v = step.fields.get(fname)
        ftype = schema.KINDS[kind][fname]
        if fname in engine._PLAIN[kind]:
            body[engine._PLAIN[kind][fname]] = v
        elif ftype.startswith("catalog:"):
            row, msg = lookup.catalog(ftype[8:], v)
            if msg:
                errors[fname] = msg
            else:
                body[engine._CATALOG_IDS[fname]] = str(row.pk)
        elif (kind, fname) in _REF_WRITES:
            to = ref(fname)
            if to is None:
                continue
            body[_REF_WRITES[(kind, fname)]] = str(to.pk)
            if kind == "device" and fname == "rack" and to.location_id:
                body["location_id"] = str(to.location_id)
    if kind in ("tile", "tray", "cable"):
        _floor_body(step, fields, obj, body, ref)
    if errors:
        raise ValidationError(errors)
    return body


def _update(request, kind, obj, data):
    """Change through the type's viewset, as ``PATCH /api/<type>/<id>/``."""
    vs = engine._viewset_for(kind)()
    vs.request = request
    vs.args = ()
    vs.kwargs = {"pk": str(obj.pk)}
    vs.format_kwarg = None
    vs.action = "partial_update"
    vs.headers = {}
    try:
        vs.check_permissions(request)
        target = vs.get_object()
    except (PermissionDenied, Http404):
        raise PermissionDenied(
            f"You don't have permission to change {engine._name_of(kind, obj)}.") from None
    plan = data.pop("route_on", None)
    ser = vs.get_serializer(target, data=data, partial=True)
    ser.is_valid(raise_exception=True)
    vs.perform_update(ser)
    vs._assert_write_in_site_scope(Response({"id": target.pk}), "change")
    if plan is not None:
        floor.route(plan, ser.instance)
    return ser.instance


def item_baseline(item, baseline):
    """When "edited since" counts from for one object: the deployment's
    baseline, or a later upgrade that left it in step with the blueprint."""
    synced = getattr(item, "synced_at", None)
    return max(baseline, synced) if synced else baseline


def edited_since(e, baseline) -> bool:
    stamp = getattr(e.obj, "updated_at", None)
    return bool(stamp and stamp > item_baseline(e.item, baseline))


def _rendered(v) -> str:
    return json.dumps(v, sort_keys=True, default=str)


# ── The run ──────────────────────────────────────────────────────────────

def _cause(deployment, target) -> str:
    n = f" #{deployment.numid}" if deployment.numid else ""
    return f"Upgraded deployment{n} to v{target.version}"[:255]


def _token(deployment, target, values, lookup, choices) -> str:
    return engine._hash({
        "deployment": str(deployment.pk),
        "from": deployment.blueprint_version,
        "from_body": hashlib.sha256(deployment.body.encode()).hexdigest(),
        "to": target.version,
        "body": hashlib.sha256((target.body or "").encode()).hexdigest(),
        "values": values,
        "choices": choices,
        "items": sorted(str(pk) for pk in deployment.items.values_list("pk", flat=True)),
        "read": sorted([list(k) + [v] for k, v in lookup.read.items()]),
    }, engine._READ)


def _outcome(state, rows) -> str:
    return engine._hash({
        "picks": {k: v["value"] for k, v in state.picks.items()},
        "adopted": sorted(state.adopted),
        "rows": [[r["key"], r["state"], sorted(f["field"] for f in r.get("fields", [])),
                  bool(r.get("overwrite")), bool(r.get("remove"))] for r in rows],
    }, 40 - engine._READ)


def _planned(rows, stamps) -> str:
    """A person-independent print of what a review writes: each row's state,
    fields, conflicts and choices, and the stamp of each object it would
    overwrite, so a hand edit made after staging is never overwritten."""
    return hashlib.sha256(json.dumps([
        [r["key"], r["state"], sorted(f["field"] for f in r.get("fields", [])),
         sorted(f["field"] for f in r.get("conflicts", [])), bool(r.get("overwrite")),
         bool(r.get("remove")), stamps.get(r["key"], "")] for r in rows
    ], default=str).encode()).hexdigest()


class _Stale(Exception):
    pass


def _held(deployment, items) -> tuple:
    return (deployment.state, deployment.blueprint_version, deployment.body,
            json.dumps(deployment.values, sort_keys=True, default=str),
            json.dumps(deployment.includes, sort_keys=True, default=str),
            sorted(str(it.pk) for it in items))


def run(*args, commit=False, **kwargs) -> UpgradeResult:
    """:func:`_run`; a review starts over when it was in somebody's way."""
    if commit:
        return _run(*args, commit=True, **kwargs)
    return trial.again(lambda: _run(*args, **kwargs), seconds=engine.PATIENCE)


def _run(request, tenant, deployment: BlueprintDeployment, target: Blueprint, raw_values=None,
        *, overrides=None, adopt=None, overwrite=(), remove=(), commit=False,
        token: str | None = None, includes=None) -> UpgradeResult:
    """Review (``commit=False``) or apply an upgrade to ``target`` (see
    :func:`target_of`). ``raw_values``: settings given now, over the ones
    kept. ``overwrite``: keys of conflict rows whose hand edit is
    overwritten; ``remove``: keys of gone rows to delete. ``includes``: a
    stored include record to replay (a staged upgrade); None finds them now.
    Apply raises :class:`Conflict` when anything moved since the review."""
    check_gate(request, tenant, deployment, target)
    problem = _state_problem(deployment)
    if problem:
        if commit:
            raise ValidationError({"detail": problem})
        return UpgradeResult(ok=False, problem=problem,
                             from_version=deployment.blueprint_version,
                             to_version=target.version)
    overrides, adopt = engine._clean_choices(overrides, adopt)
    overwrite, remove = _keys(overwrite), _keys(remove)
    raw_values = raw_values if isinstance(raw_values, dict) else {}

    def again():
        return run(request, tenant, deployment, target, raw_values, overrides=overrides,
                   adopt=adopt, overwrite=overwrite, remove=remove, includes=includes)

    site, location = deployment.site, deployment.location
    # The settings: the ones kept, any given now; only the new version's.
    try:
        doc = schema.load(target.body)
        params, _ = schema.normalise_parameters(doc["parameters"])
    except schema.BlueprintError:
        params = []
    names = {p["name"] for p in params}
    kept = deployment.values or {}
    values_in = {k: v for k, v in kept.items() if k in names}
    values_in.update({k: v for k, v in raw_values.items() if k in names})

    result = UpgradeResult(ok=True, from_version=deployment.blueprint_version,
                           to_version=target.version, values=values_in)
    steps, values, errors, value_errors, lookup = engine._prepare(
        request, tenant, target, site, location, values_in, includes=includes,
        check_includes=includes is not None)
    result.parameters = [p for p in params if p["name"] not in kept or p["name"] in value_errors]
    if errors or value_errors:
        result.ok = False
        result.errors, result.value_errors = errors, value_errors
        if commit:
            raise Conflict(engine._conflict_reason(token, ""), result)
        return result
    result.checked = values
    engine._prefetch(steps, lookup)

    # What the deployment has now, and the steps it was made from.
    old_steps, _, old_errors, old_value_errors, old_lookup = engine._prepare(
        request, tenant, SimpleNamespace(body=deployment.body, slug=target.slug), site,
        location, deployment.values, includes=deployment.includes or {})
    if old_errors or old_value_errors:
        old_steps = []
    items = list(deployment.items.all())
    held = _held(deployment, items)
    live = teardown._load(items)
    for obj in live.values():
        lookup.note(obj)
    groups = (deployment.includes or {}).get("groups") if isinstance(
        deployment.includes, dict) else None
    entries = []
    for it in items:
        if it.role not in (BlueprintDeploymentObject.CREATED, BlueprintDeploymentObject.ADOPTED):
            continue
        step = old_steps[it.position] if it.position < len(old_steps) and \
            old_steps[it.position].kind == it.kind else None
        group = including.group_of(groups, it.position) if groups and step is None else None
        entries.append(_Entry(item=it, obj=live.get((it.object_type, it.object_id)), step=step,
                              path=schema.path_of(step) if step else
                              (group["path"] if group else "")))
    pairs = match(steps, entries)

    choices = {"overrides": overrides, "adopt": adopt, "overwrite": sorted(overwrite),
               "remove": sorted(remove)}
    fresh = _token(deployment, target, values, lookup, choices)
    if commit and (token or "")[:engine._READ] != fresh:
        raise Conflict(engine._conflict_reason(token, fresh), again())

    result.includes = including.record(lookup.includes, steps)
    moved = False
    new = [step for i, step in enumerate(steps) if i not in pairs]
    with engine.numbered(tenant, new, commit, deployment=False) as block:
        try:
            with engine.trying(commit):
                if commit:
                    from api.models import Site

                    Site.objects.select_for_update().filter(pk=site.pk).first()
                    # Read again under the lock: a second submit, an upgrade or a
                    # removal that finished meanwhile is refused, not repeated.
                    locked = BlueprintDeployment.objects.select_for_update().filter(
                        pk=deployment.pk).first()
                    if locked is None or _held(locked, locked.items.all()) != held:
                        raise _Stale
                state = engine._Run(request, overrides, adopt)
                _execute(request, tenant, deployment, target, steps, entries, pairs, lookup,
                         old_lookup, state, result, overwrite, remove, values, commit)
                if result.ok:
                    result.token = fresh + _outcome(state, result.rows)
                    moved = commit and result.token != token
                if not result.ok or not commit or moved:
                    raise _Rollback
        except _Rollback:
            pass
        except _Stale:
            if not BlueprintDeployment.objects.filter(pk=deployment.pk).exists():
                raise ValidationError({"detail": "This deployment was deleted."}) from None
            deployment.refresh_from_db()
            raise Conflict("The deployment changed since the review: check the fresh review.",
                           again()) from None
        if block is not None:
            block.saved = result.ok and not moved
    if moved:
        raise Conflict("A value picked for you, or an object to adopt, change or remove, "
                       "changed since the review. Check the fresh review and apply again.",
                       again())
    if commit and not result.ok:
        raise Conflict(result.problem or "Something at the site changed since the review.",
                       _strip(result))
    return result if commit else _strip(result)


def _strip(result: UpgradeResult) -> UpgradeResult:
    """A review never names ids of rows that were rolled back."""
    for r in result.rows:
        if r["state"] == NEW and r.get("role", "created") == "created":
            r["id"] = None
    result.deployment = None
    if not result.ok:
        result.token = ""
    return result


def _execute(request, tenant, deployment, target, steps, entries, pairs, lookup, old_lookup,
             state, result, overwrite, remove, values, commit):
    from audit.context import cause
    from auth_api import rbac

    site, location = deployment.site, deployment.location
    started = timezone.now()
    baseline = teardown._baseline(deployment, {(e.item.object_type, e.obj.pk): e.obj
                                               for e in entries if e.obj is not None})
    old_started = deployment.started_at or deployment.created_at
    # Objects edited by hand since they were last in step, before this run
    # writes anything: they keep their baseline.
    hand_edited = {id(e) for e in entries
                   if e.item.role == BlueprintDeploymentObject.CREATED and e.obj is not None
                   and edited_since(e, baseline)}
    viewable = floor.Viewable(request.user, tenant)
    for label in {e.item.object_type for e in entries}:
        viewable.prime(label.split(".")[-1], [e.item.object_id for e in entries
                                              if e.item.object_type == label])
    for e in entries:
        if e.item.role == BlueprintDeploymentObject.CREATED and e.obj is not None:
            state.created.add(e.obj.pk)
    made: dict = {}
    for i, (e, _how) in pairs.items():
        if e.obj is not None:
            made[steps[i].ref or (i,)] = e.obj
    old_made = {e.ref: e.obj for e in entries if e.ref and e.obj is not None}

    rows: list = []
    stamps: dict = {}
    new_objs: list = []          # (index, step, obj, row)
    kept_objs: dict = {}         # index -> (entry, obj) of matched objects still there
    changed_objs: list = []
    why = _cause(deployment, target)
    with cause(why):
        for i, step in enumerate(steps):
            pair = pairs.get(i)
            if pair is not None and pair[0].obj is not None:
                e, how = pair
                row, obj = _matched(request, step, e, how, made, lookup, old_lookup,
                                    old_made, viewable, baseline, overwrite)
                rows.append(row)
                if row["conflicts"]:
                    stamps[row["key"]] = str(getattr(e.obj, "updated_at", "") or "")
                if row["errors"]:
                    result.ok = False
                if obj is not None:
                    made[step.ref or (i,)] = obj
                    kept_objs[i] = (e, obj)
                    if row["state"] in (CHANGED, CONFLICT) and row.get("written"):
                        changed_objs.append(obj)
                continue
            row = engine.new_row(step)
            row.update(state=NEW, key=step.where, match="", fields=[], conflicts=[])
            if pair is not None:
                row["notes"].append("Deleted since the deployment; made again.")
            rows.append(row)
            obj = engine.make_step(request, tenant, site, location, step, made, lookup, state,
                                   started, row, rows)
            if obj is None:
                result.ok = False
                continue
            made[step.ref or (i,)] = obj
            new_objs.append((i, step, obj, row))

        # Rows _touch added for existing objects the new rows use or change.
        result.others = [r for r in rows if "state" not in r]
        rows = [r for r in rows if "state" in r]

        matched = {id(p[0]) for p in pairs.values()}
        gone = [e for e in entries if id(e) not in matched]
        ours = {e.item.object_id for e in entries} | {o.pk for _, _, o, _ in new_objs}
        gone_rows = []
        for e in gone:
            row = _gone_row(request, tenant, e, ours, old_started, baseline, viewable, remove,
                            rbac)
            gone_rows.append((e, row))
        # A gone object that something staying hangs on stays too.
        staying = [o for _, o in kept_objs.values()] + [o for _, _, o, _ in new_objs] + [
            e.obj for e, r in gone_rows if e.obj is not None and not r["remove"]]
        by_obj = {(e.obj._meta.label_lower, e.obj.pk): (e, r) for e, r in gone_rows
                  if e.obj is not None}
        moved = True
        while moved:
            moved = False
            for obj in list(staying):
                kind = getattr(obj._meta, "model_name", "")
                kind = {"ipaddress": "ip", "floorplan": "floor_plan", "floorplantile": "tile",
                        "floorplantray": "tray"}.get(kind, kind)
                for parent in teardown._parents(kind, obj):
                    hit = by_obj.get((parent._meta.label_lower, parent.pk))
                    if hit is None or not hit[1]["removable"]:
                        continue
                    hit[1]["removable"] = False
                    hit[1]["remove"] = False
                    hit[1]["reasons"].append(
                        f"Holds {engine._name_of(kind, obj)}, which stays.")
                    staying.append(hit[0].obj)
                    moved = True
        rows += [r for _, r in gone_rows]
        doomed = sorted([(e, r) for e, r in gone_rows if r["remove"]],
                        key=lambda er: teardown.ORDER.index(er[0].kind)
                        if er[0].kind in teardown.ORDER else 99)
        for e, r in doomed:
            obj = e.obj
            if not type(obj)._default_manager.filter(pk=obj.pk).exists():
                continue
            try:
                with transaction.atomic():
                    teardown._destroy(request, e.kind, obj)
            except (ValidationError, PermissionDenied) as exc:
                r["errors"] = engine._flatten(exc.detail) or [str(exc)]
                result.ok = False

        result.rows = rows
        result.planned = _planned(rows, stamps)
        result.counts = {s: n for s in STATES if (n := sum(1 for r in rows if r["state"] == s))}
        made_new = [o for _, _, o, row in new_objs if row["role"] == "created"]
        result.summary = {k: n for k in schema.KINDS
                          if (n := sum(1 for _, s, _, row in new_objs
                                       if s.kind == k and row["role"] == "created"))}
        if result.ok:
            result.parts = partlist.parts_of(made_new)
            result.checks = partlist.rack_checks(request, tenant, made_new + changed_objs,
                                                 show_new_ids=commit)
            result.checks += floor.checks(request, tenant, made_new + changed_objs,
                                          show_new_ids=commit)
            if target.version == deployment.blueprint_version and not any(
                    r["state"] != SAME or r.get("remove") for r in rows) and \
                    _same_includes(deployment.includes, result.includes) and \
                    values == deployment.values:
                result.ok = False
                result.problem = "Already up to date."
        if not (commit and result.ok):
            return
        _record(request, tenant, deployment, target, steps, pairs, new_objs, kept_objs,
                gone_rows, state, result, values, entries, hand_edited, why)


def _same_includes(old, new) -> bool:
    def bodies(stored):
        rows = (stored or {}).get("blueprints") if isinstance(stored, dict) else None
        return sorted((str(r.get("slug")), int(r.get("version") or 0),
                       hashlib.sha256(str(r.get("body") or "").encode()).hexdigest())
                      for r in rows or [] if isinstance(r, dict))
    return bodies(old) == bodies(new)


def _matched(request, step, e, how, made, lookup, old_lookup, old_made, viewable, baseline,
             overwrite):
    """The row of a step matched to an object the deployment has, and the
    object as it is after the fields were written (review: rolled back)."""
    obj = e.obj
    key = str(e.item.pk)
    slug = e.item.object_type.split(".")[-1]
    visible = viewable.may_view(slug, obj.pk)
    row = {"key": key, "state": SAME, "kind": step.kind, "ref": step.ref, "where": step.where,
           "include": schema.path_of(step), "match": "" if how == "ref" else how,
           "name": engine._name_of(step.kind, obj) if visible else "Not visible to you",
           "id": str(obj.pk) if visible else None, "object_type": e.item.object_type,
           "role": e.item.role, "detail": [], "fields": [], "conflicts": [], "notes": [],
           "errors": [], "overwrite": False}
    if e.item.role != BlueprintDeploymentObject.CREATED:
        # Adopted as it was: the blueprint never set its fields.
        return row, obj
    now = {c["field"]: c for c in drift._compare(step, obj, made, lookup, viewable)}
    if e.step is not None:
        moved = {f for f in now
                 if _rendered(e.step.fields.get(f)) != _rendered(step.fields.get(f))}
        hand = {c["field"]: c
                for c in drift._compare(e.step, obj, old_made, old_lookup, viewable)}
    else:
        # Not rendered from the old body (it no longer renders, or the row
        # is a leftover): nothing says which differences are the blueprint's,
        # so each is a conflict the person decides.
        moved, hand = set(now), dict(now)
    edited = e.step is None or edited_since(e, baseline)
    write = []
    for fname in [f for f in now if f in moved and step.fields.get(f) is not None]:
        c = now[fname]
        entry = {"field": fname, "label": c["label"],
                 "from": c["actual"] if visible else "", "to": c["expected"] if visible else ""}
        if not writable(step.kind, fname):
            row["notes"].append(f"{c['label']} changed in the blueprint; not changed here.")
            continue
        if edited and fname in hand:
            entry["was"] = (hand[fname]["expected"] if visible and e.step is not None
                            else "")
            row["conflicts"].append(entry)
            if key in overwrite:
                write.append(fname)
            continue
        row["fields"].append(entry)
        write.append(fname)
    row["overwrite"] = bool(row["conflicts"]) and key in overwrite
    row["state"] = CONFLICT if row["conflicts"] else (CHANGED if row["fields"] else SAME)
    if not write:
        return row, obj
    try:
        body = _write_body(step, write, made, lookup, obj)
        with transaction.atomic():
            obj = _update(request, step.kind, obj, body)
    except (ValidationError, PermissionDenied) as exc:
        row["errors"] = engine._plain(engine._flatten(exc.detail) or [str(exc)], row["name"])
        return row, e.obj
    except DjangoValidationError as exc:
        row["errors"] = engine._flatten(getattr(exc, "message_dict", None) or exc.messages)
        return row, e.obj
    except IntegrityError as exc:
        taken = "unique" in str(exc).lower() or "uniq_" in str(exc)
        row["errors"] = [f"{row['name']} already exists." if taken
                         else "The database refused it: a required value is missing."]
        return row, e.obj
    row["written"] = write
    if visible:
        row["name"] = engine._name_of(step.kind, obj)
        row["detail"] = engine._kind_detail(step.kind, obj)
    return row, obj


def _gone_row(request, tenant, e, ours, started, baseline, viewable, remove, rbac) -> dict:
    item, obj = e.item, e.obj
    key = str(item.pk)
    slug = item.object_type.split(".")[-1]
    visible = obj is not None and viewable.may_view(slug, obj.pk)
    row = {"key": key, "state": GONE, "kind": item.kind, "ref": item.ref, "where": "",
           "include": e.path, "match": "", "name": item.name if visible or obj is None
           else "Not visible to you", "id": str(obj.pk) if visible else None,
           "object_type": item.object_type, "role": item.role, "detail": [], "fields": [],
           "conflicts": [], "notes": [], "errors": [], "reasons": [],
           "removable": False, "remove": False, "deleted": obj is None}
    if obj is None:
        row["notes"].append("Already deleted.")
        return row
    reasons = row["reasons"]
    if item.role != BlueprintDeploymentObject.CREATED:
        reasons.append("Was there before the deployment; never deleted.")
    else:
        if edited_since(e, baseline):
            reasons.append("Edited after the deployment.")
        gained = teardown._gained(item.kind, obj, ours, started, baseline, viewable,
                                  since=teardown.children_since(item, obj, baseline))
        if gained:
            reasons.append(f"Has {', '.join(gained)}, which the blueprint did not make.")
        if not reasons and not rbac.can_act_on(request.user, tenant, slug, "delete", obj):
            reasons.append("You may not delete it.")
    row["removable"] = not reasons
    row["remove"] = row["removable"] and key in remove
    return row


def _record(request, tenant, deployment, target, steps, pairs, new_objs, kept_objs, gone_rows,
            state, result, values, entries, hand_edited, why):
    """Move the deployment to the new version and keep the old one."""
    from django.apps import apps as django_apps

    old = {"version": deployment.blueprint_version, "body": deployment.body,
           "values": deployment.values, "includes": deployment.includes}
    for i, (e, obj) in kept_objs.items():
        it = e.item
        it.position = i
        it.ref = steps[i].ref
        it.name = engine._name_of(steps[i].kind, obj)[:255]
        it.save(update_fields=["position", "ref", "name"])
    # Matched, but deleted since: the new object takes its place.
    for e, _how in pairs.values():
        if e.obj is None:
            e.item.delete()
    # In step with the blueprint now: what it made, and what it has that
    # nobody edited by hand. A hand-edited object keeps its baseline.
    synced = timezone.now()
    for i, step, obj, row in new_objs:
        BlueprintDeploymentObject.objects.create(
            tenant=tenant, deployment=deployment, kind=step.kind, ref=step.ref,
            object_type=row["object_type"], object_id=obj.pk, name=row["name"][:255],
            position=i, role=row["role"],
            synced_at=synced if row["role"] == "created" else None)
    in_step = [e.item.pk for e in entries
               if e.item.role == BlueprintDeploymentObject.CREATED and e.obj is not None
               and id(e) not in hand_edited]
    extra = len(steps)
    for e, r in gone_rows:
        if r["remove"] or r["deleted"]:
            e.item.delete()
        else:
            e.item.position = extra
            e.item.save(update_fields=["position"])
            extra += 1
    have = set(deployment.items.values_list("object_type", "object_id"))
    for row in state.rows.values():
        if row["role"] == "changed" and (row["object_type"], row["id"]) not in {
                (t, str(o)) for t, o in have}:
            BlueprintDeploymentObject.objects.create(
                tenant=tenant, deployment=deployment, kind=row["kind"], ref="",
                object_type=row["object_type"], object_id=row["id"],
                name=row["name"][:255], position=extra,
                role=BlueprintDeploymentObject.CHANGED)
    deployment.items.filter(role=BlueprintDeploymentObject.CHANGED).update(position=extra)
    deployment.items.filter(pk__in=in_step).update(synced_at=synced)

    # What it has made, all told, after the upgrade.
    made = []
    by_type: dict = {}
    for it in deployment.items.filter(role=BlueprintDeploymentObject.CREATED):
        by_type.setdefault(it.object_type, []).append(it.object_id)
    counts: dict = {}
    for label, ids in by_type.items():
        model = django_apps.get_model(label)
        objs = list(model._default_manager.filter(pk__in=ids))
        made += objs
    for it in deployment.items.filter(role=BlueprintDeploymentObject.CREATED):
        counts[it.kind] = counts.get(it.kind, 0) + 1
    summary = {k: counts[k] for k in schema.KINDS if counts.get(k)}

    deployment.blueprint_name = target.name
    deployment.blueprint_version = target.version
    deployment.body = target.body
    deployment.values = values
    deployment.includes = result.includes
    deployment.summary = {**summary, "parts": partlist.parts_of(made)}
    # applied_at stays: each object's own synced_at moves instead.
    deployment.save(update_fields=["blueprint_name", "blueprint_version", "body", "values",
                                   "includes", "summary", "updated_at"])
    BlueprintDeploymentRevision.objects.create(
        tenant=tenant, deployment=deployment, from_version=old["version"],
        to_version=target.version, body=old["body"], values=old["values"],
        includes=old["includes"] or {},
        changes={"made": len(new_objs),
                 "changed": sum(1 for r in result.rows if r.get("written")),
                 "removed": sum(1 for _, r in gone_rows if r["remove"])},
        cause=why,
        created_by=request.user if request.user.is_authenticated else None,
    )
    result.deployment = deployment


# ── Staging an upgrade ───────────────────────────────────────────────────

def _includes_ref(stored) -> list[dict]:
    """The included blueprints a staged upgrade will replay, without bodies:
    each is read back from its saved version when it is applied."""
    rows = (stored or {}).get("blueprints") if isinstance(stored, dict) else None
    return [{k: r.get(k) for k in ("id", "slug", "name", "requested", "version")}
            for r in rows or [] if isinstance(r, dict)]


def _includes_back(tenant, refs) -> dict:
    """The include record of a staged upgrade, with the bodies read back."""
    out = []
    for r in refs or []:
        if not isinstance(r, dict):
            continue
        bp = Blueprint.objects.filter(tenant=tenant, pk=r.get("id")).first()
        version = int(r.get("version") or 0)
        kept = BlueprintVersion.objects.filter(blueprint=bp, version=version).first() \
            if bp is not None else None
        if kept is not None:
            body = kept.body
        elif bp is not None and bp.version == version:
            body = bp.body
        else:
            raise ValidationError(
                f"{r.get('name') or r.get('slug')} v{version} is no longer kept. "
                "Cancel this change and plan the upgrade again.")
        out.append({**r, "body": body})
    return {"blueprints": out} if out else {}


def open_upgrade(deployment):
    from planning.models import PlannedChange, PlannedChangeKind, PlannedChangeState

    from .staging import OBJECT_TYPE

    return PlannedChange.objects.filter(
        object_type=OBJECT_TYPE, object_id=deployment.pk, kind=PlannedChangeKind.UPGRADE,
        state=PlannedChangeState.PLANNED).first()


def stage(request, tenant, deployment, target, values, token, meta: dict, *, overrides=None,
          adopt=None, overwrite=(), remove=()):
    """Record a reviewed upgrade as one planned change (kind ``upgrade``).
    Raises :class:`Conflict` when the review moved."""
    from auth_api import rbac
    from planning import access
    from planning.models import PlannedChange, PlannedChangeKind

    from .staging import OBJECT_TYPE

    if not rbac.has_action(request.user, tenant, "plannedchange", "add"):
        raise PermissionDenied("You don't have permission to plan changes.")
    access.check_site(request.user, tenant, deployment.site_id, "add")
    if open_upgrade(deployment) is not None:
        raise ValidationError({"detail": "An upgrade of this deployment is already planned."})
    plan = run(request, tenant, deployment, target, values, overrides=overrides, adopt=adopt,
               overwrite=overwrite, remove=remove)
    if not plan.ok or not token or token != plan.token:
        raise Conflict(engine._conflict_reason(token, plan.token), plan)
    overrides, adopt = engine._clean_choices(overrides, adopt)
    counts = ", ".join(f"{n} {s}" for s, n in plan.counts.items() if s != SAME and n)
    return PlannedChange.objects.create(
        tenant=tenant, kind=PlannedChangeKind.UPGRADE, object_type=OBJECT_TYPE,
        object_id=deployment.pk, object_site_id=deployment.site_id,
        task=meta.get("task"),
        title=meta.get("title") or (f"Upgrade {deployment.blueprint_name} at "
                                    f"{deployment.site.name} to v{target.version}")[:120],
        planned_for=meta.get("planned_for"),
        responsible=meta.get("responsible", request.user),
        note=meta.get("note") or "",
        payload={
            "deployment": str(deployment.pk), "from_version": deployment.blueprint_version,
            "version": target.version, "values": plan.checked,
            "overrides": overrides, "adopt": adopt,
            "overwrite": sorted(_keys(overwrite)), "remove": sorted(_keys(remove)),
            "includes": _includes_ref(plan.includes),
            "planned": plan.planned,
        },
        display=[{"field": "blueprint", "label": "Upgrade",
                  "from": f"v{deployment.blueprint_version}",
                  "to": f"v{target.version}" + (f": {counts}" if counts else "")}],
        created_by=request.user,
    )


def _staged(pc, tenant, lock=False):
    qs = BlueprintDeployment.objects.filter(pk=pc.object_id, tenant=tenant)
    if lock:
        qs = qs.select_for_update(of=("self",))
    dep = qs.select_related("blueprint", "site", "location").first()
    p = pc.payload if isinstance(pc.payload, dict) else {}
    if dep is None or dep.state != BlueprintDeployment.APPLIED:
        raise ValidationError("This deployment is no longer applied.")
    if dep.blueprint_version != p.get("from_version"):
        raise ValidationError("The deployment was upgraded since this was planned. "
                              "Cancel this change.")
    try:
        version = int(p.get("version"))
    except (TypeError, ValueError):
        raise ValidationError("This planned upgrade names no version.") from None
    target = target_of(dep, version)
    return dep, target, p, _includes_back(tenant, p.get("includes"))


def _staged_kw(p, includes) -> dict:
    return {"overrides": p.get("overrides") or {}, "adopt": p.get("adopt") or [],
            "overwrite": p.get("overwrite") or [], "remove": p.get("remove") or [],
            "includes": includes}


CHANGED_SINCE = "Changed since it was planned; plan again."


def apply_problem(pc, request) -> str:
    """Why applying a staged upgrade would be refused, or ""."""
    from api.views import _get_active_tenant
    from planning import access
    from planning.models import PlannedChangeState

    from .staging import _first, _plan_problem

    if pc.state != PlannedChangeState.PLANNED:
        return "No longer open."
    tenant = _get_active_tenant(request)
    try:
        access.check_site(request.user, tenant, pc.object_site_id, "change")
        dep, target, p, includes = _staged(pc, tenant)
        plan = run(request, tenant, dep, target, p.get("values") or {},
                   **_staged_kw(p, includes))
    except (ValidationError, PermissionDenied) as exc:
        return _first(exc.detail)
    if not plan.ok:
        return plan.problem or _row_problem(plan) or _plan_problem(plan)
    if plan.planned != p.get("planned"):
        return CHANGED_SINCE
    return ""


def _row_problem(plan) -> str:
    for r in plan.rows:
        if r.get("errors"):
            return f"{r['name']}: {r['errors'][0]}"
    return ""


def apply_staged(pc, request):
    """Upgrade now, with every check of the wizard's Apply run again for the
    person applying; anything that fails leaves everything as it was."""
    from api.views import _get_active_tenant
    from planning import access
    from planning.models import PlannedChangeState
    from planning.planned_changes import _journal

    from .staging import _plan_problem

    tenant = _get_active_tenant(request)
    if tenant is None or pc.tenant_id != tenant.pk:
        raise PermissionDenied("This change is not in the active tenant.")
    access.check_site(request.user, tenant, pc.object_site_id, "change")
    with transaction.atomic():
        dep, target, p, includes = _staged(pc, tenant, lock=True)
        values = p.get("values") or {}
        plan = run(request, tenant, dep, target, values, **_staged_kw(p, includes))
        if not plan.ok:
            raise ValidationError(plan.problem or _row_problem(plan) or _plan_problem(plan))
        if plan.planned != p.get("planned"):
            raise ValidationError(CHANGED_SINCE)
        try:
            run(request, tenant, dep, target, values, commit=True, token=plan.token,
                **_staged_kw(p, includes))
        except Conflict as conflict:
            raise ValidationError(conflict.plan.problem or _row_problem(conflict.plan)
                                  or conflict.reason) from None
        dep.refresh_from_db()
        pc.state = PlannedChangeState.APPLIED
        pc.applied_at = timezone.now()
        pc.applied_by = request.user if request.user.is_authenticated else None
        pc.save(update_fields=["state", "applied_at", "applied_by", "updated_at"])
        _journal(pc, request, dep)
    return pc


__all__ = ["Conflict", "UpgradeResult", "apply_problem", "apply_staged", "available",
           "check_gate", "match", "run", "stage", "target_of"]
