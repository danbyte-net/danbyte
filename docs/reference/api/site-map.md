---
icon: lucide/map
---

# Site map API

The endpoints behind the [site map](../../features/site-map.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

| Call | What it does |
|---|---|
| `GET /api/site-map/` | Sites, devices and markers with coordinates, the boxes of floor plans, and the tile servers. A site without a place has `null` |
| `GET /api/site-map/connections/` | Circuits, tunnels and cables between sites, and `provider_networks` |
| `GET /api/site-map/cables/` | Cables with both ends on the map. `between=<site>,<site>` lists those of one line, `cable=<id>` one |
| `GET /api/monitoring/interfaces/live/` | The traffic on ports now. `ids`, at most 500 |
| `/api/site-map-outlines/` | Buildings. `points` is a list of 3 to 500 `[latitude, longitude]` |
| `GET /api/site-map-outlines/<id>/drilldown/` | What is in a building, and its floor plans |
| `/api/site-markers/`, `/api/cable-routes/` | Markers and routes |

- Coordinates are decimal degrees. On a site they are `latitude` and `longitude`.
- An outline has `site_id`, `location_id`, `label`, `color`, `locked` and `opens_id`. One that crosses itself is refused.
- A floor plan from a box of the map is [`from-map/`](floor-plans.md#backgrounds).

## Extra data {#link-speed}

`include` takes `capacity`, and on `connections/` also `dependencies`.
{ #include-dependencies }

| Field | |
|---|---|
| `capacity` | `kbps`, `up_kbps` when it differs, `label`, `source`, `count`, `unknown`. `null` when no speed is known |
| `links` | The first 50 links it is made of. `link_count` has them all |
| `dependencies` | One line for two devices that are on the map, else one for two sites with `count` and the first 20 `pairs` |

`source` is `commit` or `port` for a circuit, `interface` for the port it is cabled to, `override` for a tunnel's own speed, and `cable`.

## Traffic {#live-traffic}

Each interface has `in_bps`, `out_bps`, `speed_mbps`, `at` and `interval_s`, or `null` without two polls that are new enough.

## What you may not see

- An end at a device you may not view has `restricted: true` and nothing else.
- A marker with such a device has `device_hidden: true`.
- A route counts cables you may not view in `hidden_cable_count`. They stay when you change the others.
