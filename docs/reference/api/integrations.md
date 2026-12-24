---
icon: lucide/refresh-cw
---

# Integrations API

The endpoints behind [ServiceNow](../../features/servicenow.md), [Catalyst Center](../../features/catalyst-center.md) and the [hypervisors](../../features/external-sync.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

`GET /api/integrations/settings/connections/` answers how each integration of the tenant is doing, without addresses.

## ServiceNow {#servicenow}

| Call under `/api/servicenow-connections/` | What it does |
|---|---|
| `POST <id>/test/` | Always 200. `status` is `ok`, `partial` or `failed`, with `tables` |
| `GET <id>/columns/?table=cmdb_ci_netgear` | The columns of a table. 502 with `code` and `retry_after` when ServiceNow fails |
| `GET setup-script/?user=danbyte.sync` | The script: `user`, `setup`, `undo` |
| `GET`, `PUT <id>/setup/` | `tables`, `assets`, `locations`, `rules`, `columns`. `PUT` replaces all of it and starts a run, unless `sync` is `false`. `schedule` can go with it |
| `POST <id>/preview/` | What that setup would do |
| `GET <id>/fields/`, `<id>/locations/`, `<id>/asset-categories/` | What can be chosen, for each `?table=` |
| `POST <id>/sync/`, `GET <id>/runs/`, `GET <id>/models/` | Start a run, the runs, models without a type |
| `GET <id>/accepting/` | The accept that runs, or the last one |

- `rules` has `danbyte`, `servicenow` or `merge` for each field.
- A column has `column`, `rule`, and `custom_field` (an id), `create` (`key`, `label`, `type`) or `tag: true` with a `prefix` of up to 40 characters.

| Call under `/api/servicenow-changes/` | What it does |
|---|---|
| `GET` | The review. Filters `connection`, `device`, `kind`, `search`, `ignored` |
| `POST <id>/accept/` | The `version` that was shown, and `choices` for each field. A new device also takes `site_id`, `role_id`, `device_type_id`. 409 with the new `change` when a side moved |
| `POST <id>/pick/` | `device_id` for an unclear match |
| `POST accept-selected/`, `ignore-selected/`, `restore-selected/` | Up to 100 `ids` |

`/api/servicenow-links/` lists the linked devices, and `DELETE` unlinks one.

## Catalyst Center {#catalyst-center}

| Call under `/api/catalyst-connections/` | What it does |
|---|---|
| `POST <id>/test/` | Always 200, with `status`, `version`, `checks` |
| `GET <id>/diagnostics/` | The file for a report |
| `GET <id>/places/` | Areas and buildings with the number of devices |
| `GET`, `PUT <id>/setup/`, `POST <id>/preview/` | The setup, and what it would do |
| `POST <id>/sync/`, `GET <id>/runs/`, `GET <id>/models/` | As for ServiceNow |
| `GET <id>/accepting/` | As for ServiceNow |

`/api/catalyst-changes/` is the review. `pick` with an empty `device_id` makes it a new device. The calls for several take up to 50 ids. `module-models` answers what an accept would ask about modules, and `modules` on the accept is the answer. `/api/catalyst-links/` is as for ServiceNow.

## Accept many {#accept-many}

`accept-selected/` with `"background": true` takes up to 10,000 ids of one connection. With more than 10 it answers 202 with `run`, or 409 when one is running already.

`accepting/?ids=1` also has the changes it hasn't come to. `?left=<run id>` has those it couldn't accept, for a week.
