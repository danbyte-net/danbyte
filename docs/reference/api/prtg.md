---
icon: lucide/monitor-dot
---

# PRTG API

The endpoints behind [PRTG](../../features/prtg.md). Every field with its type is in the [OpenAPI reference](../api.md)
on your own Danbyte. This page has the rules and limits that one can't say.

All are under `/api/prtg/`, for the active tenant, and answer 404 while PRTG is off. Lists take `?connection=`. A 502
has PRTG's own answer.

## Connection

| Call | What it does |
|---|---|
| `connections/` | List, add, change, delete |
| `GET connections/defaults/` | PRTG's status codes, and the statuses each can become |
| `POST connections/<id>/test/` | Tests it. 502 when it fails |
| `POST connections/<id>/check-writes/` | What PRTG can create: `v2`, `seed` or `none` |
| `POST connections/<id>/status-now/` | Reads now |
| `POST connections/<id>/plan-now/` | Plans now. Writes nothing to PRTG |
| `POST connections/<id>/maintenance-now/` | Sets the pauses now. 400 while `sync_maintenance` is off |
| `POST connections/<id>/rotate-hook-token/` | A new token for notifications, shown once |
| `GET connections/<id>/prtg-devices/` | PRTG's devices, read live |
| `GET connections/<id>/layout-preview/` | The groups of a layout, for up to 500 devices and VMs. `layout`, `regions`, `locations` and `root` try one that isn't saved |
| `GET connections/<id>/credential-state/` | If a login is set for `sections` on the `objid`. Never the login itself |
| `GET groups/?connection=<id>` | PRTG's groups and probes. `refresh=1` reads them again |

- `api_key` is write-only. `api_key_set` says if there is one.
- `status_interval_seconds` is 60 to 3600.
- `api_v2_url` must have the same host as `url`. Empty uses port 1616 for HTTPS and 1615 for HTTP.
- `state_map` takes `up`, `degraded` or `down` for the codes 3, 4, 5, 10, 13 and 14. The others are always `unknown`.
- `provision_scope` is `policies` (default) or `checks`. With `checks`, only objects that have a PRTG check on one of
  the connection's engines are planned. It can only be set here.
- `logins_held` is `true` when a change stopped the sending of
  [logins](../../features/prtg/logins.md#who-may-send-logins). To start it again, send `logins_held: false` with
  `logins_to` as you read it. The answer is 409 with the code `moved` when the address has changed since.

## Sensors

| Call | What it does |
|---|---|
| `GET sensors/` | Filters: `device`, `virtual_machine`, `ip_address`, `interface`, `service`, `state`, `kind`, `probe`, `group`, `alarms=1`, `hide_paused=1`, `search`. `ordering` is `name`, `-name` or `alarms` |
| `GET sensors/summary/` | Counts, with the same filters |
| `GET sensors/<id>/channels/` | The channels |
| `GET sensors/<id>/history/` | `range` is `1h`, `24h` or `7d`. `channel` gives one. At most 400 points each |
| `POST sensors/<id>/acknowledge/` | `note`. 400 when it isn't down, or `write_acknowledgements` is off |
| `POST sensors/<id>/pause/`, `POST sensors/<id>/resume/` | `minutes` is 1 to 527040. Without it, until resumed |
| `GET device-status/` | The status for a `device`, `virtual_machine` or `ip` |
| `GET device-states/`, `GET vm-states/` | One status for each linked device or VM |

Channels and history are read from PRTG at most once per read interval. `stale: true` means that PRTG didn't answer and
you got the last values.

`GET /api/devices/?prtg=` filters devices: `linked`, `unlinked`, `up`, `degraded`, `down` or `unknown`.

### Add a sensor

| Call | What it does |
|---|---|
| `GET connections/<id>/sensor-kinds/` | The kinds, kept a day. `refresh=1` reads them again |
| `GET connections/<id>/device-templates/` | PRTG's device templates, kept a day |
| `GET links/<id>/sensor-schema/?kind=` | The fields a kind takes |
| `POST links/<id>/scan/` | Scans the device for `kind`, for example its interfaces. Needs API v2 |
| `POST links/<id>/sensors/` | Adds one. `kind`, `params`, and `interfaces` with at most 50 rows of the scan |
| `POST links/<id>/discover/` | Starts PRTG's auto-discovery, with a `template` if you like |

Send your own `request_id` when you add one. If you must send the call again, it finds the sensor instead of making
another. The answer is 409 while something else writes to the connection.

### Pins and sensors turned off

| Call | What it does |
|---|---|
| `sensor-pins/` | The pins of one `device`, `virtual_machine`, `ip_address`, `interface`, `vm_interface` or `service`. At most 24 each. Without `channel_id` the whole sensor is pinned |
| `POST sensor-pins/reorder/` | The object and `order`, a list of pin ids |
| `PUT sensor-overrides/` | `definition_key` and `enabled`, for a `device` or `virtual_machine`. `false` turns the sensor off there, `true` makes an optional one required |
| `DELETE sensor-overrides/` | The policies decide again |

A sensor can only be pinned on an object it watches. Otherwise the answer is 400.

## What PRTG should have

| Call | What it does |
|---|---|
| `policies/` | A `profile` is required, and `group_id` unless `use_layout` is set. A lower `priority` goes first |
| `GET policies/<id>/matches/` | The devices and VMs it matches now, limited to those you may view |
| `profiles/` | The sensors are in `definitions`. Writing it replaces the list. Keep a row's `id` to change that row |
| `GET profiles/kinds/`, `POST profiles/starter/` | The kinds with a short form, and the starter profile |
| `credentials/` | `password`, `token_secret` and `private_key` are write-only |
| `GET plan/` | What PRTG has and would get, for one `device` or `virtual_machine`. Doesn't ask PRTG |
| `retire-rules/` | `statuses` and `tags` are slugs, at least one of them. `action` is `pause`, `delete` or `nothing` |
| `adoption-rules/` | `scope` is `name`, `group`, `probe` or `ip` |
| `links/` | List, read and delete (unlink). `links/<id>/pause/` and `links/<id>/resume/` pause the whole device |

A profile, policy or login that is in use can't be deleted (400).

## Review queue

| Call | What it does |
|---|---|
| `GET changes/` | `state` is `open`, `applied`, `dismissed`, `handled` or `all`. `device`, `virtual_machine` or `object` gives one object's rows |
| `GET changes/counts/` | How many are open, applied and dismissed |
| `POST changes/<id>/apply/`, `POST changes/<id>/dismiss/`, `POST changes/<id>/restore/` | 400 when it can't be written |
| `POST changes/<id>/decide/` | One of `link`, `remote` or `create`, for a row that needs a decision |
| `POST changes/apply-all/` | All ready rows. Removals, decisions and devices without a place are left out |
| `POST changes/apply-selected/`, `POST changes/dismiss-selected/` | `ids`, at most 500. Removals **are** applied when you name them |
| `POST changes/apply-object/` | Plans one object and writes its ready rows, without removals. 409 while something else writes |

- Without `state`, the list has every row that isn't dismissed, also applied ones. `ignored=1` gives the dismissed ones.
- `applicable` says if a row can be applied now. `destructive` marks removals.
- Changing `prtg_sync` or `prtg_host` on a device or VM plans it at once. The answer then has `prtg_plan`.

## Delete a device in both

`DELETE /api/devices/<id>/` and `DELETE /api/virtual-machines/<id>/` take:

| Parameter | |
|---|---|
| `prtg` | `keep` (default), `remove` or `pause` |
| `prtg_force=1` | With `remove`, also deletes a PRTG device that Danbyte didn't create. Without it, that one is paused |

`/api/devices/bulk-delete/` and `/api/virtual-machines/bulk-delete/` take the same two in the body. Anything else than
`keep` needs *change* on PRTG device links, or the answer is 403.

## Notifications from PRTG

`POST /api/prtg/hook/<token>/` needs no login, only the token. It takes `sensorid` or `deviceid`, and answers 202.

- 400 without either of them, and 429 after 60 in a minute for one connection.
- 404 for a wrong token, and when notifications, the connection, the tenant or PRTG is off.
