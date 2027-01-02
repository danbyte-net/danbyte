---
icon: lucide/layout-grid
---

# Floor plans API

The endpoints behind [floor plans](../../features/floor-plans.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has what that one can't say: the units, the
limits and the refusals.

**Units.** `x`, `y`, `width` and `height` are cells of the plan, `*_mm` is millimetres, and boxes on the map
are `[south, west, north, east]` in degrees.

**Permissions.** Reading needs *view* on floor plans (`floorplan`), writing needs *change*. Exceptions are in
the tables. Another tenant's plan, and one at a site you may not see, answers 404.

## Plans and floors {#floors}

A floor plan is `/api/floor-plan-stacks/`. Its floors are `/api/floor-plans/`.

| Call | What it does |
|---|---|
| `GET /api/floor-plan-stacks/` | Floor plans with their floors. Filters `site`, `location`, `site_wide=1`, `tag`, `search` |
| `POST`, `PATCH`, `DELETE /api/floor-plan-stacks/<id>/` | `name`, `description`, `site_id`, `location_id`, `aligned`, `tag_ids`. The site can't change later. Deleting takes every floor and needs *delete* on each |
| `POST /api/floor-plan-stacks/<id>/floors/` | Adds a floor: `name`, `position` (0 is lowest), `below`, `copy_from`, `same_footprint`, `copy_walls`, `copy_background` |
| `POST /api/floor-plan-stacks/<id>/reorder/` | `{"order": [floor ids, lowest first]}` |
| `POST /api/floor-plan-stacks/<id>/merge/` | `{"stacks": [ids]}`, at the same site. Two floors with one name answer 400 with `clashes` |
| `GET /api/floor-plans/` | Floors. Filters `stack`, `site`, `source` (the snapshots of a plan) |
| `POST /api/floor-plans/` | Without `stack_id`, makes a floor plan of its own with this one floor |
| `POST /api/floor-plans/<id>/move/` | `{"stack_id"}`, to another floor plan at the same site |
| `POST /api/floor-plans/<id>/split/` | `{"name"}`, makes the floor a floor plan of its own |
| `POST /api/floor-plans/<id>/clone/` | Copies the floor. Needs *add* |

- `location_id: null` means the whole site. `site_id` is only needed when neither `stack_id` nor
  `location_id` gives it.
- `elevation_mm` left empty on an aligned plan is worked out. `elevation` is the one in use. `slab_mm` is 300
  unless set. `align_dx`, `align_dy` (cells) and `align_rot` (degrees) are the offset of a level.
- Deleting the last floor deletes the floor plan.
- Deleting a plan that a live view shows answers 409 with `views`.

## Backgrounds and drawings {#backgrounds}

| Call | What it does |
|---|---|
| `POST /api/floor-plans/from-map/` | Makes a plan from a box of the map: `name`, `site_id`, `bbox`, `cell_mm` (50–5000, default 1000), `zoom`, `basemap`, `background_image`. Needs *add*. Answers `areas_created` and `outlines_skipped` |
| `POST /api/floor-plans/<id>/map/` | Sets the map: `image`, `basemap` (`map` or `sat`), `zoom`. `bbox` is needed on a plan without a geo anchor. `grid` and `offset` move or resize the frame, `keep_anchor=1` only grows or trims it |
| `DELETE /api/floor-plans/<id>/map/` | Removes the map and the geo anchor from every floor that shares it |
| `POST /api/floor-plans/<id>/background/` | `background_image` sets the picture, `clear=1` removes it |
| `POST /api/floor-plans/<id>/expand/` | `bbox` (must hold the present one), `version`, and optionally the new picture. Answers `expanded` with what moved |
| `POST /api/floor-plans/<id>/import-outlines/` | `{"dry_run": true}` lists the site's outlines that aren't areas yet, `{"apply": [ids]}` adds them |
| `GET /api/floor-plans/drawing-support/` | Whether the server takes DWG, and why not |
| `GET`, `POST`, `PATCH`, `DELETE /api/floor-plans/<id>/drawing/` | The CAD drawing. `POST` takes `file` and answers 202. `PATCH` takes `x_mm`, `y_mm` (±10,000,000), `rotation`, `opacity`, `hidden_layers`, `hide_text` |
| `POST /api/floor-plans/<id>/drawing/reprocess/` | Processes the file again |
| `POST /api/floor-plans/<id>/drawing/calibrate/` | `{"a": [x, y], "b": [x, y], "distance_mm": n}` in the drawing's units, 1–1,000,000 mm. `DELETE` clears it |
| `POST /api/floor-plans/<id>/drawing/units/` | `{"units": "m"}`: `mm`, `cm`, `m`, `in` or `ft`. `null` uses the file's |
| `POST /api/floor-plans/<id>/drawing/fit-grid/` | Optional `cell_mm`. 400 with `min_cell_mm` when the grid would be too large |
| `GET /api/floor-plans/<id>/drawing/loops/?x=&y=` | The smallest closed shape round a point, at most 200 corners. Needs *view* |
| `POST /api/floor-plans/<id>/drawing/render/` | A picture without the layers named. Needs *view*. 429 when 3 are already queued |

- A picture is PNG, JPEG or WebP, at most 20 MB, 8,192 pixels a side and 40 megapixels. The server never
  fetches map tiles: send the picture.
- `bbox` must be the grid's real size within 2 %. A frame that would cut an object answers 400 with its name.
- `version` is the plan's `updated_at` as you read it. A plan changed since then answers 409.
- `map_shown: null` is the default: shown, except on a basement.
- A drawing has `status` (`queued`, `ready`, `failed`), `error`, `layers`, `mm_per_unit` and `scale_source`
  (`calibration`, `override`, `units`, `assumed`). Calibrating before it is ready answers 409.
- `rendered_url` is an SVG in drawing units with one group per layer (`data-layer`). `transform_mm` places it
  on the plan in millimetres. For cells, divide by `cell_mm`.

## What is on a plan

| Call | What it does |
|---|---|
| `GET /api/floor-plans/<id>/contents/` | Everything drawn on the plan, without pages: `tiles`, `trays`, `walls`, `raised_floors`, `areas`, `labels`, `cable_paths`, `version` |
| `POST /api/floor-plans/<id>/bulk/` | Writes everything in one go, see below |
| `/api/floor-plan-tiles/`, `/api/floor-plan-trays/`, `/api/floor-plan-walls/`, `/api/floor-plan-raised-floors/`, `/api/floor-plan-areas/`, `/api/floor-plan-labels/` | One kind each, with `?floor_plan=<id>` |
| `GET /api/floor-plans/<id>/state/` | Live state of the tiles: monitoring, space, power, cooling |
| `GET /api/floor-plans/<id>/scene/` | What the 3D room draws. A cabinet has its cable `holes` |
| `GET /api/floor-plans/<id>/placeable/` | What can be placed. `q`, `kind`, `near_room`, `near_location`, `unplaced=1`, `gps=1`, `ids`, `limit` (50, at most 200) |
| `POST /api/floor-plans/<id>/assign-rooms/` | `{"dry_run": true}` lists objects that stand in another room's area, `{"apply": [{"kind", "id"}]}` sets their room. Needs *change* on each object |
| `POST /api/floor-plans/<id>/snap-all/` | Puts every tile on the grid. Racks and cabinets at their real size stay. `{"dry_run": true}` only counts |
| `GET /api/floor-plans/<id>/overlaps/` | The racks that overlap at their [real size](#real-size), and the tiles drawn at another size |
| `POST /api/floor-plans/<id>/fit-to-size/` | Gives tiles the [real size](#real-size) of their rack or cabinet |
| `POST /api/floor-plans/<id>/line-up/` | Puts a row of racks [side by side](#real-size) |
| `POST /api/floor-plans/<id>/back-link/` | The back button of an area or label: `kind`, `id`, `on`, `target_id`, `text`. Needs *change* on both plans |
| `PATCH /api/floor-plans/<id>/view-defaults/` | Changes some display settings and keeps the rest. `null` removes one. At most 64 KB in all |
| `/api/floor-tile-types/`, `/api/area-types/` | The catalogs |
| `/api/building-materials/` | What walls and ceilings are [made of](../../features/floor-plans/rooms.md#materials): `name`, `texture`, `color`, `thickness_mm` (5 to 5,000, or `null`). A wall takes `material_id`, a floor plan `wall_material_id`, `ceiling_material_id`, `ceiling_color` and `ceiling_thickness_mm` |

### Racks at their real size {#real-size}

`fit-to-size/` and `line-up/` do what the buttons in the editor do. Both need *change* on the plan, write all tiles or none,
and take `{"dry_run": true}` to only answer the new places.

```json
POST /api/floor-plans/<id>/line-up/
{"tiles": ["<tile id>"], "keep": "start", "gap_mm": 0, "dry_run": true}
```

| Key | What it is |
|---|---|
| `tiles` | One tile stands for the row it is in. Several are the row, and must face the same way. At most 500 |
| `keep` | What stays in place: `start` (the left end, or the top one of a row that runs up and down), `middle` or `end` |
| `gap_mm` | Between two racks, 0 to 2000 |

It answers `tiles`, each with `x`, `y`, `width`, `height`, `orientation` and `moved`, and `in_the_way`, each with `kind`
(`tile`, `wall`, `door` or `edge`), `id`, `name` and the `tile` of the row that meets it. A row past the edge of the plan is
refused, and on a grid plan one that lands on another tile.

`fit-to-size/` takes `{"tiles": [...]}` and keeps the middle of each tile. A tile whose width or depth isn't known is refused.

`overlaps/` needs *view*. It answers `overlaps`, each with two `tiles` and `overlap_mm`, and `other_size`, each with `width`
and `height` as drawn and `real_width` and `real_height` in cells. Racks without a known size are left out.

`contents/` (under `linked`), `placeable/` and `scene/` (under `rack`) give a rack's `reach_mm` beside its size:
`{"left_mm": 156, "right_mm": 156}` is how far its cable managers stand past its own width, seen from its front. It is 0 where
they are inside, and `null` for a rack without a known width and for anything else. `line-up/` leaves that room between the
racks, and `overlap_mm` counts it. To change it, hide or add the rack's [pathways](racks.md#pathways).

To place a rack at its real size, send `x`, `y`, `width` and `height` with up to 3 decimals. On a grid plan only tiles linked to
a rack or cabinet take parts of a cell.

### Write everything in one go {#bulk}

`POST /api/floor-plans/<id>/bulk/` is what **Save** sends. Every key is optional, and all of it is written or
none.

```json
{
  "tiles": {"create": [], "update": [{"id": "…", "version": "…"}], "delete": ["…"]},
  "areas": {}, "labels": {}, "walls": {}, "raised_floors": {}, "trays": {},
  "cable_paths": {"upsert": [], "delete": []},
  "cables": {"create": []}
}
```

- At most 5,000 operations, 256 cable routes, 256 new cables and 64 new trays.
- `version` is the row's `updated_at`. A row changed since then answers 409 with `conflicts`, and nothing is
  written. Without it, the last one to save wins.
- A new area, tray or cable can carry a `key`, which other rows in the same call can name.
- Walls, raised floors and trays need their own *add*, *change* or *delete*. New cables need *add* on cables
  and a status marked planned.

### Lanes of cable trays {#tray-lanes}

Everything the [lane editor](../../features/floor-plans/cables.md#tray-lanes) does is one of these calls, with the
rights on trays: *view* to read, *change* to write.

| Call | What it does |
|---|---|
| `GET /api/floor-plan-trays/<id>/run/` | The run the tray belongs to: `trays` with their size, lanes, cables and fill, `lane_sets`, `cables`, `version` |
| `PUT /api/floor-plan-trays/<id>/run/` | Writes the lanes, sizes and cables placed by hand of the whole run, all or none |
| `GET /api/floor-plan-trays/<id>/layout/` | Each cable's lane, bundle and place in mm, and how full each lane is |
| `POST /api/floor-plan-trays/<id>/move-cables/` | Moves cables by hand |
| `/api/tray-lane-sets/` | The lanes of all runs, with `?site=` and `?floor_plan=`. Needs rights on cable tray lanes, and to write also *change* on the trays |

```json
{
  "version": "…",
  "lanes": [
    {"name": "Power", "width_mm": 90, "takes": ["power"], "lay": "side", "divider": true},
    {"name": "Data", "width_mm": 210, "takes": ["others"], "lay": "round", "bundle_size": 24, "divider": true}
  ],
  "trays": [{"id": "…", "width_mm": 300, "side_height_mm": 60}]
}
```

### Cable trays {#cable-trays}

| Call | What it does |
|---|---|
| `GET /api/floor-plan-trays/` | The trays of all floor plans. Filters `floor_plan`, `site`, `tray_type`, `search` |
| `GET /api/floor-plan-trays/fill/?ids=<id>,<id>` | How full each tray is: `full_percent` of its fullest lane, and `too_full`. At most 200 |
| `POST /api/floor-plan-trays/bulk-update/` | `{"ids", "fields"}` |

`floor_plan` is null on a tray whose plan you can't view.

### Tray types {#tray-types}

| Call | What it does |
|---|---|
| `/api/tray-types/` | [Tray types](../../dcim/tray-types.md). Filters `search`, `usable_at=<site>` and `default_for=<floor plan>`, the one a new tray there gets |
| `POST /api/tray-types/<id>/apply/` | Gives the trays of the type what it has now. `{"trays": ["…"], "dry_run": true}`. Without `trays`, those with nothing changed by hand |

```json
{"name": "Overhead basket 300", "level": "overhead", "width_mm": 300, "side_height_mm": 60,
 "lanes": [{"name": "Power", "width_mm": 90, "takes": ["power"], "lay": "side", "divider": true},
           {"name": "Data", "width_mm": 210, "takes": ["others"], "lay": "round", "bundle_size": 24}],
 "is_default": true}
```

On a tray, `tray_type_id` sets the type and copies its values. Fields in the same request win over those of the type.

- A new tray without `tray_type_id` gets the default type. With `null` it gets none.
- The run gets the lanes of the type when it has none. `"replace_lanes": true` replaces those it has.

- `takes` is any of `power`, `copper`, `fiber` and `others`, each in one lane only. `tag` is the id of a tag and comes first.
- `lay` is `side`, `round` or `loose`. `width_mm: null` is an equal share.
- Send a lane with its `id` to keep the cables in it. `lanes: []` takes the lanes off.
- `bundles` in a lane is its bundles in order: `id`, `name` and `fill`, true when Danbyte may fill it up.
- A tray's `lanes` are the ones it has, as `{"id" or "name", "width_mm"}`. An empty list means all of the run's. A
  lane with `"optional": true` is only on trays that list it.
- `placed` is the cables placed by hand: `cable`, `tray` (`null` for the whole run), `lane`, `bundle`. Left out,
  they stay as they are.
- `dry_run: true` answers how many trays would change, and writes nothing. An old `version` answers 409.

To move cables, send `{"cables": ["…"], "lane": "Data", "bundle": "new", "apply": "run"}`. `bundle` is a number, an
id or `"new"`. `apply` is `run`, `onward` or `tray`. `"lane": null` gives the cables back to automatic.

### Fields worth knowing

| Kind | Rules |
|---|---|
| Tiles | On a grid, whole cells and `orientation` 0, 90, 180 or 270. On a free plan, any. A tile needs `tile_type_id`, `role_type_id` or a link. `display` is `icon` or `photo`. A second tile for one device, rack or cabinet on a floor is refused |
| Mounting of a tile | `mount` is `floor`, `wall`, `ceiling` or `tray`. `mount_height_mm` only on a wall, `mount_drop_mm` under a ceiling or a tray, `mount_tray_id` and `mount_side` (`under`, `left`, `right`, seen along the tray's points) on a tray, `mount_tilt` 0–90. `height_above_floor_mm` is read only. A tray on another plan, a field that doesn't fit and a drop through the floor are refused. Only devices can be mounted |
| Aim of a camera | `aim_pan`, `aim_tilt` and `aim_roll` on a tile, in degrees. Null is as the model comes. Only the joints its device's model has, and within their limits. Another device on the tile clears them. `linked.camera` is read only and has the joints and lenses |
| View of a camera set by hand | `fov_deg` or `fov_ptz` on a tile is used instead of the lens. With both empty, the lens counts. `fov_distance` is the reach in cells either way |
| Roles and tile types | `default_mount` is empty, `wall` or `ceiling` |
| Areas | `shape` `rect` or `polygon` (3–200 points that don't cross). `room_id` or `location_id`, not both. `area_type_id` only without them |
| Labels | `text` 1–500 characters, `font_mm` 20–5000 (default 300) |
| Walls | `points` 2–256, `thickness_mm` 20–2000, `openings` as `{"seg", "from", "to", "height_mm", "hinge", "side"}` |
| Raised floors | A box in whole cells, or `points` (3–500). They can't overlap |
| Trays | `cable_ids` sets the cables you can see. The others stay. Each one added or removed needs *change* on that cable |
| Areas and labels | `opens_id` is a floor plan you may see, never the same one |
| Risers | `riser`, `riser_to_id` (empty unpairs) and `riser_height_mm` on a tile |

To switch a plan back to the grid with `layout_mode: "grid"`, every tile but those of racks and cabinets must already be on whole cells.

## Cables and routes

| Call | What it does |
|---|---|
| `GET /api/floor-plans/<id>/cable-paths/` | The cables on the plan with their ends, trays and stored route (`path`). `hidden_count` counts those you may not see |
| `GET /api/floor-plans/<id>/cable-panel/<cable id>/` | One cable with both ends in full |
| `POST /api/floor-plans/<id>/route/` | A route between two objects. Nothing is stored |
| `POST /api/floor-plans/<id>/cable-plan/` | Proposes routes for `cable_ids` (at most 256) or the cables of `objects` (at most 64), against unsaved changes. Nothing is stored |
| The same with `"mode": "new"` | Proposes new cables from `source` to `targets` (at most 64 each): `family` `data`, `console` or `power`, `per_target` 1–8 |
| `GET /api/floor-plans/<id>/cable-plan/ports/` | Free ports of a `device` that fit the port in `for` |
| `POST /api/cables/<id>/auto-route/` | Routes a cable and stores it. A length somebody typed stays unless `overwrite` is true. Needs *change* on the cable |
| `GET`, `PUT /api/cables/<id>/routing/` | The trays a cable uses on a plan: `floor_plan`, `tray_ids` in order. An empty list is point to point |
| `GET /api/floor-plans/<id>/risers/` | Risers on other floors of the site |
| `GET`, `POST /api/floor-plan-tiles/<id>/through/` | The levels a riser goes through. `POST {"floors": [ids]}` adds and removes them |

- A route is measured on the server. Lengths and tray spans in the call are ignored.
- `reachable: false` means that the trays don't connect the ends. The trays stay assigned, and no route is
  stored.
- `stale` is true when a tile, tray or device moved since the route was stored.
- `length_source` is empty for a length somebody typed and `computed` for one from a route. To replace a typed
  one in `bulk/`, send `replace_length`.
- A route through a riser writes one part on each floor and needs *change* on both.

## Panels and settings

| Call | What it does |
|---|---|
| `GET /api/floor-plans/<id>/tile-panel/<tile id>/` | The panel of a device, rack or cabinet. `?device=<id>` for one in it |
| `GET /api/floor-plans/<id>/callouts/` | The lines of each callout |
| `/api/panel-layouts/` | The panel layouts, at most 80 fields and 3 in the callout. `catalog/` lists the fields. Tenant administrators only |
| `GET`, `PUT /api/deployment/floorplan-popover/` | The rows of the tile pop-up |

## Snapshots {#snapshots}

| Call | What it does |
|---|---|
| `POST /api/floor-plans/<id>/snapshot/` | `name`, `mode` (`copy` or `view`), `target` (`plan` or `floor`), and `crop` `{x, y, w, h}` or `area_id` with `margin` (0–50). Answers `crossing`, the objects that crossed the edge. Needs *add* |
| `POST /api/floor-plans/<id>/unlink/` | Makes a live view a copy |

- A live view reads and writes the rows of its source, in the cells of the view. It has no background, grid or
  scale of its own, and `background/`, `snap-all/`, `fit-to-size/`, `line-up/` and the drawing's writes are refused.
- To write one row through a view, add `?via=<view id>` to that row's endpoint. A row that crosses the edge
  (`crosses_edge`) can only be changed on the source.

## Export

| Call | What it does |
|---|---|
| `POST /api/floor-plans/<id>/export/pdf/` | One sheet from the plan's SVG |
| `POST /api/floor-plans/<id>/export/report/` | The report. `scope` `view`, `floor`, `area` or `building`, `include`, `paper`, `cables`, `trace` |
| `POST /api/floor-plans/<id>/export/report/tables/` | Its tables as JSON |
| `GET /api/floor-plans/<id>/cable-schedule/` | The cable schedule, `?group=room` or `tray` |
| `POST /api/floor-plans/<id>/cable-schedule/pdf/` | The schedule as PDF |
| `GET /api/floor-plans/<id>/cable-schedule/closeups/` | The close-up pages the PDF will have |

`?print=1` on a PDF answers `{"url"}`, a link that works for five minutes. A PDF takes a request of at most
10 MB, 30 seconds and 24 sheets, one at a time for each user. The drawing itself comes from the browser as SVG,
so a script gets the tables, not the drawing.

## What you may not see {#hidden}

- A tile whose object you may not see reads `linked: {"id": null, "name": "Hidden", "hidden": true}`. It can be
  moved, and saving it without `link_id` keeps its link.
- A cable end on a device you may not see reads `{"device": null, "port": null, "hidden": true}`.
- A cable you may not see is left out and counted in `hidden_count` or `hidden_cable_count`.
- A target of `opens_id` you may not see reads `opens: null` with `opens_hidden: true`.

## Object types in permissions

`floorplan` (plans, floors and tiles), `floortiletype`, `floorplanarea`, `floorplanlabel`, `areatype`, `buildingmaterial`,
`floorplanwall`, `floorplantray`, `floorplanraisedfloorarea` and `floorplancablepath`. Drawings and floor plans
(`floorplanstack`) follow `floorplan`. A person with a site role can read area types and building materials but not change them.
