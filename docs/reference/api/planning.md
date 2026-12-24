---
icon: lucide/square-kanban
---

# Planning API

The endpoints behind [planning](../../features/planning.md), under `/api/planning/`. Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `boards/`, `statuses/`, `labels/`, `milestones/` | Boards and what is on them. Filter `board` |
| `tasks/` | Filters `board`, `status`, `assignee`, `label`, `milestone`, `q`, `open=1`, or `object_type` with `object_id` |
| `DELETE tasks/<id>/?keep_changes=` | With open changes and no `keep_changes`, answers 409 with `open_changes` |
| `GET tasks/overdue/`, `POST tasks/<id>/dismiss-overdue/` | Your late tasks on an object, and hiding the warning |
| `links/` | Which objects a task is about |
| `GET assignable-users/` | Who can get a task |
| `GET planned/` | All that is planned: `kind`, `site`, `person` (an id or `me`), `start`, `end`, `late=1`, `undated=1`. Pages of at most 200 |
| `GET calendar/?start=&end=` | The calendar. `calendar.ics?token=` is for calendar apps |

## Planned changes {#planned-changes}

| Call under `planned-changes/` | What it does |
|---|---|
| `GET /` | Filters `task`, `no_task=1`, `responsible`, or `object_type` with `object_id` |
| `POST /` | Plans one: `object_type`, `object_id`, and the form's whole `payload`. Optional `task`, `title`, `planned_for`, `responsible`, `note`. `"kind": "create"` has no `object_id` |
| `GET map/` | All open ones, by object |
| `POST <id>/apply/` | Applies it |
| `POST apply-many/` | `ids`. `"preview": true` writes nothing, `"force": true` overwrites |
| `POST <id>/cancel/` | Puts it aside |
| `POST link/` | Proposes a cable: `a`, `b` and the fields of a cable |
| `POST <id>/accept/`, `reject/` | Decides on a link. `reject/` takes `reason` |

- Only the fields that differ are kept. What and which object can't be changed later. The title, date, task and responsible user can.
- `task` can be `null`.

| Answer of `apply/` | When | Then |
|---|---|---|
| 409 | The live value has changed | Send `"force": true` |
| 409 `rule_blocked` | A compliance rule stops it | Send `past_rule` with a reason |
| 409 `would_fail` | You sent `"check": true`, and a rule would fail | Read `rules` |
