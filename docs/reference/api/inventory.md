---
icon: lucide/boxes
---

# Inventory API

The endpoints behind [inventory and stock](../../dcim/stock.md), [transceivers](../../dcim/inventory.md) and [pluggables](../../dcim/pluggables.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Parts

| Call | What it does |
|---|---|
| `GET /api/inventory-items/` | Filters `home` (`stock`, `device`, `port`), `site`, `location`, `status`, `kind`, `part`, `in_port`, `cabled`, `fits`, `near_site` |
| `POST /api/inventory-items/` | With `device_id`, or with `site_id` and `location_id` for stock |
| `POST /api/inventory-items/<id>/move/` | To stock (`site_id`, `location_id`), to a device (`device_id`) or into a port (`interface_id`). `status_id` sets another status |
| `POST /api/inventory-items/<id>/install-module/` | `{"module_bay_id", "adopt_components"}` for a module from stock |
| `POST /api/modules/<id>/remove/` | A module out of its bay, to stock or onto a device |
| `GET /api/inventory/` | Parts and installed modules together, in pages. `/facets/` and `/counts/` give the filters and the counts |
| `GET`, `POST /api/inventory/report/` | The report. `?estimate=1` says how large it gets |

- A part has a device or a site, never both. Writing one clears the other.
- `fits` takes a type of interface, and finds transceivers that fit or whose part isn't known.
- `arrival` is `due`, `late` or `null`.
- On an interface, `transceiver` is what is in it. It is `null` when you may not view it.

## Pluggables {#pluggables}

| Call | What it does |
|---|---|
| `GET /api/accessory-types/` | Filters `kind`, `connector`, `fits`, `pack`, `in_use` |
| `PATCH /api/accessory-types/<id>/` | `fits`, `parts`, `standard`, `wavelength_nm`, `reach_m`, `cable` |
| `GET /api/accessory-types/<id>/usage/` | The ports that show it. `source` is `set`, `part` or `fallback` |
| `GET`, `POST /api/accessory-types/<id>/model/` | Its 3D model |
| `DELETE /api/accessory-types/<id>/` | 409 while something uses it |

`hand_edited` lists the fields that a pack leaves alone. You can only make it shorter: `[]` gives all back to the pack.
