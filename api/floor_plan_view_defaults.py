"""A floor plan's view defaults: ``FloorPlan.state``.

What the Display menu shows a reader who has not chosen otherwise (Ceiling,
Cabinet shell, Detail, the eyes, area-name style…), plus a few keys the server
writes itself (``from_map``). Free schema, so it can grow without migrations,
but bounded: an object of at most :data:`MAX_STATE_BYTES` serialized, the
Display keys of the right type.

Editors change one key at a time through ``PATCH
/api/floor-plans/<id>/view-defaults/``: :func:`merge` folds the keys into the
stored object in one statement (``state || patch``), so two editors toggling
different keys never undo each other (#574).
"""
from __future__ import annotations

import json

from django.db import connection
from rest_framework import serializers

#: The most a plan's ``state`` may take, serialized.
MAX_STATE_BYTES = 64 * 1024
MAX_KEY_LENGTH = 64
MAX_CHOICE_LENGTH = 64

#: Display options that are on/off (use-plan-view-prefs.ts).
BOOL_KEYS = frozenset({
    "label_fit", "show_fov", "show_fov_coverage", "fov_racks_block",
    "show_zone_labels", "show_photos", "show_photo_outlines", "show_trays",
    "show_cable_links", "show_objects", "show_3d_u", "show_3d_names",
    "show_3d_names_edge", "show_3d_cables", "show_3d_airflow",
    "show_3d_floor_peek", "show_3d_walls", "show_3d_ceiling", "show_3d_labels",
    "show_3d_area_names", "show_racks", "show_cable_labels", "bundle_cables",
    "icon_tiles", "tile_icons", "mute_background",
})
#: Display options that are one of a few names. The readers fall back on an
#: unknown name, so only the type and length are checked here.
CHOICE_KEYS = frozenset({
    "show_3d_names_scope", "shell_3d", "color_by", "cable_color_by",
    "object_size", "callouts", "direction_lines", "detail",
})
#: Display options that are objects: the eyes, the area names' default look.
OBJECT_KEYS = frozenset({"hidden", "area_names"})


def state_size(state) -> int:
    return len(json.dumps(state, separators=(",", ":"), ensure_ascii=False).encode())


def _check_size(state) -> None:
    size = state_size(state)
    if size > MAX_STATE_BYTES:
        raise serializers.ValidationError(
            f"The view defaults take {size // 1024} KB; they can take at most "
            f"{MAX_STATE_BYTES // 1024} KB. Hide by type or role instead of "
            "tile by tile."
        )


def clean_value(key, value):
    """``value`` as stored under ``key``, or a ValidationError naming the key."""
    from .serializers import area_name_style

    if not isinstance(key, str) or not key or len(key) > MAX_KEY_LENGTH:
        raise serializers.ValidationError(
            f"Keys are names of 1 to {MAX_KEY_LENGTH} characters."
        )
    if key in BOOL_KEYS and not isinstance(value, bool):
        raise serializers.ValidationError(f"{key}: true or false.")
    if key in CHOICE_KEYS and (
        not isinstance(value, str) or len(value) > MAX_CHOICE_LENGTH
    ):
        raise serializers.ValidationError(f"{key}: one of the Display menu's names.")
    if key == "hidden" and not isinstance(value, dict):
        raise serializers.ValidationError("hidden: an object of types, roles and tiles.")
    if key == "area_names":
        try:
            return area_name_style(value)
        except serializers.ValidationError as e:
            raise serializers.ValidationError(
                f"area_names: {' '.join(str(m) for m in e.detail)}"
            ) from None
    return value


def validate_state(value) -> dict:
    """A whole ``state`` as the plan PATCH/PUT writes it."""
    if not isinstance(value, dict):
        raise serializers.ValidationError("state must be an object")
    out = {k: clean_value(k, v) for k, v in value.items()}
    _check_size(out)
    return out


def validate_patch(value) -> tuple[dict, list[str]]:
    """``(set, remove)`` from a view-defaults PATCH body: the keys to write
    and the keys a ``null`` removes."""
    if not isinstance(value, dict) or not value:
        raise serializers.ValidationError(
            {"detail": "Send an object of the view defaults to change."}
        )
    errors, put, drop = {}, {}, []
    for k, v in value.items():
        if v is None:
            drop.append(k)
            continue
        try:
            put[k] = clean_value(k, v)
        except serializers.ValidationError as e:
            errors[str(k)[:MAX_KEY_LENGTH]] = e.detail
    if errors:
        raise serializers.ValidationError(errors)
    return put, drop


def merge(plan, put: dict, drop: list[str]) -> tuple[dict, dict]:
    """Write ``put`` into the plan's stored state and remove ``drop``, in one
    statement against the row as it is now - not as the caller loaded it.
    Returns ``(old, new)``. Call inside a transaction: an oversized result
    raises and the caller's transaction rolls the write back."""
    from .models import FloorPlan

    table = connection.ops.quote_name(FloorPlan._meta.db_table)
    with connection.cursor() as cur:
        # The row lock keeps ``old`` the value this statement merged into.
        cur.execute(f"SELECT state FROM {table} WHERE id = %s FOR UPDATE", [plan.pk])
        row = cur.fetchone()
        cur.execute(
            f"UPDATE {table} SET state = (COALESCE(state, '{{}}'::jsonb) || %s::jsonb)"
            f" - %s::text[], updated_at = now() WHERE id = %s RETURNING state",
            [json.dumps(put), drop, plan.pk],
        )
        new = cur.fetchone()[0]
    old = row[0] if row else {}
    if isinstance(old, str):
        old = json.loads(old)
    if isinstance(new, str):
        new = json.loads(new)
    _check_size(new)
    plan.state = new
    return old or {}, new


#: A value longer than this is logged by size, not verbatim.
_LOGGED_VALUE_BYTES = 1024


def _logged(value):
    if value is None:
        return None
    size = state_size(value)
    return value if size <= _LOGGED_VALUE_BYTES else {"bytes": size}


def log_change(plan, old: dict, new: dict) -> None:
    """One change-log entry for a view-defaults save: the keys it changed
    with their old and new values (a long value by its size), never the
    whole object. Nothing when no key changed."""
    from audit.bulk import _entry
    from audit.context import current_request_id, current_user, current_via, is_suspended
    from audit.models import ChangeAction

    if is_suspended():
        return
    missing = object()
    keys = sorted(k for k in old.keys() | new.keys()
                  if old.get(k, missing) != new.get(k, missing))
    if not keys:
        return
    entry = _entry(plan, ChangeAction.UPDATE, {"state": {
        "changed_keys": keys,
        "old": {k: _logged(old.get(k)) for k in keys},
        "new": {k: _logged(new.get(k)) for k in keys},
    }}, current_user(), current_request_id())
    entry.via = current_via() or "system"
    entry.cause = entry.cause or "View defaults"
    entry.save()
