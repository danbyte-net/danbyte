# Racks API

The endpoints behind [racks](../../dcim/racks.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules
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
| `rail_depth_mm` | 100–2,000 |
| `front_door`, `rear_door` | `none`, `perforated`, `glass`, `solid`, `split-perforated`, `split-solid` |
| `hinge` | `left`, `right` |
| `top` | `vented`, `solid`, `fans`, `brush`, `none` |
| `base` | `plinth`, `casters`, `feet`, `plate`, `none` |
| `colour` | `black`, `grey`, `white` or `#rrggbb` |
| `side_panels`, `blanking_fill` | `true`, `false` |
| `kit_id` | A rack kit |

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
| `POST /api/rack-pathways/pin/` | `{"rack_id", "key"}`. Answers the rack's row for that pathway, and makes it when there is none |

- Keys look like `path:vertical:left:rear`, `entry:top:roof`, `channel:0u:right:rear` and `type:<id>`. The key and the rack can't change later.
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
