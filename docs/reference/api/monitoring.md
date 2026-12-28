---
icon: lucide/activity
---

# Monitoring API

The endpoints behind [monitoring](../../features/monitoring.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say. All answers follow the
reader's sites and permissions.

## Status and results

| Call | What it does |
|---|---|
| `POST /api/monitoring/status/` | The worst status for `prefixes`, `devices`, `vms` or `ips`, at most 5,000 prefixes. `detail: true` adds the checks, at most 50 each and 25 devices or VMs a call |
| `GET /api/monitoring/addresses/` | The addresses of a `prefix`, `device` or `virtual_machine` with their checks. `state`, `search`, `ordering`, `page`, `page_size` |
| `GET /api/monitoring/checks/` | Every check. `with=figures&days=` adds availability and latency |
| `GET /api/monitoring/checks/<id>/` | One check with its figures for `days` |
| `GET /api/monitoring/explore/` | Figures by `group_by`, for `days` |
| `GET /api/monitoring/latency/` | Latency for one `kind`, for `days` |
| `GET /api/monitoring/stats/` | The charts of the Status page. `hours` is 24, 168 or 720 |
| `GET /api/monitoring/ips/<id>/checks/` | The checks of an address |
| `GET /api/monitoring/ips/<id>/history/` | Its results. Page back with `before=<id>` from `next_before` |
| `GET /api/monitoring/ips/<id>/probes/?template=` | The last ten minutes of a check that runs under a minute. Only while somebody watches the address |
| `GET /api/monitoring/interfaces/live/?ids=` | Traffic now, for at most 500 interfaces |

`hours` (at most 48) can replace `days` for the figures. Percentiles over a longer time are a weighted mean of the percentiles per hour or
day, which is close to the exact value but not equal.

## Status changes {#history}

| Call | What it does |
|---|---|
| `GET /api/monitoring/transitions/` | Every change, with counts for each filter |
| `GET /api/monitoring/ips/<id>/transitions/`, `GET /api/monitoring/devices/<id>/transitions/`, `GET /api/monitoring/prefixes/<id>/transitions/` | The same for one object |
| `GET /api/monitoring/ips/<id>/timeline/`, `GET /api/monitoring/devices/<id>/timeline/` | The status over time as `{start, end, status}` |
| `POST /api/monitoring/timeline/` | The same for `states`, at most 200 checks |

- Time: `since` and `until` with a time zone, or `days` (default 7, at most 365), or `hours`. `since` and `until` win over `hours`, and
  `hours` over `days`.
- Filters: `to_status`, `from_status`, `kind`, `template`, `source`, `engine`, `ip`, `site`, `region` (with those below), `device`,
  `device_type`, `role`, `platform`, `prefix`, `vrf`, `vlan`, `port`, `search`, `flapping=1`. Several values with a comma mean any of them.
  `tag` can be repeated, and all must match.
- `page_size` is at most 200.
- `source` is `local`, `outpost` or `zabbix`: who ran the check.

## Alerts {#alerts}

| Call | What it does |
|---|---|
| `GET /api/monitoring/alerts/` | `ip`, `device`, `template`, `since`, `until`, `root_cause`, and `explained` as `include` (default), `exclude` or `only` |
| `GET /api/monitoring/root-causes/` | `status` is `open`, `resolved` or `all` |
| `GET /api/monitoring/root-causes/<id>/` | One, with the alerts it explains |
| `POST /api/monitoring/root-causes/<id>/ack/` | Acknowledges it. `?action=unack` takes it back |
| `GET /api/monitoring/flapping/` | What is flapping |
| `POST /api/monitoring/flapping/clear/` | Confirms `state_ids`, `ip_ids` or `device_ids` as not flapping. Needs *change* on the addresses |

A port rule with `above` or `below` needs `threshold_pct`, 0–100. Without it the answer is a 400 on that field.

## Exclude and reset {#exclude}

| Call | Body |
|---|---|
| `POST /api/monitoring/ips/<id>/exclude/` | `{"excluded": true, "reason": "…"}` |
| `POST /api/monitoring/ips/<id>/reset-availability/` | `{"reason": "…"}`, with `since` for a date or `clear: true` to undo |

Both need *change* on the address. A reset without a reason, in the future or before the address was made is a 400. Clearing when there is no reset
is a 409. `GET /api/ips/?monitoring_excluded=true` lists the excluded addresses. A check that is started on an excluded address answers 409.

## Address discovery

`GET /api/monitoring/prefixes/<id>/discovery/` tells when a prefix is scanned next, what the last scan found, and why it can't run.

## Channels {#channels}

- The URL is sent as `config.url`, the PagerDuty keys as `config.routing_key` and `config.api_key`, and the Telegram token as `bot_token`.
- They are never read back. `url_set`, `routing_key_set`, `api_key_set` and `bot_token_set` say whether they are stored.
- `config.region` of a PagerDuty channel is `us` or `eu`. `sync_error` says why acknowledgements can't be read from PagerDuty, or is empty.
- `last_error` and `last_error_at` say why and when the last message wasn't sent. They are empty when it was.
- On `PATCH`, leave the key out to keep it and send an empty text to clear it.

## What a webhook gets

The body is JSON.

| `event` | When |
|---|---|
| `root_cause_opened`, `root_cause_resolved` | With `incident`, `root`, `explained` (at most 500 device ids) and `count` |
| `flapping`, `settled`, `confirmed` | A check began or stopped flapping |

Every alert also has `notify_state` and `root_cause`.
