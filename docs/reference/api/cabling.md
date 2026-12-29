---
icon: lucide/cable
---

# Cables and interfaces API

The endpoints behind [cables](../../dcim/cabling.md), [interfaces](../../dcim/interfaces.md) and [dependencies](../../dcim/dependencies.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Cables

| Call | What it does |
|---|---|
| `GET /api/cables/` | Filters `device` (any kind of port), `cable_type`, `pathway`, `pve_vnet`, `fiber=1` |
| `POST /api/cables/` | `a` and `b` are lists of `{"kind", "id"}` |
| `POST /api/cables/bulk-create/` | `{"cables": []}`, at most 256. All or none. Answers 400 with an error for each cable |
| `POST /api/cables/bulk-update/` | `{"ids", "fields"}` with `cable_type_id`, `status_id`, `color`, `description`, tags or custom fields |
| `GET /api/cables/<id>/trace/`, `/api/interfaces/<id>/trace/` | The whole connection |
| `/api/port-reservations/` | Reserved ports. One for each port, and only for one without a cable |

```json
{"a": [{"kind": "interface", "id": "…"}], "b": [{"kind": "front_port", "id": "…"}], "type": "cat6a"}
```

- `kind` is `interface`, `front_port`, `rear_port`, `console_port`, `console_server_port`, `power_port`, `power_outlet`, `power_feed`, `aux_port` or `circuit_termination`. All ports at one end are of one kind.
- `length_source` is empty for a length that somebody typed, and `computed` for one from a route.
- `auto_source` is `stack` or `stack-power` for a cable that Danbyte made for a stack. A change to the cable takes it away.
- `type` is the medium. Any text is accepted. With a `cable_type_id` it can be left out, and another one is refused.
- `outer_diameter_mm` and `min_bend_mm` are the cable's own, and null when it follows its type. On one cable, `sizes` has the `value` in use and its `source`: `cable`, `type`, `cord` (its 3D model) or null when it isn't known.

### Cable types {#cable-types}

| Call | What it does |
|---|---|
| `/api/cable-types/` | [Cable types](../../dcim/cable-types.md). Deleting one that is in use answers 409 |
| `GET /api/cable-types/search/?q=cat6a blue 2` | A row for each part, color and length that fits, best first. `limit` is 50, at most 100. `port=interface:<id>`, once for each port of the cable, leaves out types that are local to a site no end is at |

```json
{"name": "Cat6A patch", "medium": "cat6a", "outer_diameter_mm": 5.8, "min_bend_mm": 24,
 "parts": [{"part_number": "EX-6A-B2", "length": "2", "length_unit": "m", "color": "#2563eb"}]}
```

`parts` replaces all the rows. Send a row's `id` to keep it. Without `parts` in a `PATCH`, they stay. A new `medium` is written to all cables of the type.

## Interfaces {#interfaces}

| Call | What it does |
|---|---|
| `POST /api/interfaces/bulk-create/` | `{"device_id", "names", "speed", "mtu", "enabled", "vlan_id", "tag_ids"}`. Names that exist are skipped |
| `POST /api/interfaces/bulk-update/` | `{"ids", "fields"}` |
| `GET /api/monitoring/interfaces/<id>/macs/` | What was learned on the port. `state` `present` or `all` |
| `GET /api/interfaces/<id>/parts/` | What is drawn in the port in 3D |
| `GET /api/dcim/choices/` | The types of ports and cables, each with `value`, `label` and `group` |

- `is_uplink` and `never_uplink` can't both be true. Setting one clears the other.
- A number alone in `speed` is kbit/s, and is stored as `1G`.
- On an IP address, `switch_id` and `switch_interface_id` say behind which port the host is.

## Dependencies {#dependencies}

| Call | What it does |
|---|---|
| `/api/device-dependencies/` | `upstream_id`, `downstream_id`, `kind`, `medium_id`, `redundancy_group`. `?device=` finds either end |
| `GET /api/devices/<id>/dependencies/` | What it needs and what needs it. `direction` `up`, `down` or `both`, `depth` up to 10 |
| `GET /api/devices/<id>/impact/` | What goes down with it. `limit` is 500, at most 5,000 |
| `GET /api/device-dependencies/impact/?device=<id>&device=<id>` | The same for several that fail together |
| `POST /api/device-dependencies/suggest/` | `{"core_device", "max_depth", "use_lldp", "site"}`. Stores nothing |
| `POST /api/device-dependencies/suggest/confirm/` | `{"rows": []}`, at most 2,000. Each is made by itself, and `results` says which failed |
| `/api/dependency-media/` | The media. Deleting one that is in use answers 409 |
| `GET`, `POST /api/topology/dependencies/` | The lines on the topology map |

- `level` is `outage` or `reduced_redundancy`. `via` is the device it is lost through, and `truncated` says that there are more.
- `impacts` has the form that a maintenance takes.
- The two ends and the kind can't be changed in `bulk-update/`.
