---
icon: lucide/list-checks
---

# Jobs API

The endpoints behind [Jobs](../../features/jobs.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `GET /api/jobs/periodic/` | The jobs that run by the clock, with `late`, `scheduler_running` and `scheduler_last_run`. `null` when Redis doesn't answer |
| `GET /api/jobs/periodic/<name>/` | One, with its last runs |
| `PATCH /api/jobs/periodic/<name>/` | `{"on": false}`. Superusers |
| `POST /api/jobs/periodic/<name>/run/` | Runs it now. Superusers |
| `GET /api/jobs/periodic/off/` | Which are off. For everybody signed in |
| `POST /api/jobs/bulk-requeue/`, `bulk-cancel/` | `{"ids": […]}`, at most 500. Answers `done` and `skipped` with reasons |

`<name>` is the short name, such as `discover`. `manage.py run_scheduler --list` shows them all.

A tenant's administrator sees when a job ran and how it ended, but not its messages, because those are about all tenants.
