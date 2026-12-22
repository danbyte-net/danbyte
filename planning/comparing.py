"""What two change sets do to the same objects (#582): whichever is merged
second meets the first one's values as a conflict, so it is said beforehand."""
from __future__ import annotations

from api.field_labels import label_for_name

from . import change_set_access as access
from .models import PlannedChange, PlannedChangeKind

#: Keys that are not a field of the object.
_ASIDE = {"tags_add", "tags_remove"}


def _of(changes) -> dict:
    """``{(type, id): [change, …]}`` of what is live already."""
    out: dict = {}
    for pc in changes:
        if pc.kind not in PlannedChangeKind.born() and not (pc.made or {}).get("kept"):
            out.setdefault((pc.object_type, str(access._pk(pc))), []).append(pc)
    return out


def _keys(changes) -> set:
    return {k.removesuffix("_ids").removesuffix("_id")
            for pc in changes for k in (pc.payload or {}) if k not in _ASIDE}


def _does(changes) -> str:
    return "delete" if any(pc.kind == PlannedChangeKind.DELETE for pc in changes) else "update"


def compare(request, tenant, one, two) -> dict:
    """The objects both sets touch, with the fields both change. Only what the
    reader may see of either."""
    (mine, hid), (theirs, hid_too) = (
        access.visible_changes(request, tenant, cs) for cs in (one, two))
    a, b = _of(mine), _of(theirs)
    rows = []
    for key in a:
        if key not in b:
            continue
        label, pk = key
        gone = "delete" in (_does(a[key]), _does(b[key]))
        both = sorted(_keys(a[key]) & _keys(b[key]))
        rows.append({
            "object_type": label, "object_id": pk,
            "name": a[key][0].title,
            "here": _does(a[key]), "there": _does(b[key]),
            "fields": [{"name": f, "label": label_for_name(f)} for f in both],
            # Different fields of one object merge one after the other.
            "clash": gone or bool(both),
        })
    return {"objects": rows, "hidden": hid + hid_too}


def others(request, tenant, cs, changes, sets) -> list[dict]:
    """The other open ``sets`` that touch an object in ``changes``, as far as
    the reader may see: ``[{id, name, objects}]``."""
    keys = {f"{t}:{pk}" for t, pk in _of(changes)}
    if not keys:
        return []
    sets = sets.exclude(pk=cs.pk).filter(
        pk__in=PlannedChange.in_sets.filter(
            object_id__in={pc.object_id for pc in changes}).values("change_set"))
    found: dict = {}
    for key, marks in access.marks(request, tenant, sets).items():
        if key in keys:
            for m in marks:
                found.setdefault(m["id"], {"id": m["id"], "name": m["name"], "objects": set()})[
                    "objects"].add(key)
    return sorted(({**f, "objects": len(f["objects"])} for f in found.values()),
                  key=lambda f: f["name"].casefold())
