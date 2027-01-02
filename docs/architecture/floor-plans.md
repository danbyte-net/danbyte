---
icon: lucide/layout-grid
---

# Floor plans: how it works

How [floor plans](../features/floor-plans.md) are built, with the numbers and the reasons. For developers of Danbyte. Names in
parentheses are modules: `api/…` in the backend, the others in `frontend/src/components/floorplan/` and `…/floorplan3d/`.

## The model

| Model | What it is |
|---|---|
| `FloorPlanStack` | A floor plan as the user sees it: a building or a hall |
| `FloorPlan` | One floor of it, ordered by `floor_order`. Its endpoint kept the name `/api/floor-plans/` when stacks came, so that older scripts work |
| `FloorPlanTile`, `FloorPlanTray`, `FloorPlanWall`, `FloorPlanRaisedFloorArea`, `FloorPlanArea`, `FloorPlanLabel` | What is drawn on a floor |
| `FloorPlanMap` | A site map snapshot. One row for all aligned floors of a building |
| `FloorPlanDrawing` | A CAD file and its rendered SVG |
| `FloorPlanCablePath` | A stored route |

- Coordinates are cells of the plan, kept to 0.001 cell. `cell_mm` gives the scale. In pixels a cell is 40 (`CELL`).
- `floor_order` steps by 10 when floors are put in order, and is negative for basements (`api/floor_stacks.py`).
- What a tile *does* comes from what it links to, never from the name of its type. A type called *Skab* linked to a rack is a rack.
- Danbyte ships no tile types and no area types. Default icons are in the code, so nothing is seeded.
- Nothing groups, merges or renames floors by itself. Each is an action of a user.

## Opening a plan

The editor reads everything drawn on the floor in one call, `contents/`, without pages. Reading one page of each kind left out what was over
1,000 tiles without saying so. The number of database queries is the same however large the plan is.

`state/` is read every 30 seconds for the live figures. It also has a constant number of queries. Port figures are read once, when a rack
color or the *Ports* field needs them, and never in the 30-second call.

Large grids cost what is drawn on them, not their cells. The 2D grid draws a line for every cell up close, and every 10 or 100 cells when a cell
is a few pixels. The 3D grid keeps to about a thousand lines a side.

The limit of 2,048 cells a side is 1.2 km at 600 mm, and 10.24 km with the largest cell of 5,000 mm. That is where the 10.24 km limit of a plan
from the map comes from (`api/floor_plan_from_map.py`).

## Saving

**Save** sends one `bulk/` call in one transaction: deletes first, at most 5,000 operations (`BULK_MAX`). Each row carries the `updated_at` it was
based on.

A row that somebody else changed gives a 409 and nothing is written. The user then chooses for the whole row. Fields are not merged, because a
position from one edit and a turn from another would give a place that nobody chose.

Undo keeps 100 steps (`edit-history.ts`). A whole drag is one step, and so is an action on a selection. Applying new routes after a move joins the
step of the move, so one undo takes back both. Undo starts over after a save. The cables of a tray and the settings of a CAD drawing are written at
once and are not part of undo.

One guard asks before you leave with changes. It covers links, back and forward, the floor picker and tiles that open another page. Reloading uses
the browser's own question, because it never reaches the app. Changing between 2D and 3D is not leaving.

### Display settings

The choices under **Display** are in `FloorPlan.state`, a free JSON object, so that new ones need no migration. It is limited to 64 KB, and on/off
choices must be booleans (`api/floor_plan_view_defaults.py`).

`view-defaults/` merges one key at a time in one SQL statement (`state || patch`), so two editors who change different choices keep each other's. The
change log gets the keys with old and new values, never the whole object. Quality, cable thickness and the choices for parts in ports are kept in
the browser instead: a strong workstation's setting must not follow the plan to a weak laptop.

`readViewPrefs` (`floorplan/use-plan-view-prefs.ts`) holds every key's default. The menu lists only what the present view draws, so each view has its
own list of keys in `floorplan/display-menu.tsx`, and **Reset to default** sends those that differ as one patch. A key both views use is one setting,
also where the views name it differently: `object_size` is **Object size** in 2D and **Object names** in 3D, where only the names change. **Cables in
racks** isn't tied to **Cables**: the racks draw their own routed cables. The browser keeps the tab opened last.

## Backgrounds

Two layers instead of one, because a map and a blueprint are wanted at the same time (`api/floor_plan_layers.py`).

- The levels of a building share one `FloorPlanMap`, so the picture is stored once. A basement hides it, because the map lies on the ground outside
  and not on the basement's floor. `map_shown` on the floor says otherwise.
- The browser renders the snapshot. **The server never fetches map tiles.** That way it also works on a server without internet access, when the browser has it.
- The snapshot uses the tiles' own detail: at the deepest zoom, 19, up to 8,192 pixels a side and 8,192 × 4,096 pixels in all (`site-map/plan-from-map.ts`). A 300 m frame is then about
  0.16 m a pixel at 57° N. A larger frame uses a lower zoom. A picture over 20 MB is sent with less quality or fewer pixels.
- The map is Web Mercator. An area is measured in metres at its middle latitude. Over a campus the difference from edge to edge can be ignored.
- The geo anchor is `geo_bbox` with `geo_mpc`, the metres of a cell. The grid spans the box linearly in Mercator units, as the picture is stretched over
  it (`api/floor_plan_geo.py`). A posted box must fit the grid within 2 % (`FRAME_TOLERANCE`).
- Growing west or north moves everything on the plan by the added cells: tiles, areas, labels, walls, trays, raised floors, stored routes, the
  drawing's placement and the rectangles of live views. It is one transaction. Routes move with their tiles and stay current.
- When the tiles can't be read, **Expand** still grows the plan and keeps the old map where it was.

## CAD drawings

An upload is stored and queued on RQ. The worker converts a DWG to DXF, reads the DXF and writes a layered SVG
(`api/cad_render.py`, `api/cad_engine.py`).

### Why it runs apart

The files come from outside, and a DWG converter is a C program that reads them.

| Step | Protection |
|---|---|
| DWG converter (`dwg2dxf` or the ODA converter) | bubblewrap: no network, read-only root, no Danbyte directory, `.env` or media, one writable directory. 300 seconds |
| DXF reader (`cad_engine.py`) | Its own process with `python -I`, 3 GB of memory and 600 seconds. It imports nothing from Django. ezdxf is pure Python, so a bad file makes it fail, not run code. It is not in the sandbox |
| Result | Passes the SVG sanitizer: paths, groups and text only. No scripts, images, links or fonts |

LibreDWG is GPLv3. It runs as a separate program and is never linked.

### Limits and simplifying

| Limit | Value |
|---|---|
| Upload | 50 MB |
| DXF after conversion | 256 MB |
| Rendered SVG | 20 MB, 250,000 elements, 2 million characters of text |
| Read at all | 3 million primitives |
| Drawn in the page | 60,000 elements. Over that the server renders one picture without the hidden layers |
| Renders without layers | 12 kept, 3 queued at once |

Over a limit, the drawing is simplified in this order: hatches, dimensions, text, lines shorter than 1/2000 of the drawing, lines shorter than 1/400
(`LADDER`). The record lists the steps.

### Scale and color

- The warning about size is given outside 2 m to 5 km. A single room and a large campus are inside. The usual mistake, millimetres for metres, is a
  factor of 1,000 and lands far outside. The unit offered is the metric one that comes nearest a 50 m building (`cad-math.ts`).
- The drawing's default color, near-black and near-white, is drawn in the text color of the app. Other colors stay, unless their contrast on the floor
  is under 3 : 1. Then only the lightness changes and the hue is kept (`cad-color.ts`).
- The rendered SVG has `viewBox="0 0 W H"` in drawing units with y down. A point `(x, y)` is at `(x - min_x, max_y - y)`. Each layer is
  `<g data-layer="NAME">`, with `data-kind` groups for hatches, dimensions and text inside.

## Detect outline

It runs in a web worker on the floor's picture, at most 4 megapixels, or on the CAD drawing (`outline-detect.ts`, `outline.worker.ts`).

1. **Color** grows a region from the pixel you clicked, over pixels within the tolerance. The tolerance is a percentage of the distance from black to
   white. **Fill room** treats pixels darker than the threshold as walls and closes gaps of the door's width.
2. The outer edge is traced. Holes, such as house numbers, are ignored.
3. **Simplify** drops corners closer than its value to the line between their neighbours.
4. **Square corners** turns edges within 8° of the main direction, or a quarter turn from it, onto it. A building at 20° stays at 20°.

A region over half the picture is refused. An outline over 200 corners is simplified more until it fits. For CAD shapes the server answers the smallest
closed shape round the point (`drawing/loops/`). Lines that only meet at their ends are not a closed shape.

Satellite pictures don't work well, because buildings have no clean edge there.

## Walls and rooms

- Walls and trays drawn by hand snap to half cells (`LATTICE`). Two runs half a cell apart are then seen as two. Walls made from an outline follow it
  exactly.
- A door is a span on a wall's segment and not an object of its own, so a wall and its doors always move and save together.
- A wall is made of its own material, else the plan's `wall_material`. Its own color and thickness win over the material's. Nothing is copied, so a
  change of a material shows on every wall made of it. `drawnWalls` (`frontend/src/lib/building-materials.ts`) works it out for 2D, the exports, the
  camera views and the placing of wall-mounted devices. The scene endpoint and `api/mounting.py` do the same on the server.
- The textures are worked out in the surface's shader from real measures (`floorplan3d/building-material.ts`), so there are no picture files, and a
  texture runs on past a door. A ceiling is as thick as set, measured up from `ceiling_mm`, and has no top, so that the room can be looked into from
  above. Its thickness moves no floor: the level above stands on its own `slab_mm`.
- A wall is 100 mm thick without any of these, and a door 900 × 2,100 mm unless set. The narrowest door is 100 mm.
- **Copy outer walls** takes the walls ticked *Exterior wall*. With none ticked, it takes walls that run along the convex hull of all walls, within half a
  cell (`OUTER_TOLERANCE`). A wall set back from the hull, such as the inside corner of an L, is left out and must be ticked.

**Linked walls.** The wall is made on the area's outline, so the area's edge is the wall's centre line. That makes both directions possible.

- Reshaping an area rebuilds the walls that ran along the old outline. A door keeps its share of the length of its stretch. When a door no longer fits,
  or the number of walls would change, nothing moves and a card offers the choice.
- Editing a wall redraws the area, when the walls still close to one ring that doesn't cross itself and has at most 200 corners. Otherwise the link stays
  and the area is left alone.
- When both changed, the card offers both.

**Raised floors** that touch and have the same depth and color are drawn as one. A point on the edge counts as on the floor, because trays snap to grid
lines and a run along the edge is on the pad (`api/raised_floor_geometry.py`). They can't overlap, so the depth under a point is always one number.

## Placing

- The picker ranks 0 for the room near the pointer, 1 for the floor's location, 2 for the rest of the site, and answers at most 200 rows
  (`api/floor_plan_placement.py`).
- An object stands once on a floor. The save refuses a second tile. Older duplicates stay and can be edited.
- **Placing never sets a room.** Where a tile stands is a drawing. The room is data about the device, so a person sets it, and the change is logged on the
  device.
- A tile without a type or role only shows its object, so deleting the object deletes the tile. A tile with a type stays, without a link.
- On a free plan a turned tile is stored at its nearest quarter turn and drawn turned by the rest. The canvas, the PDF and 3D use the same rule, so a
  turned row lines up in all three.

### Racks at their real size {#real-size}

- The size is the object's own outer width and depth, else its type's (`api/real_size.py`). The tile, the picker, the 3D room, the cable ways and the API
  read it there. It is known only when both sides are. 3D draws an assumed size for the rest, but the plan keeps their cell and reports no overlap.
- **Cable managers outside the frame** are the rack's reach: how far it goes past its own width on its left and its right, seen from its front (`reach_mm` in
  `api/real_size.py`). It comes from the places `api/rack_pathways.py` resolves for the rack's vertical managers, the ones 3D draws, so the kit, the type, the
  rack's own and hidden ones all count as they are. A 0U channel of the kit counts only while a device hangs in it, and only when it stands outside the rack's width. Doors and panels stand inside the width. The scene gives a hung strip's outlets as `strip_ports`, read from its model's `port:` anchors, so the outlets to click and the cable ends lie on the model's own.
- The tile stays the frame, so its place and centre mean the same as before. Overlaps, snapping, **Line up row…**, the free place for a new rack and what is in
  the way use the frame with the reach, over the full depth of the rack. The edge of the plan and a tile dropped on a tile still count the frame only, because
  two racks may share a manager. The rack's left is on the plan's right when its front faces up, see `reach_along` in `rack_rows.py`.
- The racks beside a rack in its own 3D view keep their 0.6 m gap between the managers (`connected-racks.ts`).
- **A stored tile is never resized by itself.** The 2D plan draws the tile as it is stored, 3D the real size. New tiles, **Fit to size** and **Line up row…**
  store the real size. So an older plan looks as it did, apart from the count of overlaps.
- On a grid plan only tiles linked to a rack or cabinet may stand off the cells, still at a quarter turn. Other tiles must be on whole cells, but a value
  the tile already has is accepted, so a tile whose rack was deleted can still be saved.
- **Back to the grid…** leaves a rack or cabinet that has its real size. One at any other size is rounded to cells.
- Two tiles that share under 0.005 cell only touch, because places are kept to 0.001 cell. A tile that overlaps already may move as long as it gets no worse.
- **Snapping**: on a grid plan a dragged rack looks half a cell around it for a rack that faces the same way, puts its side against that one and its front in
  line, else its nearest edge on a grid line. Dropped on the floor the managers of the two need, it moves out to where they fit. Several racks dragged
  together snap by the one nearest to a neighbour, else by whole cells. On a free plan the reach is 12 px, and the other lines come after.
- **Overlaps** are measured between the turned boxes, as the shortest way out. 5 mm or less is a touch. The list is swept along x, so a hall with thousands
  of racks takes milliseconds.
- **A row** for **Line up row…** is found from one rack: the same way within 2°, fronts within 150 mm of a line, gaps under half a cell. Both the tile and the
  real size are tried, because a plan drawn in cells has its fronts in line only as tiles. The kept rack gives the front line.
- What a tile already stood in as far isn't reported as in the way. Walls are checked between their doors, and a door with its swing. On a grid plan a row
  can't be put onto another tile, and on no plan past the edge. Walls and doors only warn.
- The editor works on a draft, so the arithmetic exists twice: `rack-rows.ts` and `api/rack_rows.py`. Both test suites run `rack-rows.cases.json`.
- An object the reader may not view counts with its tile, without a reach, and the API names it **Hidden**.
- An import that runs again leaves the place and size of a rack or cabinet that stands on the plan already.

## How the 2D plan is drawn

### Object size

**Readable** draws small objects larger without changing them. The saved size and place never change, and a drag moves the real tile (`readable.ts`).

| | Screen | Paper |
|---|---:|---:|
| Smallest object, long side | 28 px | 5 mm |
| Smallest object, short side | 14 px | 2.5 mm |
| A photo becomes a symbol under | 24 px | 4 mm |
| Names | 11 px, at most 24 characters | 2 mm |
| Trays | 6 px | 1 mm |
| Object becomes an icon | under 40 px, back over 48 px | under 7 mm |

All thresholds of this kind have a second value for the way back, so that a zoom that rests near one doesn't flicker.

### Detail by zoom

What is drawn depends on how large a metre is on the screen (`plan-detail.ts`).

| Level | From | Back at | Draws |
|---|---:|---:|---|
| Overview | under 11 px a metre | 9 px | Rooms with a name and one line of facts |
| Room | 11 px | – | Rows as bars, other objects as icons |
| Detail | 60 px | 50 px | Every tile |

A plan without rooms has nothing to show from afar and stops at the room level. While you edit, everything is drawn. An export always has full detail.

### Rows, icons and groups

- **A row** is three or more tiles of one kind and size, in line within 2° and with a gap under 0.35 of a tile (`plan-rows.ts`). Racks at their real size may
  differ in width and depth when their fronts are in line. It is found from the tiles each time and is not stored.
- From afar a row is one bar, at least 6 px thick. Under 56 px long it becomes an icon with a count, and it turns back at 72 px. Rows closer than 26 px, back
  at 34 px, become one line on the room (`plan-lod.ts`). A row is never broken into groups of a few racks.
- **Other icons** that would overlap are moved apart by at most 2.5 icon sides, with a line back to their true place. A crowd of more than 6, or one that
  doesn't fit, becomes one icon with a count (`icon-layout.ts`). A group never takes icons from two rooms.
- The layout is worked out when a zoom settles, for the zoom level and not for the part in view. Panning then moves nothing.

### Names

All texts on the plan go through one pass, so that they never cover each other (`plan-label-pass.ts`). Each has a rank and some places it may go. The higher
rank chooses first, the others take their next free place or hide:

1. Labels placed by the user, which never hide
2. The traced, selected or hovered cable
3. Cable names
4. Tray names
5. Tile names
6. Room and area names
7. Raised floors

**Callouts** (`plan-callouts.ts`) name objects whose name doesn't fit in the tile. Up to 6 objects close together get a stack of boxes in the order of the objects,
so that no two lines cross. A crowd never spans two rooms. A larger one is split, or named by one box with a range such as `R-A01–R-A08`.

A solid tile's name and icon are white when that has a contrast of at least 3 : 1, else near-black (`tile-face.ts`). An icon is 10 to 30 px on a tile the size of
a rack.

## Cables

### Finding the way

`api/pathfinding.py` is plain geometry without Django. `cable-route.ts` does the same in the browser, for drawing. Shared cases in
`cable-route.cases.json` keep the two alike.

- Trays form a graph. They join at shared points, where one ends on another, and where they cross within 300 mm of height (`LEVEL_JOIN_MM`). A point placed on
  another tray is a drop and always joins.
- The shortest way is found with Dijkstra.
- An end more than 6 cells from every tray is unreachable (`MAX_ENTRY_CELLS`). Without that limit a rack 20 m from a tray would get a route with 20 m of cable
  in the air.
- **Suggest a run** searches the half-cell grid. Other tiles and walls are in the way, except at doors. A step along a tray costs 0.6 and a turn costs 1 cell, so a run
  uses trays and stays straight. The search stops after 250,000 states and falls back to a straight run.
- A run goes under the floor when both ends stand on a raised floor and it fits there, else overhead.

### Length

```text
length = run + drop A + drop B + level changes + service loop × 2
then + extra length %, rounded up
```

A racked device's port is at the middle of its units: 100 mm of plinth plus U × 44.45 mm. A rack without a position uses its top. A device that isn't in a rack uses the
tenant's height. An overhead tray lies 300 mm under the ceiling. An underfloor tray lies at the depth of the raised floor, or at 300 mm.

A [mounted device](#mounted-devices) is measured from its wall height, the ceiling or its tray, and its pole is added.

The server always measures. Lengths in a call are ignored, so the plan and the API can't disagree. `length_source` tells a typed length from a computed one, because a
measured length must not be overwritten.

### Out of date

A stored route is documentation. It is never rewritten when a tile moves, because the cable in the building hasn't moved. It is marked instead, and the user decides.

### Connect to…

`api/cable_connect.py` proposes pairs. A port is free when it has no cable, isn't marked connected or reserved, and an interface is enabled and physical.

- Media must match: copper with copper, fibre with fibre or an empty cage, DAC with DAC or a cage, and a cage with one of its own family. A type that says nothing matches
  everything.
- Between two devices with 8 or more physical ports, ports marked as uplink come first, then the fastest, then the last by number. Otherwise the smaller device gives its
  fastest port and the switch its lowest free one.
- The same choice always gives the same pairs.
- Paths through patch panels aren't proposed: these are direct cables.

### Drawing

- Cables in a tray keep the same order everywhere, by label, so that they don't cross. A lane must be 3 px apart to be drawn alone. Under that the stretch is one thicker line
  with a count (`cable-draw.ts`).
- A click counts every cable within 6 px, or 12 px for a finger (`cable-pick.ts`).
- A cable's name follows its line and is repeated every 280 px, or 70 mm on paper (`plan-labels.ts`).
- A stub is 28 px long, or 5 mm on paper. An object is never drawn under 8 px while it has a cable.
- Routes are worked out once for each change of the plan, and only for the cables it touches.

### Lanes in trays {#tray-lanes}

- Lanes belong to a run and not to a tray: one `TrayLaneSet`, which every tray of the run points at. A tray only stores its size, the lanes it has where that isn't all of them, and
  whether it was drawn against the run (`lanes_reversed`). So a cable keeps its lane from tray to tray, and left stays left when a tray is drawn the other way.
- `api/tray_runs.py` finds the runs from the points and heights. `api/tray_lay.py` gives each cable its lane, bundle and place. Both are pure functions. `api/tray_lanes.py` reads,
  checks and writes.
- `tray-lanes.ts` is the twin of `tray_lay.py`, because the editor has to follow the pointer. `tray-lanes.cases.json` holds the cases that both are tested with. Change both together.
- Widths are in millimetres. Where they don't add up to the tray's width they are taken as shares, but no lane gets less than its thickest cable or bundle needs.
- A cable placed by hand is stored as cable, lane and bundle, for the whole run or for one tray. Bundles that Danbyte fills aren't stored, until one in front of a stored bundle has to
  keep its number.
- The editor (`lane-editor.tsx`) works on a draft (`lane-edit.ts`, one function for each edit) and saves it with one `PUT` of the run. The answer has each tray's new `updated_at`,
  so that a plan with unsaved changes behind it doesn't meet its own save as a conflict.
- Cables the reader may not view are drawn without a name, can't be moved, and keep their place when somebody else saves.
- `components/cable-lay` holds the drawing, the drag, the list and the undo. It knows sections, bundles and cables but no trays, for other things that hold cables.
- Lanes that no tray uses are deleted after a day, so that an undone delete finds them.

### Tray types {#tray-types}

`api/tray_types.py`. A `TrayType` has the fields of a tray and the lanes of a run, without cables.

- A tray copies the values of its type instead of reading them through it. The plan, 3D, routes and exports read one row, and a changed type can't move cables in trays nobody looked at.
- `FloorPlanTray.type_values` is what the type gave. A field that differs from it was changed by hand, so `apply` can leave it alone. Cables placed by hand count only when their lane would go.
- Lanes are matched by name when a type is used again. A lane that stays keeps its id, and so its cables and bundles.
- A new default takes the place of the old one in `TrayType.save()`, for the same tenant and site. The default of a site stops being one when the type moves to another site or the site is deleted, because it was never meant for all.
- The list asks for the fill apart, for the rows on the page. Each needs the cables of its run laid out, which is too slow for all trays at once.

### Risers

A riser pairs with one other. On aligned floors the riser at the same place on another level is used without pairing. A pair set by hand comes first. The height is the difference
between the elevations, else the ceilings of the floors between, else the lower ceiling. There is no drop at a riser: the cable climbs in it. The route is stored as one row for each
floor, and both carry the whole length.

## Building levels

Alignment is an offset (`align_dx`, `align_dy`, `align_rot`) and not a resize, so floors with different grids can be aligned.

The elevation of a level that isn't set is worked out: the lowest floor with an order of 0 or more is 0 m. Each floor above adds the ceiling below and its own slab. A basement lies
its own ceiling and the slab above it below the next floor.

In 3D the level on screen is complete. Levels below are drawn as slab, walls and boxes, and levels above as outlines. Each level loads its scene when it is first shown.
**Explode** moves the levels 6 m apart at full, and the animation takes 4 seconds.

- A level drawn as outlines takes no pointer, neither for a click nor for what a drag turns around. It lies over the level on screen, and would otherwise catch every click meant for it.
- A click stops at the floor of the level on screen. Without that it would reach the level below through the floor. Floors and walls of other levels count as empty too: only an object
  changes the level (`BuildingLevels` in `building.tsx`).
- The names of other levels aren't written. They would lie over the level on screen as if they were there.
- The levels drawn (`danbyte.floorplan.levels`) are kept in the browser, one choice for all buildings, like the mode of the mouse.
- The level on screen is y = 0, so the building moves and not the camera when the level changes. The camera is placed once for each building. A new mode or level leaves it where it is,
  and it may go down to the lowest level drawn (`lowestFloor`). When that level goes away, the camera is lifted to the lowest left.
- The view is fitted to the building and not to the grid (`buildingBox` in `building-frame.ts`, for 2D and 3D). A plan made from the site map has a grid as large as the site. Walls
  within 3 m belong to one building, and a closed exterior wall is always one of its own. Buildings with less than a fifth of the objects are left out: neighbours drawn on the map, and a
  lone camera on the car park. An empty level is fitted to its walls.
- In 2D the view goes along to the next level in millimetres (`carryView`), so a level with another grid or offset shows the same place. In 3D this doesn't hold yet the first time a
  level is opened: the room is built anew while the level loads, and opens on the building.

## The 3D room

### Camera

The controls are the same in every 3D view (`camera-nav.ts`, `camera-math.ts`, `camera-rig.tsx`). The mode is kept in the browser (`lib/camera-mode.ts`).

- A press that stays within 4 pixels is a click, else a drag. Only **Look around** and ++alt++ + click set the point to turn around, so that a click to select never changes the view.
- Without such a point a drag turns around what is under the pointer. While a single model is wholly in view, it turns around its middle.
- In a room the camera goes down to 10 cm above the floor. From there a drag tilts it up where it stands. A single model can be seen from below.
- A flight never ends behind a wall. The camera comes nearer, or looks over the wall (`standClear` in `solids.ts`). With the detail panel open, the object is placed in the middle of what is left free.
- ++esc++ goes through one ladder for all views (`escape.ts`): an open menu or dialog, then everything selected, then **Focus** and isolation.
- The menu at the mouse opens when the right button is let go. A port, bay or part opens its own menu for the same press, with the view's items below it (`view-menu.tsx`).
- Each scroll step is the same share of the distance, 0.2, so a far corner is a few steps away. Close to a surface the zoom goes through it, so that it never stops.
- The near limit of the view follows the nearest surface, down to 5 cm. Otherwise a door beside the camera would be cut open.
- Flights take 0.3 seconds. With reduced motion everything lands at once.
- Walking speed follows the distance to the point you look at, 1.5 to 40 m a second. Shift multiplies by 4.

**Walk** (`walk-rig.tsx`, `walk-math.ts`) has the camera for itself, and the rest of the controls wait.

- What stops you is worked out from the plan: walls without their doors, racks, cabinets and devices on the floor, as plain boxes. The drawn meshes are never tested while walking, so a full hall costs the same as an empty one.
- You are 44 cm wide, walk 1.4 m a second, run 4 and crouch 0.7. What you already stand in doesn't hold you, so there is always a way out.
- What is under the cross is only looked up on a click, and once when the view comes to rest.
- Zooming in counts as being nearer (`seenDistance`), so racks and ports show their detail.

### How much is drawn

| | |
|---|---|
| A rack's content | Each device within 10 m (back at 13 m), simple boxes within 26 m (back at 30 m), else the frame |
| A racked model in full | When its face is 100 px or more (back at 80 px) |
| The model's far copy | From 40 px (back at 32 px) |
| All models in the room | 6 million triangles, or 2 million with a software renderer or under 4 GB of memory |
| One model on the floor | 500,000 triangles, else its box |

- Two levels of detail weren't enough for a full hall. Drawing each device in a hundred racks is tens of thousands of draw calls, and empty frames made the room look unused. The boxes between
  them cost one draw call for each rack.
- Devices on the floor use the budget first. Racked devices share the rest, the largest on screen first and those in view before those behind you.
- Devices with the same model and the same modules are drawn as one instanced mesh (`device-instances.tsx`). That saves draw calls. The triangles still count for each device.
- `localStorage` key `danbyte:model-budget` takes `low`, `high` or a number, and `danbyte:3d-stats` shows draw calls and triangles in the corner.
- Large files that need Draco or KTX2 are refused. The viewer loads nothing but the model itself, so it works without internet access.

### Places and sizes

- A 19-inch front is 482.6 mm wide and a unit 44.45 mm high. The 2D elevation and the panels use the same numbers.
- The front of a device's ears is its origin, one plate thickness in front of the rails.
- `tray-lay.ts` gives each cable in a tray its place. It is a pure function without drawing code: the same cables always get the same places, in any order.
    - Thickness: the cable's, else its type's, else 4 mm for fibre, 6.1 mm for copper and 8 mm for power. The cord models don't count, because they load one by one.
    - Alike cables (medium, thickness, side they leave over) form stacks. The lowest pile that fits is used. The shortest ride lies nearest its side, so that no cable crosses another on
      the way out. Racks have stacks of their own while there is room, so a new cable moves few others.
    - Trays that share cables share one cross-section while it fits, so a cable keeps its place into the next tray. Else each tray has its own.
    - Bends in and out of a tray take the smallest bend of the cable, else of its type, else of the plug's model, else 4 times the thickness. Where a tray turns all cables take 80 mm, so
      that they stay side by side.
    - Leaving, the cables of one medium for one rack go over the side in a row, one cable width apart and at most 0.4 m wide, then in a second row.
    - A tray holds what lies under its rim: 330 cables of 6.1 mm. The rest is one round bundle on top, at most 10 cm thick.
- `tray-drop.ts` gives the way from the tray to what stands under it. Every cable follows one middle line at an offset of its own that turns with the line, so cables of a bundle don't
  cut into each other in a bend.
    - Where it ends (`laidEnd` in `cable-trace-3d.tsx`): the exit of the cable's way through the rack; else the rack's open entry nearest to the tray, in the roof or, from an underfloor
      tray, in the floor; else the rear top edge of a cabinet, or the corner of an open frame, along its top rail when that is not under the tray. Below the roof the cable goes on to the corner it rises in. Wall boxes are entered in
      the middle of their top.
    - A bundle has at most 61 cables, 30 when the way down is under 350 mm. It is round, or as flat as the opening asks for.
    - From row to bundle the cables first move away from the tray and then together along it. In that order no two meet.
    - Up to 0.35 m aside for each metre down, the bundle goes over in two soft bends near the tray. Further, it goes down to the roof and lies along it, three cables high.
    - The distance between two cables' middles may be up to 7 % less than their thickness while they gather on a short way.
- The cables are cut into pieces of about 1.5 m and drawn in one mesh for each 2.5 m square of the room (`cable-tubes-3d.tsx`): round tubes near by, thinner tubes further off, and
  lines where a cable is thinner than a pixel. The nearest squares get the detail, up to 450,000 triangles for the room. In a mesh the upper layers come first, because they hide
  the ones below. The pointer is tested against the cables' middle lines.
- A cable without a tray goes over the tallest rack and under the ceiling, so that it doesn't go through racks. Without a stored route it is a guess: 60 % of its width and 45 % opacity,
  full when it is pointed at or selected.
- A tray is a wire basket of 200 × 80 mm: 6 mm wire, with a cross wire every 100 mm.
- Markers for ports show within 3.5 m of a device on the floor and go again past 4.5 m (`lib/model-ports.ts`). From 14 m a model on the floor uses its
  far copy.
- A power port that the photo doesn't mark gets a small square along the bottom of the rear, so that its cord has a place to end.

### Trays and raised floors {#trays-raised-floors-3d}

- All trays of a room are drawn together as instanced meshes, a handful of draw calls however long they are (`tray-mesh.tsx`). `tray-basket.ts` works out where each wire goes and has no
  drawing code, so it can be tested alone.
- A tray is drawn in pieces of 3 m: wires within 12 m, four rails with rungs within 34 m, and a flat band beyond (8 m and 24 m at medium quality, 5 m and 16 m at low, and there a band has no supports). Further off a wire is thinner than a pixel.
- A side wire is left out where it would cross the inside of another tray at the same height. That one rule opens corners, tees and crossings at any angle. Trays at different heights
  don't touch each other.
- The wires cast no shadow, because they are thinner than a point of the shadow map and would leave a row of specks. A strip as wide as the tray casts it.
- The supports of overhead trays aren't recorded. Every 1.8 m at most Danbyte takes a bracket on a wall within 300 mm that is as high as the tray, else posts on the roof of a rack
  below, else rods to the ceiling. A support may move 400 mm along the tray to find a wall or a roof.
- The joints and slots of floor tiles are made in the shader (`floor-tiles.ts`). A hall with 10,000 tiles is the same few triangles as a small room.
- A lifted floor also opens the slab of the room under it. The pedestals and the bars between them are only made while a floor is see-through,
  and the pedestals are only drawn within 12 m.
- Text and area colors on the floor lie a few millimetres over the tiles.

### Mounted devices {#mounted-devices}

- The tile stores what a person sets: `mount`, the height on a wall, the drop under a ceiling or a tray, the tray, its side and the tilt. The height above
  the floor is worked out (`api/mounting.py`, and the same in `floorplan/mounting.ts`), so it follows when the ceiling or the tray gets another height.
- Existing tiles have `mount` `floor` and are read, drawn and checked as before.
- Mounted tiles are left out of every check for free floor: placing, moving, turning, **Back to the grid…** and the obstacles a cable goes round.
- A tray and the devices on it change in one step. `followTrays` runs inside the draft step that changes the tray, so undo takes both back. A tray that is
  split or joined hands its devices to the piece they are on.
- The mounting is stored on the tile only. The **Room** tab of the device form reads the tile and saves it through the plan's `bulk/`, with the tile's
  `version`, before it saves the device. So the rules, the rights (`change` on the floor plan) and the change log are the plan's. The two share
  `MountingFields` and `mountChange()`.
- `tray-scope.ts` says which trays the form offers. The room's areas on the plan count, else the location: the whole plan when it is the plan of that
  location or of one below it, else the areas linked to them. A plan of a location above that shows neither can't tell, and offers all its trays. When
  the device is on several plans and one of them shows the room or location, the other plans count as outside. This only shortens the list: the server
  takes any tray of the same plan.
- A device on no plan is sent to one with `?place=<device>&mounting=<way>` (`use-place-in-hand.ts`). Nothing is written before the plan is saved.
- When a device goes into a rack or a cabinet, its tiles go (`api/mounting.py`). A tile with a tile type stays, linked to nothing. A device that was
  in a rack already keeps a tile drawn for it.
- In 3D a device turns about the middle of its mounting face. A model lying flat has that face at z = 0, +Z as its visible face and +Y as its top. Rack
  equipment hangs by its lid. `mount-pose.ts` gives the place and the turn, `mount-hardware.tsx` the pole, flange and plate.
- `mount_tilt` turns the whole device at its mounting. It is not a lens turning in its housing.
- A mounted model keeps its own size in metres when the type has none. The tile under it says nothing about it.
- Without a model or a recorded size it is 150 × 150 × 80 mm, and a camera a dome of 120 mm (`mount-dome.ts`). Rack units don't count as a size for a camera.
- A change of the plan's ceiling height doesn't mark cable routes out of date, as with trays under the ceiling.

### Cameras {#cameras-3d}

- `floorplan/mount-frame.ts` (how it hangs), `camera-pose.ts` (its joints turned to the aim, and its lenses) and `lens-view.ts` (what a lens sees) have no drawing code. The plan, the 3D room, the
  coverage and the PDF all read them, so they can't disagree.
- There is one truth for the direction. The tile's turn, or the wall, says how the base is fixed. `aim_pan` turns the camera on its base and is counted from there. `fov_direction` only counts
  together with `fov_deg` or `fov_ptz`: a view set by hand replaces the lens as a whole, so plans from before lenses look the same.
- A camera with a view set by hand is turned to the middle of it, as far as its joints go (`hand-view.ts`). That aim is worked out each time and not stored, until someone moves **Turn** or **Tilt**: then it is the start of the new aim and the lens takes over. The room gets it before
  anything is drawn (`aimedScene`). The device's page has no plan, so the server says where the view is from the mounting's front (`hand_view` in `api/mounting.py`).
- A dome tilts to the bottom of its housing, so that it looks down from a wall. Under a ceiling Danbyte fixes it the other way round (`tiltsToBottom`), so that it tilts to the tile's front.
- The view is a pyramid, a round cone from 150° up. It is cut by the floor, the ceiling, the walls and the reach. Every wall counts, at any height, and racks only with **Racks block view**. The seen
  floor is found line by line from the point under the lens, with a line at each corner. A wall can cut it in pieces.
- The result is kept for each camera, by its pose and the walls it can reach. A drag works out one camera again, and one frame that moves nothing works out none.
- `joints.ts` turns the `joint:` nodes for every drawing: the room, the far copy and the device's page. Parts are measured again after a turn, so an opened view keeps the aim. A model that is only loaded stands at its rest.
- The joints and lenses are read when a model is uploaded (`api/cameras.py`). A model from before has none until it is uploaded or imported again.
- A port inside the body has no plug and no marker while the camera is closed (`inside-ports.ts`, see [Model packs](model-packs.md#inside-ports)). Its cable starts at the mounting and
  runs behind the camera, or beside it on a wall, so it never crosses the lens and stays put when the camera turns (`mount-cable.ts`).
- **Look through** (`look-through.tsx`) draws the room with a camera of its own. The room's camera stands still, so going back needs no state.

### Editing in 3D {#edit-3d}

- There is one editor. 3D has the same draft, selection, undo and save as 2D. `scene-draft.ts` lays the draft over the saved room and keeps each object that didn't change, so the room only builds what moved.
- `edit-handles.tsx` is loaded with the first **Edit** in 3D. Viewing loads and works out nothing of it.
- A drag is one step in the undo. While a handle is held, the view stands still. ++esc++ takes the step back.
- `mount-drag.ts` works out where a drag ends, from the line under the pointer. It has no drawing code, so it can be tested alone.

### Color says one thing

A port keeps the state you recorded. What SNMP reports differently is an outline round it, never a new color, because the record is the source of truth.

One light throws shadows and the rest comes from a studio environment made in the code, with nothing to download (`studio.ts`).

The quality Flat has no such environment, so bare metal would have nothing to mirror and turn black. It is drawn there as paint of its color (`bare-metal.ts`).

## Snapshots

A live view has no rows of its own. It reads those of its source inside the rectangle, and a write through it goes to the source (`api/floor_plan_snapshots.py`). There is one copy of
each object, so the two can't disagree and nothing has to be kept in step.

A view of a room works out its rectangle from the room each time it is read. It then follows a change made anywhere, also from the API or an import.

What crosses the edge of a copy is cut when its shape allows it: tiles without a link, areas, walls, trays and raised floors. A linked tile, a turned tile and a label are copied whole and listed.

## Paper

The browser draws the plan as SVG and posts it. The server sanitizes it, adds the picture and the CAD drawing, and WeasyPrint makes the PDF (`api/floor_plan_pdf.py`, `api/drawing_pdf.py`).

| Limit | Value | Why |
|---|---|---|
| Request | 10 MB | |
| SVG | 8 MB, 60,000 elements, 80,000 characters | WeasyPrint sets text letter by letter, so text is what takes time |
| Render | 30 seconds | gunicorn stops a request after 60 |
| At once | 1 for each user, 2 in the installation | |
| CAD drawing on paper | 12 MB, 60,000 elements | |
| Report | 24 floors, 5,000 ports | |
| Print link | 5 minutes | |

The scope of a report is worked out on the server. The area must be on this floor, and only levels the reader may see are included.

### Cable schedule

`api/cable_schedule.py`, `api/cable_schedule_plan.py` and `api/cable_bundles.py`.

- **Close-ups** come when a cell is under 2 mm on paper, or the cabled equipment stands in several places. Ends closer than half the page at 3 mm a cell are one group. A page has 3 to 12 mm a cell, must be at
  least 1.5 times larger than the overview, and a picture under it is enlarged at most 1.5 times. At most 20.
- **Bundles** cut the runs where cables join or leave. Each piece is one line whose width follows the count, in steps at 1, 2, 4, 8, 16, 32 and 64 cables, from 0.3 to 2.6 mm. A line has the color of its type when
  all cables have the same, else grey. The count is written again after 60 mm.
- **Tables** say each thing once. A value that is the same for a whole group goes into the group's heading, and the column goes. CSV and XLSX stay flat, because they are data.
- Any cable id that isn't on the schedule is refused with the same answer, so that nobody can find out which cables exist.

## Tests

`api/tests_floorplan*.py`, `api/tests_floor_plan_*.py`, `api/tests_cad*.py` and `api/tests_cable_*.py`. In the frontend the tests lie beside the modules. The arithmetic is in files without React, so it
can be tested alone.
