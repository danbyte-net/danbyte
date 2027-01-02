---
icon: lucide/container
---

# Racks and cabinets API

The endpoints behind [racks](../../dcim/racks.md) and [cabinets](../../dcim/cabinets.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules
that one can't say.

## Racks and rack types

| Call | What it does |
|---|---|
| `GET /api/racks/` | Filters `site`, `location`, `room`, `floor_plan`, `cooling_capability`, `cooling_free_w_gte`. `include=ports` adds port figures |
| `POST /api/racks/<id>/sync-from-type/` | Without `apply` it only says what differs. `dims` and `accessories` limit it |
| `POST /api/racks/<id>/move/` | `site_id`, `location_id`. `?dry_run=1` only checks |
| `GET /api/racks/<id>/port-state/` | Every port in the rack with its state, in one call |
| `GET /api/racks/<id>/scene/` | What the 3D view draws |
| `POST /api/racks/<id>/export/pdf/` | One sheet from an SVG |
| `/api/rack-types/`, `/api/rack-roles/`, `/api/rack-kits/` | The catalogs. Kits come with model packs and can't be changed |

- A device takes `rack_id`, `position`, `face`, and for a vertical PDU also its side mount, offset and span. `GET /api/devices/?rack=` takes several ids with commas between.
- A move that isn't possible answers 409 with `blockers`: `cable`, `vlan`, `ip`, `power_feed`, `cluster`, `bay`, `virtual_chassis`, `name` or `catalog`. A thing you may not see is
  called "a device" and not named.
- `power` has `available_w`, `allocated_w`, `maximum_w` and `supply`: `feed`, `pdu_rating`, `budget` or `null`. With a budget, `supplied_w` is what the feeds or PDUs would give.
- `ports` and `panel_ports` have `total`, `connected`, `reserved`, `free` and `marked`. They are `null` without `include=ports`.
- Rack figures count every device in the rack. Lists of devices have only those you may view.
- `look` is the look in use, and `inherited` names the fields that come from the type or the defaults. `null` in a rack's own field uses the type's.

### Look

| Field | Values |
|---|---|
| `frame` | `cabinet`, `4-post`, `2-post`, `wall-cabinet` |
| `rail_front_mm` | 0–1,000, from the front of the rack to the front rail |
| `rail_depth_mm` | 100–2,000, from the front rail to the rear rail |
| `front_door`, `rear_door` | `none`, `perforated`, `glass`, `solid`, `split-perforated`, `split-solid` |
| `hinge` | `left`, `right` |
| `top` | `vented`, `solid`, `fans`, `brush`, `none` |
| `base` | `plinth`, `casters`, `feet`, `plate`, `none` |
| `colour` | `black`, `grey`, `white` or `#rrggbb` |
| `side_panels`, `blanking_fill` | `true`, `false` |
| `kit_id` | A rack kit |

A rack type also has `rail_limits`: `{"front_min", "front_max", "depth_min", "depth_max"}` in mm, each optional. A rack or type whose posts would stand outside them, or outside the rack, answers 400
on `rail_front_mm` or `rail_depth_mm`.

### Rack types from YAML

Files from the `rack-types/` folder of the public library work as they are. You can add `max_power_w`, `cooling_capacity_w`, `cooling_capability` (`air`, `hybrid`, `liquid`, `immersion`) and a `look:` block. A
value that isn't right is left out and reported. The outer height and the rack's own weight aren't kept. A rack type that exists isn't changed.

### PDF {#api-the-elevation-as-a-pdf}

`svg` is needed. `paper` is `{"size", "orientation"}`, A4 portrait by default, and `title_block: false` leaves the title out. The text in the title block comes from the server. The
[limits of the topology's PDF](topology.md#pdf-export-api) apply, also for `?print=1`.

## Pathways {#pathways}

| Call | What it does |
|---|---|
| `GET /api/rack-pathways/resolved/?rack=<id>` | All pathways of a rack, with those from its kit, frame and type. Or `?rack_type=<id>` |
| `/api/rack-pathways/` | The stored rows: `rack_id` or `rack_type_id`, and `key` for one that changes an inherited pathway |
| `GET /api/cable-managers/` | The cable managers of all racks. Filters: `rack`, `accessory_type`, `search`, `f_kind`, `f_site`. To add or change one, use `/api/rack-pathways/` |
| `GET` or `PUT /api/rack-pathways/<id>/cables/` | The cables in a horizontal cable manager: openings, ways out and bundles |
| `POST /api/rack-pathways/pin/` | `{"rack_id", "key"}`. Answers the rack's row for that pathway, and makes it when there is none |

- For a rack, each pathway also has `cables`, the cables with a recorded route through it, and `full_pct`, how full they make it in percent of its fill limit. `GET /api/cables/?pathway=<id>` lists them. You need *view* on cable routes.
- `PUT …/cables/` takes `openings` (`{"<cable>": {"A": "top:3"}}`), `ways_out` (`{"<cable>": "left"}`, or `right`, `rear`, and `in` to keep a cable between two ports here inside) and `bundles` (`[{"name", "way_out", "cables"}]`). A part you leave out stays as it is. What is missing from a part you send goes back to automatic. Send the `version` you read to get a 409 when somebody saved in between.
- Keys look like `path:vertical:left:rear`, `entry:top:roof`, `channel:0u:right:rear` and `type:<id>`. The key and the rack can't change later.
- `lid` of a cable manager is `auto`, `on` or `off`. Empty is `auto`. `has_lid` in `resolved` tells whether its model has a lid.
- In a row with a `key`, an empty field uses the inherited value. `hidden` is `true`, `false` or `null`.
- A vertical manager or a channel needs `side` and `face`, and an entry needs `surface`. Two of one kind can't overlap on the same side and face.
- `geo` is the place in the rack in millimetres: across from the middle, back from the front, up from the floor.

## Ways of cables {#cable-ways}

| Call | What it does |
|---|---|
| `GET /api/cable-ways/summary/?cable=<id>` | Each rack the cable is in, with the stored way, the proposal, its alternatives and the length. Nothing is stored |
| `POST /api/cable-ways/accept/` | `{"cable_id", "rack_id", "alternative"}` stores the proposal |
| `POST /api/cable-ways/dismiss/` | `{"cable_id", "rack_id"}` |
| `/api/cable-ways/` | The stored ways. Filters `cable`, `rack`, `pathway`, `state` |

- `hops` is a list of `{"key" or "pathway_id", "enter_u", "leave_u"}`, at most 16. They must be pathways the rack has, each reaching the next, with an entry last.
- A way you write is `manual`. `points`, `length_mm` and `end` are worked out by the server.
- `GET /api/cables/?pathway=<id>` lists the cables through one pathway.
- `reasons` say why a way was proposed, such as `other-side`, `full-depth` or `exit-overhead`.

## Object types in permissions

`rack`, `racktype`, `rackrole`, `rackpathway` and `cableway`. Kits follow `racktype`.

## Cabinets {#cabinets}

| Call | What it does |
|---|---|
| `/api/cabinets/`, `/api/cabinet-types/`, `/api/cabinet-roles/` | Cabinets with their `rails`, `ducts` and `holes`, and types with `rail_templates`, `duct_templates` and `hole_templates` |
| `POST /api/cabinets/<id>/arrange/` | `{"placements": [{"device_id", "din_rail_id", "din_offset_mm"}]}`, at most 500. All or none |
| `POST /api/cabinets/<id>/sync-from-type/` | Without `apply` it only says what differs. `sizes`, `rails`, `ducts` and `holes` limit it |
| `GET /api/cabinets/<id>/models/` | The 3D models of its devices |
| `GET /api/cabinets/<id>/cables/` | The cables at its devices, with both ends. `inside` says which ends are in the cabinet. An end on a device that you may not view is only `hidden` |
| `POST /api/cabinets/<id>/export/pdf/` | One sheet, as for a rack. A4 landscape by default |

- Writing `rails` replaces all of them. One with an `id` is changed, one without is new, and those you leave out are deleted. Each is `{"id", "label", "profile", "x_mm", "y_mm", "length_mm"}`, from the top left corner of the
  plate. `y_mm` is the middle of the rail.
- `ducts` are the wiring ducts, written the same way. Each is `{"id", "label", "orientation", "x_mm", "y_mm", "length_mm", "width_mm", "depth_mm", "slotted", "lid"}`. `x_mm` and `y_mm` are the top left corner of the duct.
  `orientation` is `horizontal` or `vertical`; the length goes along it and the width across it. A new duct without them is horizontal, 40 mm wide, 60 mm deep, slotted and with a lid.
- A duct can't lie over a rail, over a device on a rail, or over another duct in the same direction. Two ducts can cross.
- `holes` are the cable holes, written the same way. Each is `{"id", "label", "side", "shape", "along_mm", "across_mm", "width_mm", "height_mm"}`. `side` is `top`, `bottom`, `left`, `right` or `rear`, seen from the front.
  `along_mm` is the middle of the hole from the left, or from the top on `left` and `right`. `across_mm` is its distance from the back of the cabinet, or from the top on `rear`.
  `shape` is `round`, with its diameter in `width_mm`, or `rectangular`, with `width_mm` along the side and `height_mm` across it.
- A hole must be inside its side. Two in one side can't overlap. Without an outer size the size of the plate counts.
- The plate is `inner_width_mm` and `inner_height_mm`, and the box `outer_width_mm`, `outer_height_mm` and `outer_depth_mm`.
- A device takes `cabinet_id`, `din_rail_id` and `din_offset_mm`, from the left end of the rail. Without an offset it gets the first gap.
- A type or role that is in use answers 409.
- Object types in permissions: `cabinet`, `cabinettype` and `cabinetrole`.
