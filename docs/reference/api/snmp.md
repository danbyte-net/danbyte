---
icon: lucide/radar
---

# SNMP API

The endpoints behind [SNMP](../../features/snmp-discovery.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say. All answers
follow the reader's sites and permissions.

## What was read

| Call | What it does |
|---|---|
| `GET /api/monitoring/devices/<id>/snmp/` | The last reading. `fdb_polled_at` is the last complete MAC table, and `fdb_meta` says how it went |
| `GET /api/monitoring/snmp-drift/` | All devices that were read, with their differences. Takes seconds with thousands |
| `POST /api/monitoring/snmp-drift/` | The same for `devices` or `interfaces`, a list of ids |

## Profiles {#profiles}

- The community and the keys are write-only. `has_secrets` says if there are any.
- On a change, send only what you change. `null` removes a key.
- `params` can hold `mac_vlan_contexts` (`auto`, `always`, `off`), `mac_max_vlans` (1 to 1024, default 128) and
  `mac_budget_s` (5 to 600 seconds, default 120).

## MAC addresses {#mac-api}

| Call | What it does |
|---|---|
| `GET /api/monitoring/devices/<id>/macs/` | By port, with whether it is an uplink and why. `limit=0` gives all. `view=observed` gives a whole stack |
| `GET /api/monitoring/interfaces/<id>/macs/` | One port. `state=all` has those that are gone. Page with `cursor` |
| `GET /api/monitoring/mac-sightings/` | One row for each address in the network, at its location |
| `POST /api/monitoring/devices/<id>/mac-refresh/` | Reads the whole table. 202 with a `run_id`, or `queued_on_outpost` |
| `GET /api/monitoring/mac-refresh/<run_id>/` | How it is going |

## Many devices at once {#bulk}

| Call | What it does |
|---|---|
| `POST /api/monitoring/snmp-drift/bulk-poll/` | Reads them |
| `POST /api/monitoring/snmp-drift/bulk-mac-refresh/` | Reads their MAC tables |
| `POST /api/monitoring/snmp-drift/bulk-sync/` | Accepts everything from the last reading |
| `GET /api/monitoring/snmp-drift/bulk-runs/<run_id>/` | How it is going, for the user who started it |

The body is `{"devices": [id, …]}`, at most 5,000. The answer is 202 with a `run_id`. It is 200 with `run_id: null` when
there was nothing to do here, for example when Outposts read them all. A 503 means that no worker is running.

## Sensors {#sensors}

`GET /api/monitoring/snmp-sensors/export/` gives a pack, and `POST /api/monitoring/snmp-sensors/import/?replace=0` reads
one. With `replace=1`, sensors with the same slug are overwritten.

## Neighbours {#neighbours}

| Call | What it does |
|---|---|
| `GET /api/monitoring/neighbors/` | The list. `state` (`unknown`, `known`, `ignored`, `gone`, `all`), `kind` (`switch`, `ap`, `phone`, `other`), `q`, `site`, `device`, `page_size` up to 500 |
| `GET /api/monitoring/neighbors/<id>/` | One, with `prefill` for a new device |
| `POST /api/monitoring/neighbors/ignore/` | `ids`, at most 1,000, and `ignored` |
| `POST /api/monitoring/neighbors/<id>/match/` | `device`, or `null` to let Danbyte decide again |
| `POST /api/monitoring/neighbors/<id>/add/` | A new device, with `connection`: `address`, `port`, `cable`, `cable_type` |
| `GET /api/discovery/follow/` | The profiles you can follow with, and why the others can't be used |
| `POST /api/discovery/follow/` | `profile`, with `devices` or `prefix`, `steps` and `limit`. 409 when it can't start |
| `POST /api/discovery/runs/<id>/cancel/` | Stops it |
| `GET /api/monitoring/topology/unknown-neighbors/` | Cards and lines for the topology map |
