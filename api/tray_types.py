"""Tray types (#645): what a cable tray gets from its type.

A tray of a type holds a copy of the type's kind, color, level, size and
capacity, and its run gets the type's lanes. What the type leaves empty it
says nothing about: the tray keeps its own. ``FloorPlanTray.type_values`` is
what the type gave the last time it was used on the tray, so a value that
differs from it was changed on the tray since (:func:`by_hand`).

Changing a type changes no tray. :func:`apply` uses it on its trays again.
"""
from __future__ import annotations

import uuid

from django.db import transaction
from django.db.models import F, Q
from rest_framework.exceptions import ValidationError

from . import tray_lanes, tray_lay

#: What is copied onto the tray itself, in the order it is shown.
FIELDS = ("kind", "color", "level", "width_mm", "side_height_mm", "capacity")
_LANE = ("name", "width_mm", "takes", "tag", "lay", "bundle_size", "divider")
_EMPTY = (None, "")


def look(lanes: list[dict]) -> list[dict]:
    """Lanes without what tells two equal ones apart: ids and bundles."""
    return [{k: x.get(k) for k in _LANE} for x in lanes]


def with_ids(lanes):
    """A type's new lanes get ids that are the same each time: a change set
    writes them again at every look. A type's ids only tell its own lanes
    apart."""
    if not isinstance(lanes, list) or not all(isinstance(x, dict) for x in lanes):
        return lanes
    used = {str(x["id"]) for x in lanes if x.get("id")}
    out = []
    n = 0
    for lane in lanes:
        if not lane.get("id"):
            while (own := str(uuid.uuid5(uuid.NAMESPACE_OID, f"tray-type-lane:{n}"))) in used:
                n += 1
            used.add(own)
            lane = {**lane, "id": own}
        out.append(lane)
    return out


def given(tray_type) -> dict:
    """The values a type has, by field."""
    return {f: v for f in FIELDS if (v := getattr(tray_type, f)) not in _EMPTY}


def values_of(tray_type) -> dict:
    """What ``type_values`` keeps of a type."""
    out = given(tray_type)
    if tray_type.lanes:
        out["lanes"] = look(tray_type.lanes)
    return out


def _lanes_of(tray) -> list[dict]:
    lanes = tray.lane_set.lanes if tray.lane_set_id else []
    return look(tray_lay.lanes_on(lanes, tray.lanes)) if lanes else []


def _unlike(tray, values: dict) -> list[str]:
    """The fields (and ``lanes``) of ``tray`` that differ from ``values``."""
    out = [f for f in FIELDS if f in values and getattr(tray, f) != values[f]]
    if values.get("lanes") and _lanes_of(tray) != values["lanes"]:
        out.append("lanes")
    return out


def by_hand(tray) -> list[str]:
    """What was changed on the tray since it got its type."""
    return _unlike(tray, tray.type_values or {})


def default_for(plan):
    """The type a new tray on ``plan`` gets: its site's default, else the
    one for every site, or None."""
    from .models import TrayType

    site = plan.site_id or (plan.location.site_id if plan.location_id else None)
    return TrayType.objects.filter(
        Q(owning_site=site) | Q(owning_site=None), tenant_id=plan.tenant_id, is_default=True,
    ).order_by(F("owning_site").asc(nulls_last=True)).first()


def fill_in(attrs: dict, tray_type) -> None:
    """Add what the type gives to a tray's write; a value that is in it
    already was asked for and stays."""
    for field, value in given(tray_type).items():
        attrs.setdefault(field, value)
    attrs["type_values"] = values_of(tray_type)


# ── lanes ───────────────────────────────────────────────────────────────────


def _as_run_lanes(tray_type, old: list[dict]) -> list[dict]:
    """The type's lanes for a run that has ``old``: a lane of the same name
    stays that lane, so that cables put in it by hand stay in it."""
    by_name = {x["name"].casefold(): x for x in old}
    used = {x["id"] for x in old}
    out = []
    for lane in tray_type.lanes:
        same = by_name.get(lane["name"].casefold())
        if same is not None:
            out.append({**lane, "id": same["id"], "bundles": same["bundles"]})
        else:
            own = lane["id"] if lane["id"] not in used else str(uuid.uuid4())
            out.append({**lane, "id": own})
    return out


def _frees_cables(tray, tray_type) -> bool:
    """Cables put in a lane by hand would lose it."""
    if not tray.lane_set_id or not tray_type.lanes:
        return False
    stays = {x["name"].casefold() for x in tray_type.lanes}
    gone = {x["id"] for x in tray.lane_set.lanes if x["name"].casefold() not in stays}
    return any(p["lane"] in gone for p in tray.lane_set.placed)


def give_lanes(trays, tray_type, user, tenant, *, replace=False, was=None,
               alone=False, own=()) -> None:
    """Give the runs of ``trays`` the lanes of ``tray_type``.

    A run that has lanes keeps them, unless ``replace`` is set or they are
    what its trays' former type gave (``was``: ``type_values`` before, by
    tray) and no other tray is in it. ``alone``: only a tray that joins no
    other. ``own``: trays just made, that need no right to change."""
    if not tray_type.lanes:
        return
    was = was or {}
    want = look(tray_type.lanes)
    chosen = {t.pk for t in trays}
    plans: dict = {}
    for t in trays:
        plans.setdefault(t.floor_plan_id, t.floor_plan)
    for plan in plans.values():
        whole = tray_lanes.PlanTrays(plan)
        for members in whole.runs:
            run = [whole.trays[m.index] for m in members]
            first = next((t for t in run if t.pk in chosen), None)
            if first is None or (alone and len(run) > 1):
                continue
            if all(_lanes_of(t) == want for t in run):
                continue
            laned = [t for t in run if t.lane_set_id and t.lane_set.lanes]
            if laned and not replace and not all(
                t.pk in chosen and _lanes_of(t) == (was.get(t.pk) or {}).get("lanes")
                for t in laned
            ):
                continue
            old = first.lane_set or next((t.lane_set for t in laned), None)
            tray_lanes.write(first, {
                "lanes": _as_run_lanes(tray_type, old.lanes if old else []),
                "trays": [{"id": str(t.pk), "lanes": []} for t in run],
            }, user, tenant, known=tray_type.lanes, own=own)


# ── using a changed type on its trays ───────────────────────────────────────


def _rows(trays, tray_type, user, tenant) -> list[dict]:
    from auth_api import rbac

    from .models import FloorPlanTray

    may = set(rbac.restrict_queryset(
        FloorPlanTray.objects.filter(pk__in=[t.pk for t in trays]),
        user, tenant, "floorplantray", "change",
    ).values_list("pk", flat=True))
    plans = rbac.ViewableRows(user, tenant)
    plans.prime("floorplan", {t.floor_plan_id for t in trays})
    now = values_of(tray_type)
    out = []
    for t in trays:
        changes = _unlike(t, now)
        hand = [f for f in by_hand(t) if f in changes]
        if "lanes" in changes and _frees_cables(t, tray_type):
            hand.append("cables")
        out.append({
            "id": str(t.pk), "name": t.name,
            "floor_plan": {"id": str(t.floor_plan_id), "name": t.floor_plan.name}
            if plans.may_view("floorplan", t.floor_plan_id) else None,
            "changes": changes, "by_hand": hand, "may_change": t.pk in may,
        })
    return out


def apply(tray_type, data, user, tenant) -> dict:
    """``POST tray-types/<id>/apply/``: give the type's trays what it has
    now. ``{trays?: [id], dry_run?}`` - without ``trays``, those with nothing
    changed by hand. Answers the trays as they were, each with what changes
    and what was changed by hand."""
    from auth_api import rbac

    from .models import FloorPlanTray

    if not isinstance(data, dict):
        raise ValidationError("An object.")
    wanted = data.get("trays")
    if wanted is not None:
        try:
            wanted = {uuid.UUID(str(x)) for x in wanted} if isinstance(wanted, list) else None
        except ValueError:
            wanted = None
        if wanted is None:
            raise ValidationError({"trays": "A list of tray ids."})
    dry_run = bool(data.get("dry_run"))
    with transaction.atomic():
        every = FloorPlanTray.objects.filter(tray_type=tray_type, floor_plan__tenant=tenant)
        seen = rbac.restrict_queryset(every, user, tenant, "floorplantray", "view")
        hidden = every.count() - seen.count()
        qs = seen.select_related("floor_plan", "lane_set").order_by("name", "pk")
        if wanted is not None:
            qs = qs.filter(pk__in=wanted)
        if not dry_run:
            qs = qs.select_for_update(no_key=True, of=("self",))
        trays = list(qs)
        if wanted is not None and len(trays) != len(wanted):
            raise ValidationError({"trays": "Trays of this type, each by its id."})
        rows = _rows(trays, tray_type, user, tenant)
        if not dry_run:
            picked = [(t, r) for t, r in zip(trays, rows, strict=True)
                      if wanted is not None or not r["by_hand"]]
            rows = [r for _t, r in picked]
            _use([t for t, _r in picked], tray_type, user, tenant)
    return {"trays": rows, "changed": 0 if dry_run else sum(1 for r in rows if r["changes"]),
            "hidden_tray_count": hidden}


def _use(trays, tray_type, user, tenant) -> None:
    now, values = given(tray_type), values_of(tray_type)
    change = [t for t in trays if _unlike(t, values)]
    tray_lanes.may_change(change, user, tenant)
    lanes = [t for t in change if "lanes" in _unlike(t, values)]
    for t in trays:
        if t not in change and t.type_values == values:
            continue
        for field, value in now.items():
            setattr(t, field, value)
        t.type_values = values
        t.save(update_fields=[*FIELDS, "type_values", "updated_at"])
    give_lanes(lanes, tray_type, user, tenant, replace=True)


# ── a type that goes with its site ──────────────────────────────────────────


def _site_going(sender, instance, **kwargs) -> None:
    """A site's default is not every site's once the site is gone."""
    from .models import TrayType

    TrayType.objects.filter(owning_site=instance, is_default=True).update(is_default=False)


def connect_signals() -> None:
    from django.db.models.signals import pre_delete

    from .models import Site

    pre_delete.connect(_site_going, sender=Site, dispatch_uid="tray_types_site_going")
