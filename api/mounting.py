"""How a floor-plan tile's device is mounted: on the floor, on a wall, under
the ceiling, or under or on the side of a cable tray.

A tile stores the mounting and, for the ceiling and a tray, the length of the
pole (``mount_drop_mm``); its height above the finished floor is worked out
here, so it follows when the ceiling or the tray is given another height.
``frontend/src/components/floorplan/mounting.ts`` is the same arithmetic.
"""
from __future__ import annotations

import math

from .pathfinding import DEFAULT_PLENUM_MM, tray_elevation_mm, underfloor_plenum_mm

#: A device on a wall with no height of its own.
WALL_HEIGHT_MM = 2400
#: The tile fields a mounting is stored in.
MOUNT_FIELDS = (
    "mount", "mount_height_mm", "mount_drop_mm", "mount_tray_id", "mount_side", "mount_tilt",
)


def tray_height_mm(tray, plan) -> float:
    """``tray``'s height above the finished floor on ``plan``."""
    plenum = float(DEFAULT_PLENUM_MM)
    if tray.level == "underfloor" and tray.elevation_mm is None:
        from .raised_floor_geometry import outline_of

        plenum = underfloor_plenum_mm(
            [(outline_of(r), r.plenum_mm) for r in plan.raised_floor_areas.all()],
            tray.points,
        )
    return tray_elevation_mm(tray.level, tray.elevation_mm, plan.ceiling_mm, plenum)


def anchor_height_mm(tile, plan, tray_height=None) -> float | None:
    """The height of what the device is fixed to: the ceiling, the tray, or
    the place on the wall. None on the floor. ``tray_height`` answers for the
    tile's tray without reading it."""
    if tile.mount == "wall":
        if tile.mount_height_mm is not None:
            return float(tile.mount_height_mm)
        return float(min(WALL_HEIGHT_MM, plan.ceiling_mm))
    if tile.mount == "tray" and tile.mount_tray_id:
        if tray_height is None:
            tray_height = tray_height_mm(tile.mount_tray, plan)
        return float(tray_height)
    # A tray gone without its devices being released reads as the ceiling.
    if tile.mount in ("ceiling", "tray"):
        return float(plan.ceiling_mm)
    return None


def pole_mm(tile) -> float:
    """The length of the pole a hanging device is on, 0 without one."""
    if tile.mount == "ceiling" or (tile.mount == "tray" and tile.mount_side == "under"):
        return float(tile.mount_drop_mm or 0)
    return 0.0


def device_height_mm(tile, plan, tray_height=None) -> int | None:
    """The device's height above the finished floor: the end of its pole,
    or where it is fixed. None on the floor; never below the floor."""
    at = anchor_height_mm(tile, plan, tray_height)
    if at is None:
        return None
    return round(max(0.0, at - pole_mm(tile)))


# ─── along a tray ───────────────────────────────────────────────────────────


def nearest_on(points, p) -> tuple[int, float, tuple[float, float]] | None:
    """The place on a polyline nearest ``p``: ``(segment, share of it, point)``."""
    best = None
    for i, (a, b) in enumerate(zip(points or [], (points or [])[1:], strict=False)):
        dx, dy = b[0] - a[0], b[1] - a[1]
        len2 = dx * dx + dy * dy
        t = 0.0 if len2 < 1e-12 else max(
            0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2)
        )
        q = (a[0] + t * dx, a[1] + t * dy)
        d = math.hypot(p[0] - q[0], p[1] - q[1])
        if best is None or d < best[0] - 1e-9:
            best = (d, i, t, q)
    return best and best[1:]


def moved_with_tray(old, new, centre) -> tuple[float, float]:
    """Where ``centre`` goes when its tray's points change from ``old`` to
    ``new``: the same share of the same segment, or - points were added or
    taken out - the nearest place on the tray as it is now."""
    at = nearest_on(old, centre)
    if at is None:
        return centre
    seg, t, q = at
    if len(old) == len(new):
        a, b = new[seg], new[seg + 1]
        to = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
    else:
        hit = nearest_on(new, q)
        if hit is None:
            return centre
        to = hit[2]
    return (centre[0] + to[0] - q[0], centre[1] + to[1] - q[1])


def follow_tray(tray, old_points, skip=()) -> list:
    """Move the tiles mounted on ``tray`` with it, after its points changed
    from ``old_points``. ``skip``: ids of tiles placed by the same save. On a
    grid plan a tile lands on whole cells; 3D draws the device on the tray."""
    if list(old_points or []) == list(tray.points or []):
        return []
    plan = tray.floor_plan
    out = []
    for t in tray.mounted_tiles.filter(mount="tray").exclude(pk__in=list(skip)):
        cx, cy = moved_with_tray(
            old_points, tray.points, (t.x + t.width / 2, t.y + t.height / 2)
        )
        x, y = cx - t.width / 2, cy - t.height / 2
        x = max(0.0, min(x, plan.grid_width - t.width))
        y = max(0.0, min(y, plan.grid_height - t.height))
        if plan.layout_mode == "free":
            x, y = round(x, 3), round(y, 3)
        else:
            x, y = float(math.floor(x + 0.5)), float(math.floor(y + 0.5))
        if (x, y) != (t.x, t.y):
            t.x, t.y = x, y
            t.save(update_fields=["x", "y", "updated_at"])
            out.append(t)
    return out


def ceiling_from_tray(tile, tray, plan) -> dict:
    """The mounting that keeps ``tile`` at its height once ``tray`` is gone:
    under the ceiling, on a pole as long as the difference."""
    at = device_height_mm(tile, plan, tray_height_mm(tray, plan))
    drop = max(0, round(plan.ceiling_mm - (at or 0)))
    return {
        "mount": "ceiling", "mount_tray_id": None, "mount_side": "under",
        "mount_height_mm": None, "mount_drop_mm": drop or None,
    }


def release_tray(tray) -> list:
    """Hang the devices of a tray about to be deleted under the ceiling."""
    out = []
    for t in tray.mounted_tiles.filter(mount="tray"):
        for k, v in ceiling_from_tray(t, tray, tray.floor_plan).items():
            setattr(t, k, v)
        t.save()
        out.append(t)
    return out


def _tray_going(sender, instance, origin=None, **kwargs):
    # Deleted with its whole plan: the tiles go too.
    from django.db.models import QuerySet

    model = origin.model if isinstance(origin, QuerySet) else type(origin)
    if origin is None or model is sender:
        release_tray(instance)


# ── A device put in a rack or a cabinet ────────────────────────────────────
#
# It stands where that stands, so its own tile goes: one device, one place.
# Only when it goes in - a tile drawn for a device already in a rack stays.


def _device_going_in(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._off_plans = False
    if raw or instance._state.adding or not (instance.rack_id or instance.cabinet_id):
        return
    if update_fields is not None and not {
        "rack", "rack_id", "cabinet", "cabinet_id"
    } & set(update_fields):
        return
    if not instance.floor_tiles.exists():
        return
    old = sender.objects.filter(pk=instance.pk).values_list("rack_id", "cabinet_id").first()
    instance._off_plans = old is not None and not any(old)


def _device_went_in(sender, instance, **kwargs):
    if not getattr(instance, "_off_plans", False):
        return
    instance._off_plans = False
    put_in(instance, instance.rack or instance.cabinet)


def put_in(device, where) -> None:
    """Take ``device`` off every plan it is placed on, now that it is in the
    rack or cabinet ``where``. A tile with a type of its own stays as that,
    linked to nothing."""
    from audit.context import cause

    with cause(f"{device.name} was put in {where}"):
        for t in device.floor_tiles.all():
            if t.tile_type_id is None:
                t.delete()
                continue
            t.device = None
            t.link_kind = ""
            # The aim was that camera's.
            t.aim_pan = t.aim_tilt = t.aim_roll = None
            t.save(update_fields=[
                "device", "link_kind", "aim_pan", "aim_tilt", "aim_roll", "updated_at"])


def connect_signals() -> None:
    from django.db.models.signals import post_save, pre_delete, pre_save

    from .models import Device, FloorPlanTray

    pre_delete.connect(_tray_going, sender=FloorPlanTray, dispatch_uid="mounting.tray_going")
    pre_save.connect(_device_going_in, sender=Device, dispatch_uid="mounting.device_going_in")
    post_save.connect(_device_went_in, sender=Device, dispatch_uid="mounting.device_went_in")


# ── A view set by hand ─────────────────────────────────────────────────────
#
# A camera whose field of view was set by hand on the plan looks there: its
# joints are turned to it when it is drawn (floorplan/hand-view.ts). The
# device's page has no plan, so it is told where that is from the mounting.
# The same arithmetic as floorplan/mount-frame.ts.

#: A camera's reach when the plan has none (cells), a wall's thickness and how
#: far past the tile's edge a wall may be and still carry it (mm).
FOV_REACH = 3
WALL_THICKNESS_MM = 100
WALL_REACH_MM = 400


def _bearing(dx: float, dy: float) -> float:
    """Plan degrees: 0 is up, clockwise."""
    return math.degrees(math.atan2(dx, -dy)) % 360


def wall_thickness_mm(wall, plan) -> float:
    """A wall's own thickness, else its material's (its own or the plan's)."""
    material = wall.material or plan.wall_material
    return wall.thickness_mm or (material and material.thickness_mm) or WALL_THICKNESS_MM


def _wall_bearing(tile, plan) -> float | None:
    """The way the wall behind ``tile`` faces, None without one in reach."""
    cell = float(plan.cell_mm)
    centre = (tile.x + tile.width / 2, tile.y + tile.height / 2)
    rad = math.radians(tile.orientation)
    front = (math.sin(rad), -math.cos(rad))
    depth = tile.width if round(tile.orientation / 90) % 2 else tile.height
    best = None
    for wall in plan.walls.select_related("material"):
        hit = nearest_on(wall.points, centre)
        if hit is None:
            continue
        seg, _, at = hit
        off = (centre[0] - at[0], centre[1] - at[1])
        d = math.hypot(*off) * cell
        half = wall_thickness_mm(wall, plan) / 2
        if d > half + depth * cell / 2 + WALL_REACH_MM:
            continue
        a, b = wall.points[seg], wall.points[seg + 1]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 1e-9:
            continue
        n = (-(b[1] - a[1]) / length, (b[0] - a[0]) / length)
        side = off[0] * n[0] + off[1] * n[1]
        ahead = front[0] * n[0] + front[1] * n[1]
        # On the side the tile is; inside the wall, on the side it looks to.
        if (side if abs(side) * cell > half else ahead) < 0:
            n, ahead = (-n[0], -n[1]), -ahead
        score = d / 1000 - 0.25 * ahead
        if best is None or score < best[0]:
            best = (score, _bearing(*n))
    return best and best[1]


def front_bearing(tile, plan) -> float:
    """The plan degrees ``tile``'s device faces: out of its wall or its
    tray's side, else the tile's own front."""
    if tile.mount == "wall":
        out = _wall_bearing(tile, plan)
        if out is not None:
            return out
    if tile.mount == "tray" and tile.mount_tray_id and tile.mount_side in ("left", "right"):
        points = tile.mount_tray.points
        hit = nearest_on(points, (tile.x + tile.width / 2, tile.y + tile.height / 2))
        if hit is not None:
            a, b = points[hit[0]], points[hit[0] + 1]
            s = 1 if tile.mount_side == "left" else -1
            return _bearing(s * (b[1] - a[1]), -s * (b[0] - a[0]))
    return float(tile.orientation)


def hand_view(tile, plan) -> dict | None:
    """Where a view set by hand is: degrees clockwise from the device's front,
    and degrees below level to the middle of its reach. None for a camera
    that shows its lens's view, or all round."""
    if tile.fov_deg is None or tile.fov_ptz:
        return None
    reach = (tile.fov_distance or FOV_REACH) * plan.cell_mm
    height = device_height_mm(tile, plan) or 0
    turn = ((tile.fov_direction or 0) - front_bearing(tile, plan)) % 360
    return {
        "turn": round(turn, 1),
        "down": round(math.degrees(math.atan2(height, reach / 2)), 1),
    }


def pose_on_plan(device, user, tenant) -> dict | None:
    """How ``device`` hangs and where it is aimed on the floor plan it is
    placed on, for its own page's 3D model; None when it is on none the
    reader may see. On several: the one saved last. It names neither the plan
    nor the tray."""
    from auth_api import rbac

    from .models import FloorPlan, FloorPlanTile

    # A plan's tiles, not a live view's: those are the plan's own.
    tiles = FloorPlanTile.objects.filter(
        device=device, floor_plan__tenant=tenant, floor_plan__kind="plan",
    )
    if user is not None:
        tiles = rbac.restrict_queryset(tiles, user, tenant, "floorplantile", "view").filter(
            floor_plan__in=rbac.restrict_queryset(
                FloorPlan.objects.filter(tenant=tenant), user, tenant, "floorplan", "view"))
    tile = tiles.select_related("floor_plan", "mount_tray").order_by("-updated_at", "id").first()
    if tile is None:
        return None
    return {
        **{f: getattr(tile, f) for f in (
            "mount", "mount_side", "mount_drop_mm", "mount_tilt",
            "aim_pan", "aim_tilt", "aim_roll",
        )},
        "view": hand_view(tile, tile.floor_plan),
    }
