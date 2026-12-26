---
icon: lucide/scan-search
---

# Discovery API

The endpoints behind [Discovery](../../features/discovery.md), under `/api/discovery/`. Every field with its type is in
the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

All but `status/` answer 404 while Discovery is off for the installation or the tenant. The permissions are on
[Scope and safety](../../features/discovery-safety.md#permissions).

## Settings {#switches-and-settings}

| Call | What it does |
|---|---|
| `GET status/` | Whether Discovery is on, for the installation and the tenant |
| `PATCH deployment/` | `enabled`, for all tenants. 409 while `DANBYTE_DISCOVERY_ENABLED` is set |
| `GET settings/`, `PATCH settings/` | `deny_subnets` (at most 500), `transports` (`ssh_key`, `ssh_password`, `winrm`), `nmap`, `auto_accept` and `auto_map` (`off`, `named`, `name`) |

The switch of the tenant is `discovery_enabled` on `/api/integrations/settings/`.

## Profiles {#profiles}

| Call | What it does |
|---|---|
| `profiles/` | `kinds` is a list of `service_scan` (open ports) and `inventory` (installed software). Filter: `kind` |
| `POST profiles/<id>/run/` | **Run now**. 202 with the first run, and all of them in `runs`: one for each of `kinds`. 409 with the reason when it can't. `accept_new_host_keys` for one run |
| `POST profiles/bulk-run/` | `ids`, at most 100. The answer has `started` and `refused`, each refused one with its reason. Never accepts new host keys |
| `GET profiles/<id>/hosts/` | What it would read, and why not. Contacts nothing. `kind` picks one of the two |
| `GET profiles/<id>/host-keys/` | Keys that wait to be accepted |
| `POST profiles/bulk-update/`, `POST profiles/bulk-delete/` | Only `enabled` can be changed for many |
| `GET policy-scopes/`, `GET outposts/` | For the form: the policies whose scope can be copied, and the Outposts |

| Field | |
|---|---|
| `site_ids`, `prefix_ids`, `device_ids`, `virtual_machine_ids`, `region_ids`, `vrf_ids`, `platform_ids`, `device_type_ids`, `device_role_ids` | The scope |
| `scope_global` | The whole tenant. It needs `confirm_global: true` in the same call |
| `interval_hours` | 0 to 2160. 0 runs only by hand |
| `max_concurrency`, `timeout_seconds` | 1 to 16, and 10 to 600 |
| `ports`, `connects_per_second` | An empty list is the default. `rate_cap` is the most you can set |
| `scan_engine`, `nmap_version_intensity`, `nmap_timing` | `builtin` or `nmap`, 0 to 5, 2 to 4 |
| `runs_on`, `outpost_id` | `server`, `outpost` or `host` |
| `auto_accept` | `off`, `high`, `medium`, `all`, or empty for the tenant's. `accepts` says what the next run accepts, and `accept_note` why it is less |
| `auto_map` | `off`, `named`, `name`, or empty for the tenant's. `maps` says what the next run maps |
| `authorisation` | Writing it saves your name and the time. A change that [needs it again](../../features/discovery-safety.md#authorisation) empties it unless you send it in the same call |
| `kind` | From before 0.22, when a profile did one of the two. It can still be sent for a new profile that does one. Reading gives the first it was given. Send `kinds` to change it |
| `last_run`, `last_runs` | The last run, and the last of each of `kinds` |
| `blocked_reason`, `next_run_at` | Why it can't run, and when it runs next |

## Runs {#runs}

| Call | What it does |
|---|---|
| `GET runs/`, `GET runs/<id>/` | With `counts`, `errors` and `outstanding`, the hosts that Outposts still have |
| `GET runs/<id>/hosts/` | Each host: `status`, `message`, `transport`, `credential_source` and `attempts` |
| `GET runs/<id>/host-keys/` | Keys that wait to be accepted |

Following neighbours is on the [SNMP page](snmp.md#neighbours). `POST runs/<id>/cancel/` stops such a run.

## Host keys and Do not scan {#do-not-scan}

| Call | What it does |
|---|---|
| `POST host-keys/accept/` | `ids`, 1 to 500. The answer has `accepted`, `refused` and `not_found` |
| `POST exempt/` | `kind`, `id` and `exempt`, or `objects` with 1 to 500 |

`scan_exempt` on a device, VM, address or prefix can only be read there.

## What was found {#service-scans-and-findings}

| Call | What it does |
|---|---|
| `GET /api/devices/<id>/packages/`, `GET /api/virtual-machines/<id>/packages/` | The packages. `os` has the system, `windows_parts` what could be read. For Windows, `antivirus` is `found`, `none`, `unknown` or blank, and `antivirus_programs` has `name`, `builtin`, `state`, `signatures_at` and `sources` |
| `GET /api/devices/<id>/updates/`, `GET /api/virtual-machines/<id>/updates/` | The updates, the newest first. `updates` has the `state` of the last read (`read`, `refused`, `failed` or `unknown`), `read_at` and `last_updated_on` |
| `GET /api/windows-updates/` | Every update that some host has, with the number of `hosts` |
| `GET /api/windows-updates/<KB or build>/` | One update: the `builds` that brought it and the number of hosts for each `verdict` |
| `GET /api/windows-updates/<KB or build>/hosts/` | Every Windows host with its `verdict`: `installed`, `newer`, `missing`, `not_listed`, `unknown` or `other_release`. Filter with `f_verdict` |
| `GET /api/program-hosts/?name=` | The hosts that have the program or package with this whole name, with their `version`. Filters: `f_version`, `f_kind`, `f_site` |
| `GET services/` | Open ports. `current=false` also gives closed ones |
| `GET findings/` | What waits. `kind`, `ignored=true`, `acceptable=true` for those you may accept, `platform` for the hosts found with that platform. For `version`, `serial` and `dns_name`, `proposal` has `value`, `current` and `sources`. For `eol` it has `application`, `product` and `hosts`. A `software` finding of a host with an Outpost has `outpost` (`address`, `hostname`, `last_seen`) and no `evidence` |
| `POST findings/accept/` | `ids`, 1 to 500. With `background: true` up to 50,000, and 202 above 200 |
| `POST findings/ignore/` | `ids`, and `ignore` |
| `GET findings/accepted/` | What was accepted. Filters: `run`, `profile`, `automatic` |
| `POST findings/take-back/` | The `accepted` ids. `ignore` is `true` unless you say otherwise |
| `GET addresses/<id>/device/`, `POST addresses/<id>/device/` | What a new device for this address starts with, and making it. The same with `virtual-machine` |

The answer of `accept/` has `created`, `already` and `refused`, each refused one with its reason.

## For Outposts {#outposts}

An Outpost calls these with its own token, never with a user's.

| Call | What it does |
|---|---|
| `GET /api/outpost/discovery-work/` | Takes its next batch, with the logins. `Cache-Control: no-store` |
| `POST /api/outpost/discovery-results/` | `results`, at most 200, each with `item_id` and `result`. The answer has `accepted` and `refused` |
