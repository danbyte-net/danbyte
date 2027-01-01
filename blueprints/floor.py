"""Floor plans, racks on them and trays (docs/architecture/blueprints.md).

What a blueprint adds to the API here: the size a rack takes on the plan,
the refusal of a place outside it, what else stands at that place, and a
cable's route. Everything is written through the types' own viewsets.
"""
from __future__ import annotations

from rest_framework.exceptions import ValidationError

from auth_api.rbac import ViewableRows

#: The way a rack's front faces → the tile's orientation.
FACES = {"up": 0, "right": 90, "down": 180, "left": 270}
#: Places are kept to 0.001 cell.
SLACK = 0.005


def facing(orientation) -> str:
    """The word for a tile's orientation; another angle in degrees."""
    return next((w for w, deg in FACES.items() if deg == orientation), f"{orientation}°")


def points_text(points) -> str:
    """Points as a blueprint writes them: ``2,4; 10,4``."""
    return "; ".join(f"{x:g},{y:g}" for x, y in points or [])


class Viewable(ViewableRows):
    """A tile is called after its rack and its floor plan, so who may not
    view those doesn't read its name either."""

    def prime(self, slug, pks) -> None:
        super().prime(slug, pks)
        if slug != "floorplantile":
            return
        from api.models import FloorPlanTile

        seen = self._seen[slug]
        asked = self.__dict__.setdefault("_asked", set())
        shown = {pk for pk in pks if seen.get(pk) and pk not in asked}
        asked |= shown
        if not shown or (self.sees_every("rack") and self.sees_every("floorplan")):
            return
        rows = list(FloorPlanTile.objects.filter(pk__in=shown)
                    .values_list("pk", "rack_id", "floor_plan_id"))
        self.prime("rack", [r for _, r, _ in rows])
        self.prime("floorplan", [p for _, _, p in rows])
        for pk, rack, plan in rows:
            seen[pk] = self.may_view("rack", rack) and self.may_view("floorplan", plan)


def _outside(plan, what) -> ValidationError:
    return ValidationError({"detail": (
        f"{what} is outside the floor plan: {plan.name} is {plan.grid_width} × "
        f"{plan.grid_height} cells.")})


def tile_body(plan, rack, x, y, turn) -> dict:
    """The place of ``rack`` on ``plan``: at its real size, as the editor
    places it, or one cell when its width or depth isn't known."""
    from api.rack_rows import quarter
    from api.real_size import cells, footprint_mm

    size = footprint_mm("rack", rack)
    w, h = (cells(v, plan.cell_mm) for v in size) if size else (1, 1)
    if quarter(turn) % 180:
        w, h = h, w
    if min(x, y) < 0 or x + w > plan.grid_width + SLACK or y + h > plan.grid_height + SLACK:
        raise _outside(plan, f"{rack.name} at {x:g}, {y:g}, {w:g} × {h:g} cells,")
    return {"x": x, "y": y, "width": w, "height": h, "orientation": turn}


def check_points(plan, points) -> None:
    """Refuse a tray that leaves the plan."""
    for x, y in points:
        if min(x, y) < 0 or x > plan.grid_width or y > plan.grid_height:
            raise _outside(plan, f"The point {x:g},{y:g}")


def route(plan, cable) -> None:
    """Run ``cable`` over the trays of ``plan``, as Auto-route does."""
    from api.cable_routing import NoRoute, auto_route

    try:
        auto_route(plan, cable)
    except NoRoute as exc:
        raise ValidationError({"floor_plan": f"{str(exc)[:-1]} ({plan.name})."}) from None
    cable.refresh_from_db()


def routed(plan, cable) -> bool:
    """Whether ``cable`` has a route on ``plan``, or needs none there."""
    from api.cable_routing import PlanRouter

    if cable.floor_plan_paths.filter(floor_plan=plan).exists():
        return True
    router = PlanRouter(plan)
    ends = router.ends(cable)
    return bool(ends["A"] and ends["B"]) and router.route(cable) is None


def checks(request, tenant, made, *, show_new_ids=False) -> list[dict]:
    """What the racks a run placed stand in: another tile, a wall, a door, or
    past the edge of a plan an upgrade made smaller. As a check of the rack
    (:mod:`blueprints.parts`)."""
    from api import rack_rows
    from api.floor_plan_rows import Floor
    from api.models import FloorPlan, FloorPlanTile
    from auth_api import rbac

    from .parts import HIDDEN, _check

    placed = {o.pk for o in made if isinstance(o, FloorPlanTile)}
    whole = {o.pk for o in made if isinstance(o, FloorPlan)}
    new = {o.pk for o in made}
    plans = FloorPlan.objects.filter(tenant=tenant, pk__in=whole | {
        o.floor_plan_id for o in made if isinstance(o, FloorPlanTile)})
    out = []
    for plan in plans.order_by("name", "pk"):
        floor = Floor(plan, rbac.restrict_queryset(
            plan.tiles.select_related("rack__rack_type", "tile_type"), request.user, tenant,
            "floorplantile", "view"), request.user, tenant)
        walls = [rack_rows.Wall(str(w.pk), w.points or [], w.thickness_mm, w.openings or [])
                 for w in rbac.restrict_queryset(plan.walls.all(), request.user, tenant,
                                                 "floorplanwall", "view")]
        said = set()
        for key, tile in floor.tiles.items():
            if tile.rack_id is None or not (plan.pk in whole or tile.pk in placed):
                continue
            hidden = floor.links.hidden(tile)
            ref = {"id": str(tile.rack_id) if not hidden and (
                       show_new_ids or tile.rack_id not in new) else None,
                   "name": HIDDEN if hidden else tile.rack.name}
            others = [t for k, t in floor.items.items() if k != key and floor.solid(k)]
            for met in rack_rows.in_the_way([], [floor.items[key]], others, walls, floor.cell,
                                            (plan.grid_width, plan.grid_height)):
                pair = frozenset((key, met["id"]))
                if met["kind"] == "tile" and pair in said:
                    continue
                said.add(pair)
                if met["kind"] == "edge":
                    text = f"Outside the floor plan {plan.name}"
                else:
                    where = (f"On top of {floor.name(met['id'])}" if met["kind"] == "tile"
                             else f"Stands in a {met['kind']}")
                    text = f"{where} on {plan.name}"
                out.append(_check(ref, "floor_plan", "warning", text))
    return out


def gained(kind, obj, ours: set) -> list[str]:
    """What a floor plan or a tray holds that the blueprint did not make, as
    counts: the names may be of things the reader can't see."""
    def count(qs, one, many=None):
        n = qs.exclude(pk__in=ours).count()
        return [f"{n} {(many or one + 's') if n > 1 else one}"] if n else []

    if kind == "tray":
        return [*count(obj.cables.all(), "cable"),
                *count(obj.mounted_tiles.all(), "mounted device")]
    return [
        *count(obj.tiles.all(), "tile"), *count(obj.trays.all(), "tray"),
        *count(obj.walls.all(), "wall"), *count(obj.areas.all(), "area"),
        *count(obj.labels.all(), "label"),
        *count(obj.raised_floor_areas.all(), "raised floor"),
        *(["a drawing"] if getattr(obj, "drawing", None) else []),
        *count(obj.snapshots.filter(kind="view"), "live view"),
        *count(obj.linked_from_tiles.all(), "tile that opens it", "tiles that open it"),
    ]


__all__ = ["FACES", "Viewable", "check_points", "checks", "facing", "gained", "points_text",
           "route", "routed", "tile_body"]
