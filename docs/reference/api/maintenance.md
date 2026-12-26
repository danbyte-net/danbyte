---
icon: lucide/wrench
---

# Maintenance API

The endpoints behind [maintenance and outages](../../features/maintenance.md), under `/api/monitoring/`. Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `maintenance-events/` | Events. Filters `kind`, `status`, `provider`, `open=1`, `active_at=<time>`, `object_type` with `object_id`. Creating takes `impacts` too |
| `maintenance-events/bulk-update/`, `bulk-delete/` | `ids`, with `fields` (`status_id`, `description`) or `dry_run` |
| `event-impacts/` | What an event touches. Filter `event`, or `object_type` with `object_id` |
| `GET /api/device-dependencies/impact/?device=<id>&device=<id>` | What goes down with these devices, as `impacts` |

A repeating event has `recurrence` (`""`, `daily`, `weekly`), `recurrence_weekdays` (0 is Monday), `recurrence_start_time` (`HH:MM`),
`recurrence_duration` in minutes, and `timezone`. An event counts for `active_at` only while it runs.

## From a provider {#ingest}

```http
POST /api/monitoring/maintenance-events/ingest/
Authorization: Token <token>

{
  "provider": "carrierone",
  "external_ref": "MAINT-77031",
  "kind": "maintenance",
  "status": "confirmed",
  "name": "Fiber splice, span DK-31",
  "starts_at": "2026-08-20T22:00:00Z",
  "ends_at": "2026-08-21T02:00:00Z",
  "raw_email": "…",
  "impacts": [{"object_type": "circuit", "object_id": "…", "level": "degraded"}]
}
```

- The token needs *add* and *change* on maintenance events.
- `provider` with `external_ref` finds the event. The first call answers 201, the next ones change it and answer 200.
- The provider and the status must exist, or the answer is 400.
- `impacts` replaces those of the event. Ones the token can't view stay.
