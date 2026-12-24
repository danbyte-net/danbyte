---
icon: lucide/target
---

# SLA API

The endpoints behind [SLAs](../../features/sla.md), under `/api/monitoring/`. Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

A reader who may not see all members gets partial figures, with the number of hidden ones, and never a credit.

## Agreements

| Call | What it does |
|---|---|
| `sla-agreements/` | `current` has the figure of the open period |
| `GET sla-agreements/<id>/figures/?period=` | One period: `current`, `previous` or such as `2026-08` |
| `GET sla-agreements/<id>/periods/`, `GET sla-agreements/<id>/revisions/` | All periods, and the rules over time |
| `GET sla-agreements/<id>/analysis/` | Worked out now, for a `period` or `since` and `until`. `bucket` is `day` or `hour`. Filters: `group`, `site`, `member`, `kind`, `redundancy` |
| `POST sla-agreements/<id>/recompute/` | Works it out again |
| `POST sla-agreements/<id>/sync-template/` | Copies the rules of the template |
| `POST sla-status/` | The SLAs and availability of many objects: `kind`, at most 5,000 `ids`, and `frame` |

- `count_stale_as` is `down` or `unmeasured`.
- `burn_alerts` has at most four rules: `name`, `long_min`, `short_min`, `burn`, `on`.
- An agreement takes at most eight latency objectives.

## What is in one

| Call | What it does |
|---|---|
| `sla-check-groups/` | `items` are the checks |
| `sla-members/`, `POST sla-members/bulk-add/` | At most 1,000 in a call. A stack is `api.virtualchassis`. A circuit takes `monitor_ip`. `excluded: true` keeps a device out of the selector |
| `sla-exclusions/` | Time that doesn't count |
| `holiday-calendars/` | `dates` is a list of `date`, `name` and `yearly`, from 1970 to 2099 |
| `sla-templates/` | `GET sla-templates/<id>/agreements/` says which differ, `POST sla-templates/<id>/sync/` copies the rules |
| `sla-incident-causes/`, `sla-incident-follow-ups/` | `unit` and `started_at` name the incident |

## Reports

| Call | What it does |
|---|---|
| `GET sla-agreements/<id>/report/?period=&file=` | `file` is `pdf` or `csv` |
| `POST sla-agreements/<id>/send-report/` | `period`, and `recipients` for one time only |
| `GET sla-agreements/overview-report/` | All agreements |
| `GET sla-agreements/<id>/metrics/`, `GET sla-agreements/metrics/` | The figures of each period. JSON without `file=csv` |
| `sla-report-schedules/`, `POST sla-report-schedules/<id>/send-now/` | `agreement` is `null` for the overview. `last_error` and `failures` say how it goes |
