---
icon: lucide/cable
---

# Cables and interfaces API

The endpoints behind [cables](../../dcim/cabling.md), [interfaces](../../dcim/interfaces.md) and [dependencies](../../dcim/dependencies.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Cables

| Call | What it does |
|---|---|
| `GET /api/cables/` | Filters `device` (any kind of port), `pathway`, `pve_vnet`, `fiber=1` |
| `POST /api/cables/` | `a` and `b` are lists of `{"kind", "id"}` |
| `POST /api/cables/bulk-create/` | `{"cables": []}`, at most 256. All or none. Answers 400 with an error for each cable |
| `GET /api/cables/<id>/trace/`, `/api/interfaces/<id>/trace/` | The whole connection |
| `/api/port-reservations/` | Reserved ports. One for each port, and only for one without a cable |

```json
{"a": [{"kind": "interface", "id": "…"}], "b": [{"kind": "front_port", "id": "…"}], "type": "cat6a"}
```

- `kind` is `interface`, `front_port`, `rear_port`, `console_port`, `console_server_port`, `power_port`, `power_outlet`, `power_feed`, `aux_port` or `circuit_termination`. All ports at one end are of one kind.
- `length_source` is empty for a length that somebody typed, and `computed` for one from a route.
- `auto_source` is `stack` or `stack-power` for a cable that Danbyte made for a stack. A change to the cable takes it away.
- Any text is accepted as `type`.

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
