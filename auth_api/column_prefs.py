"""JSON endpoints + helpers for per-user table column preferences.

Three operations live here, all scoped to ``(tenant, table_id)`` for the
currently-signed-in user:

  * ``GET  /auth/prefs/columns/<table_id>/`` - returns the effective pref
    (user's own row → tenant default → ``null``).
  * ``PUT  /auth/prefs/columns/<table_id>/`` - saves the user's row.
  * ``DELETE /auth/prefs/columns/<table_id>/`` - wipes the user's row (the
    next read falls back to the tenant default).

Plus an admin-only flavour:

  * ``PUT /auth/prefs/columns/<table_id>/default/`` - saves the tenant's
    default (the ``user=NULL`` row); needs the ``users.manage`` perm.
"""
from __future__ import annotations

import json

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse, HttpResponseBadRequest
from django.views.decorators.http import require_http_methods

from api.views import _get_active_tenant
from core import json_body
from .models import UserPreference

# The same limits as frontend/src/lib/column-widths.ts.
MIN_WIDTH = 48
MAX_WIDTH = 2000
MAX_WIDTHS = 500
MAX_COLUMN_ID = 200


@login_required
@require_http_methods(["GET"])
def column_prefs_bulk(request):
    """Per-table pref *summary* for every table the user/tenant has a row or
    a layout preset for - one response instead of N per-table requests (the
    Preferences page only needs source/forced/has-own-row and the preset's
    name, not the full layout). Three queries total; the same order as
    :func:`resolve_pref`.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return JsonResponse({})
    defaults = {
        p.table_id: p
        for p in UserPreference.objects.filter(user__isnull=True, tenant=tenant)
    }
    own = {
        p.table_id: True
        for p in UserPreference.objects.filter(user=request.user, tenant=tenant)
    }
    presets: dict = {}
    for preset in _presets_for(request.user, tenant):
        for tid, raw in (preset.layouts or {}).items():
            if tid not in presets and clean_layout(raw) is not None:
                presets[tid] = {"id": str(preset.pk), "name": preset.name}
    out = {}
    for tid in set(defaults) | set(own) | set(presets):
        d = defaults.get(tid)
        has_own = tid in own
        preset = presets.get(tid)
        if d is not None and d.forced:
            out[tid] = {"source": "tenant_forced", "is_forced": True,
                        "has_user_row": has_own, "preset": None}
        elif has_own:
            out[tid] = {"source": "user", "is_forced": False, "has_user_row": True,
                        "preset": preset}
        elif preset is not None:
            out[tid] = {"source": "preset", "is_forced": False,
                        "has_user_row": False, "preset": preset}
        elif d is not None:
            out[tid] = {"source": "default", "is_forced": False,
                        "has_user_row": False, "preset": None}
    for tid, row in out.items():
        row["has_tenant_default"] = tid in defaults
    return JsonResponse(out)
from .permissions import can_manage_admin


def _validate_payload(raw_body: bytes) -> dict:
    try:
        data = json_body.loads(raw_body or b"{}")
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON: {e}")
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")
    order = data.get("order", [])
    hidden = data.get("hidden", [])
    if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
        raise ValueError("order must be a list of strings")
    if not isinstance(hidden, list) or not all(isinstance(x, str) for x in hidden):
        raise ValueError("hidden must be a list of strings")
    out = {"order": order, "hidden": hidden}
    # Columns pinned to the left edge, in pin order. Optional: a layout saved
    # before pins existed has no key and reads as "nothing pinned".
    if "pinned" in data:
        pinned = data["pinned"]
        if not isinstance(pinned, list) or not all(
            isinstance(x, str) for x in pinned
        ):
            raise ValueError("pinned must be a list of strings")
        out["pinned"] = list(dict.fromkeys(pinned))
    # Column id → width in pixels, for the columns someone resized. Optional,
    # like pins.
    if "widths" in data:
        widths = data["widths"]
        if not isinstance(widths, dict):
            raise ValueError("widths must be an object of column id to pixels")
        if len(widths) > MAX_WIDTHS:
            raise ValueError(f"widths holds at most {MAX_WIDTHS} columns")
        if not all(_is_width(k, v) for k, v in widths.items()):
            raise ValueError(
                f"widths must be whole pixels from {MIN_WIDTH} to {MAX_WIDTH}"
            )
        out["widths"] = widths
    return out


def _is_width(column, px) -> bool:
    return (
        isinstance(column, str)
        and 0 < len(column) <= MAX_COLUMN_ID
        and isinstance(px, int)
        and not isinstance(px, bool)
        and MIN_WIDTH <= px <= MAX_WIDTH
    )


def _effective_pref(user, tenant, table_id):
    """The pref that should apply for this user/tenant/table.

    Resolution order (highest wins):

      1. A *forced* tenant default (``user=NULL`` + ``forced=True``) - locks
         everyone; the user's own row is ignored while it's forced.
      2. The user's own row.
      3. An ordinary (unforced) tenant default.
      4. ``None`` so the client uses its discovered order.

    Returns ``(data, source, is_forced)`` - ``data`` is ``None`` only for
    the ``"none"`` source.
    """
    if tenant is None:
        return None, "none", False
    default = UserPreference.objects.filter(
        user__isnull=True, tenant=tenant, table_id=table_id
    ).first()
    if default is not None and default.forced:
        return default.data, "tenant_forced", True
    own = UserPreference.objects.filter(
        user=user, tenant=tenant, table_id=table_id
    ).first()
    if own is not None:
        return own.data, "user", False
    if default is not None:
        return default.data, "default", False
    return None, "none", False


def clean_layout(raw) -> dict | None:
    """A stored layout reduced to its known keys, or ``None`` when it is not a
    column layout at all. Tolerant: what a preset or an old row holds is read,
    never trusted to be well formed."""
    if not isinstance(raw, dict):
        return None
    out = {}
    for key in ("order", "hidden", "pinned"):
        val = raw.get(key)
        if val is None:
            continue
        if not isinstance(val, list):
            return None
        out[key] = [x for x in val if isinstance(x, str)]
    widths = raw.get("widths")
    if isinstance(widths, dict):
        out["widths"] = {k: v for k, v in widths.items() if _is_width(k, v)}
    if "order" not in out and "hidden" not in out:
        return None
    out.setdefault("order", [])
    out.setdefault("hidden", [])
    return out


def _presets_for(user, tenant):
    """The tenant's layout presets that apply to ``user``, best first:
    assigned to the user, then to one of their groups, then to everyone;
    within a level the lowest weight wins, then the name. One query."""
    from django.db.models import Case, Exists, IntegerField, OuterRef, Value, When

    from .models import LayoutPreset

    through_u = LayoutPreset.users.through
    through_g = LayoutPreset.groups.through
    by_user = Exists(
        through_u.objects.filter(layoutpreset_id=OuterRef("pk"), user_id=user.pk)
    )
    by_group = Exists(
        through_g.objects.filter(
            layoutpreset_id=OuterRef("pk"), group__user=user
        )
    )
    return (
        LayoutPreset.objects.filter(tenant=tenant)
        .annotate(by_user=by_user, by_group=by_group)
        .filter(Q(by_user=True) | Q(by_group=True) | Q(everyone=True))
        .annotate(
            level=Case(
                When(by_user=True, then=Value(0)),
                When(by_group=True, then=Value(1)),
                default=Value(2),
                output_field=IntegerField(),
            )
        )
        .order_by("level", "weight", "name")
        .only("id", "name", "layouts")
    )


def preset_for(user, tenant, table_id):
    """The layout preset that supplies ``user``'s default for ``table_id``
    (:func:`_presets_for` order). One query.
    """
    return _presets_for(user, tenant).filter(layouts__has_key=table_id).first()


def resolve_pref(user, tenant, table_id):
    """The column layout for this user/tenant/table, and where it came from.

    Resolution order (highest wins):

      1. A *forced* tenant default - locks everyone.
      2. The user's own saved layout.
      3. A layout preset assigned to the user, then to their groups, then to
         everyone (:func:`preset_for`).
      4. The ordinary tenant default published before presets existed.
      5. ``None`` - the table's built-in layout.

    Returns ``(data, source, is_forced, preset)``; ``preset`` is
    ``{"id", "name"}`` of the preset that supplies the user's *default* (what
    Reset returns to) even when their own layout wins, else ``None``. Two
    queries.
    """
    if tenant is None:
        return None, "none", False, None
    rows = list(
        UserPreference.objects.filter(tenant=tenant, table_id=table_id).filter(
            Q(user=user) | Q(user__isnull=True)
        )
    )
    default = next((r for r in rows if r.user_id is None), None)
    own = next((r for r in rows if r.user_id is not None), None)
    if default is not None and default.forced:
        return default.data, "tenant_forced", True, None
    preset = preset_for(user, tenant, table_id)
    preset_layout = clean_layout(preset.layouts.get(table_id)) if preset else None
    if preset_layout is None:
        preset = None
    info = {"id": str(preset.pk), "name": preset.name} if preset else None
    if own is not None:
        return own.data, "user", False, info
    if preset is not None:
        return preset_layout, "preset", False, info
    if default is not None:
        return default.data, "default", False, None
    return None, "none", False, None


@login_required
@require_http_methods(["GET", "PUT", "DELETE"])
def column_pref(request, table_id):
    tenant = _get_active_tenant(request)

    if request.method == "GET":
        # Every list page fetches its column prefs on load, including before a
        # tenant is selected (e.g. first login). Return the empty default with
        # 200 rather than 400 so first-load is clean - there are simply no
        # stored prefs yet.
        if tenant is None:
            return JsonResponse(
                {"source": "none", "data": None, "is_forced": False, "preset": None}
            )
        data, source, is_forced, preset = resolve_pref(
            request.user, tenant, table_id
        )
        return JsonResponse({
            "source": source, "data": data, "is_forced": is_forced,
            "preset": preset,
        })

    # Mutations still require an active tenant - there's nowhere to store them.
    if tenant is None:
        return JsonResponse({"error": "no active tenant"}, status=400)

    # Both PUT and DELETE mutate the user's own row - refuse while a forced
    # tenant default is in effect so the admin lock can't be worked around.
    forced_default = UserPreference.objects.filter(
        user__isnull=True, tenant=tenant, table_id=table_id, forced=True
    ).first()

    if request.method == "DELETE":
        UserPreference.objects.filter(
            user=request.user, tenant=tenant, table_id=table_id
        ).delete()
        return JsonResponse({"ok": True, "deleted": True})

    # PUT - save the user's row.
    if forced_default is not None:
        return JsonResponse(
            {"error": "layout is locked by a tenant administrator",
             "is_forced": True},
            status=409,
        )
    try:
        payload = _validate_payload(request.body)
    except ValueError as e:
        return HttpResponseBadRequest(str(e))
    # A page from before pins or widths existed does not send them. It must not
    # take them away: what is left out stays as the user has it now. To clear
    # them, send them empty.
    if not {"pinned", "widths"} <= payload.keys():
        now = clean_layout(resolve_pref(request.user, tenant, table_id)[0]) or {}
        payload = {
            **{k: now[k] for k in ("pinned", "widths") if k in now}, **payload,
        }
    obj, _ = UserPreference.objects.update_or_create(
        user=request.user, tenant=tenant, table_id=table_id,
        defaults={"data": payload},
    )
    return JsonResponse(
        {"ok": True, "source": "user", "data": obj.data, "is_forced": False}
    )


@login_required
@require_http_methods(["PUT", "DELETE"])
def column_pref_default(request, table_id):
    """Admin-only: publish or clear the tenant-wide default for a table.

    The PUT body may carry ``"forced": true`` alongside ``order`` / ``hidden``
    to lock the layout for every user in the tenant.
    """
    tenant = _get_active_tenant(request)
    if not can_manage_admin(request.user, tenant):
        return JsonResponse({"error": "needs admin access"}, status=403)
    if tenant is None:
        return JsonResponse({"error": "no active tenant"}, status=400)

    if request.method == "DELETE":
        UserPreference.objects.filter(
            user__isnull=True, tenant=tenant, table_id=table_id
        ).delete()
        return JsonResponse({"ok": True, "deleted": True})

    try:
        raw = json_body.loads(request.body or b"{}")
        if not isinstance(raw, dict):
            raise ValueError("body must be a JSON object")
        # ``{"forced": …}`` alone locks or unlocks what is published.
        lock_only = set(raw) == {"forced"} and UserPreference.objects.filter(
            user__isnull=True, tenant=tenant, table_id=table_id).first()
        payload = lock_only.data if lock_only else _validate_payload(request.body)
        forced = bool(raw.get("forced", False))
    except (ValueError, json.JSONDecodeError) as e:
        return HttpResponseBadRequest(str(e))
    obj, _ = UserPreference.objects.update_or_create(
        user=None, tenant=tenant, table_id=table_id,
        defaults={"data": payload, "forced": forced},
    )
    return JsonResponse(
        {"ok": True, "source": "default", "data": obj.data, "forced": obj.forced}
    )
