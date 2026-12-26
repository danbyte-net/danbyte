---
icon: lucide/file-clock
---

# Configurations API

The endpoints behind [stored configurations](../../features/stored-configs.md) and
[Oxidized](../../features/oxidized.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own
Danbyte. This page has the rules and limits that one can't say.

All that returns a configuration needs *view config* on the device or VM: 403 without it, and 404 for an object you
can't see.

## Stored configurations

| Call | What it does |
|---|---|
| `GET /api/devices/<id>/stored-configs/` | The versions, without their text |
| `POST /api/devices/<id>/stored-configs/` | Saves one: JSON with `config`, or a form with `file`. `note` has at most 255 characters. At most 2 MB |
| `GET /api/devices/<id>/stored-configs/<version>/` | One, with its text |
| `GET /api/devices/<id>/stored-configs/diff/` | Compares `from` and `to` |

## Oxidized

Under `/api/oxidized/`. All answer 404 while it is off.

| Call | What it does |
|---|---|
| `connections/` | `password` is write-only. `sync_interval_minutes` is 5, 10, 15, 30 or 60 |
| `POST connections/<id>/test/`, `POST connections/<id>/sync/` | Tests it, or syncs now |
| `GET connections/<id>/unmatched/` | The nodes without a device, and why |
| `links/` | `POST` pins: `connection_id`, `full_name`, and `device_id` or `virtual_machine_id`. `DELETE` unlinks |
| `POST links/<id>/confirm/`, `POST links/bulk-confirm/`, `POST links/bulk-delete/` | Confirms or unlinks |
| `GET devices/<id>/`, `GET virtual-machines/<id>/` | The nodes of a device or VM, without the proposed ones |

Below a device or VM:

| Call | What it does |
|---|---|
| `GET …/config/` | The current one. `refresh=1` doesn't use the one in memory |
| `GET …/versions/`, `GET …/versions/<oid>/` | The history, and one version |
| `GET …/diff/?from=&to=` | A commit or `current` on each side |
| `POST …/fetch-now/` | Asks Oxidized to read it next |

An answer of Oxidized over 10 MB is a 413.
