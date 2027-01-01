---
icon: lucide/drafting-compass
---

# Blueprints API

The endpoints behind [blueprints](../../features/blueprints.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Blueprints

| Call | What it does |
|---|---|
| `/api/blueprints/` | `site`, `usable_at` and `global=1` filter by where it can be used |
| `POST /api/blueprints/check/` | Checks a `body` without saving it. `errors` stop it, `warnings` don't: a rack or tray outside its floor plan, or two racks in one place |
| `POST /api/blueprints/parse/`, `dump/` | YAML to values, and back |
| `GET /api/blueprints/kinds/` | The fields of each kind |
| `GET /api/blueprints/<id>/versions/` | Versions. `versions/diff/?from=&to=` compares two, `versions/<n>/restore/` brings one back |
| `GET /api/blueprints/<id>/export/`, `POST /api/blueprints/import/` | The file. `{"text", "name", "owning_site_id"}` |
| `GET`, `POST /api/blueprints/capture/` | What a site has, and a body made from it. Nothing is saved |
| `GET /api/blueprints/<id>/used-by/` | Blueprints that include it, at most 50 |

## Deploy

1. `POST /api/blueprints/<id>/plan/` with `site_id`, `location_id`, `values`, `overrides` and `adopt` answers the review and a `token`.
2. `POST /api/blueprints/<id>/deploy/` with the same and the `token` makes it. Or `stage/`, with `title`, `planned_for`, `responsible` and `note`.

- When something changed, it answers 409 with `reason` and a new `plan`. Nothing was made.
- `overrides` has your own values for those that were picked, by `where`. `adopt` is a list of `where`.
- Each object has a `role`: `created`, `adopted`, `existing` or `changed`.
- `checks` has `kind` (`space`, `power`, `cooling`, `weight`, `floor_plan`) and `level` (`warning` or `info`).

## Deployments

| Call | What it does |
|---|---|
| `GET /api/blueprint-deployments/` | Filters `blueprint`, `site`, `state`, `person` |
| `GET /api/blueprint-deployments/<id>/compare/` | Each object `unchanged`, `changed`, `missing` or `hidden` |
| `GET /api/blueprint-deployments/<id>/removal/`, `POST …/remove/` | The review, and the deletion with its `token`. `include` names changed objects to delete too |
| `POST /api/blueprint-deployments/<id>/upgrade-plan/`, `upgrade/`, `stage-upgrade/` | As for a deployment. `overwrite` and `remove` name the rows you ticked |
| `GET /api/blueprint-deployments/for-object/` | The deployments that made one object |
| `GET /api/blueprints/<id>/drift/` | Which of the newest 100 deployments differ now |

In an upgrade, each row has a `state`: `new`, `changed`, `conflict`, `gone` or `same`. In a conflict, `from` is what is there, `to` the new value, and `was` what the old version said.
