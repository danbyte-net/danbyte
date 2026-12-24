---
icon: lucide/arrow-down-up
---

# Import and export API

The endpoints behind [Import & export](../../features/import-export.md), for all types that have it. `GET /api/io/types/` lists them.

| Call | What it does |
|---|---|
| `POST /api/io/<type>/import/` | Imports |
| `GET`, `POST /api/io/<type>/export/` | Exports. `fmt` is `csv`, `xlsx` or `json`, `ids` limits the rows. Any field of the type can be a filter, such as `?vrf=<id>` |
| `GET /api/background-runs/` | Your runs. `kind`, `object_type`, `active`, `mine`, `limit` |
| `GET /api/background-runs/<id>/` | One run: `state`, `done`, `total`, `counts`, and the first 200 failed rows in `issues` |
| `POST /api/background-runs/<id>/cancel/`, `continue/` | Stops, or goes on |
| `GET /api/background-runs/<id>/failed-rows/`, `download/` | The failed rows, or the file of an export |

`state` is `queued`, `running`, `done`, `cancelled` or `failed`.

## Import {#from-a-script}

Send a `file` (multipart), or `content` with `format` (`csv` or `json`), or `rows` as a JSON list.

| Field | Meaning |
|---|---|
| `dry_run` | Only checks. `preview` has what each row would do |
| `only_if_valid` | Checks all rows first, and imports nothing if one has an error |
| `background` | A file with more than 200 rows becomes a run. Answers 202 with `run` |
| `start_row`, `limit` | A part of the file. The first row is 1 |
| `filename` | Shown in the change log and the list of runs |

```json
{"total": 5000, "created": 3397, "updated": 0, "errors": [], "imported": true,
 "dry_run": false, "preview": [], "not_processed": 1603, "continue_from": 3398}
```

Without `background`, a large file may not be finished in time. `not_processed` is then the number of rows left. Send the same file again with
`"start_row"` set to `continue_from`.

| Answer | When |
|---|---|
| 404 | The type belongs to an integration that is turned off |
| 409 | The same `Idempotency-Key` with other content |
| 413 | Too large to do in a request. Send `background` |
| 503 | `background` without a job queue |

## Sending it twice

Add the header `Idempotency-Key` with any text of up to 200 characters. The same call with the same key within 24 hours answers with the first run and doesn't
start another. This works for every call that takes `background`.

## Export

An export has all rows, or it is an error. More than 5,000 rows, or more than a request can take, needs `background`.
