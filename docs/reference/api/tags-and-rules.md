# Tags and rules API

The calls behind [Rules on software](../../features/software-rules.md) and [Automatic tags](../../features/automatic-tags.md).
Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `GET /api/compliance/fields/?object_types=device` | The fields a condition can use. A field of kind `has` lists its `parts` |
| `POST /api/compliance/installed/` | What is on your hosts now, at most 50, with `hosts` for each. With `search` it gives names, without it versions |
| `POST /api/compliance-rules/preview/` | Counts for a rule that isn't saved: `in_scope`, `failing` and `unknown` for each type |
| `GET /api/compliance-rules/<id>/results/?state=unknown` | The hosts that were not checked. `failed` and `passed` give the others. `object_type` picks one type |
| `GET`, `POST /api/tag-rules/` | The rules that set tags. `PATCH` and `DELETE` on `/<id>/` |
| `POST /api/tag-rules/preview/` | Counts and hosts for a rule that isn't saved: `tag`, `untag`, `not_checked`. `id` names the rule being edited |
| `GET /api/tag-rules/<id>/hosts/?state=tagged` | The hosts of a rule. `not_checked` and `exception` give the others |
| `POST`, `DELETE /api/tag-rules/<id>/exceptions/` | Leaves a host out, or takes it in: `{"object_type": "device", "object_id": "…"}` |
| `GET /api/tags/<id>/uses/` | What the tag decides. `door: true` means it gives access, so no rule can set it |

## A condition on software

```json
{
  "kind": "has",
  "field": "package",
  "negated": true,
  "match": {
    "names": ["IGSS*"],
    "version": {"cmp": "lte", "value": "11"}
  }
}
```

- `field` is `package`, `software`, `service` or `port`.
- `negated: true` means "is not installed", or "is not open".
- `cmp` is `is`, `is_not`, `lt`, `lte`, `gt`, `gte`, `between` (with `to`) or `unknown`.

| `field` | Parts of `match` |
|---|---|
| `package` | `names`, `version`, `publisher`, `seen_within` in days |
| `software` | `names`, `version`, `applications` and `groups` as ids |
| `service` | `names`, `ports`, `protocol`, `monitored` |
| `port` | `ports`, `products`, `version`, `protocol`, `accepted` |

At most 20 names and 50 ports.

## A tag rule

```json
{
  "name": "Old IGSS",
  "object_types": ["device", "virtualmachine"],
  "condition": {"kind": "has", "field": "package", "match": {"names": ["*IGSS*"]}},
  "steps": [
    {"version": {"cmp": "lte", "value": "11"}, "tag_ids": [12]},
    {"version": {"cmp": "between", "value": "12", "to": "14"}, "tag_ids": [13]}
  ],
  "keep": false,
  "take_over": false
}
```

- At most 10 steps. Without versions there is one step, with `version` as `null`.
- Steps with versions need exactly one package or software in `condition` that is installed, without a `version` of its own.
- After a change the rule runs in the background. `checked_at` says when it last ran, and `error` why it stopped.
- `POST /api/compliance-rules/` takes `fail_tag_ids`: the tags of a host while it fails the rule.

## Tags on an object

Each tag of an object has `automatic`. It is `null` for a tag set by hand:

```json
{"name": "SCADA", "automatic": {"since": "2026-12-24T01:10:00+00:00",
  "rules": [{"id": "…", "name": "Old IGSS", "kind": "tag_rule"}]}}
```

- `tag_ids` replaces the tags that were set by hand. The tags of rules stay, with or without them in the list.
- An export of devices or virtual machines has a column `automatic_tags`. An import doesn't set those tags by hand.
