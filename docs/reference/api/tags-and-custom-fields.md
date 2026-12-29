---
icon: lucide/tags
---

# Tags and custom fields API

The endpoints behind [tags and custom fields](../../features/tags-and-custom-fields.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `/api/tags/` | Tags. `is_global` marks one that all tenants have |
| `GET /api/tags/duplicates/` | Names that are used twice |
| `POST /api/tags/<id>/merge/` | `{"into": <id>}`. Answers `moved` and `already_tagged` |
| `GET /api/tags/<id>/uses/` | What the tag decides. `door: true` means it gives access, so no rule can set it |
| `/api/tag-rules/` | The rules that set [automatic tags](../../features/automatic-tags.md) |
| `POST /api/tag-rules/draft/` | [A rule with names](compliance.md#draft), checked and tested. Saves nothing |
| `POST /api/tag-rules/preview/` | Counts and hosts for a rule that isn't saved: `tag`, `untag`, `not_checked`. `id` names the rule being edited |
| `GET /api/tag-rules/ready-made/` | The [ready-made rules](../../features/automatic-tags.md#turn-on-a-ready-made-rule): how many hosts each fits, and your `rule` if it was turned on. `waits` says what was not read |
| `POST /api/tag-rules/ready-made/` | Turns rules on and off: `{"items": [{"key": "use-games", "enabled": true, "tag_id": 12, "not_allowed": "warning"}]}`. All of them or none |
| `GET`, `POST /api/tag-rules/ready-made/<key>/` | One of them: its programs, versions and hosts. A POST with `{"options": {…}, "all": true}` tries other choices and gives up to 500 hosts. It saves nothing |
| `GET /api/tag-rules/results/` | `not_checked`: for each enabled rule, how many hosts Danbyte has not read yet |
| `DELETE /api/tag-rules/<id>/?with_not_allowed=true` | Deletes the compliance rule made from it too. That needs *delete* on compliance rules |
| `GET /api/tag-rules/<id>/hosts/?state=tagged` | The hosts of a rule. `not_checked` and `exception` give the others |
| `POST`, `DELETE /api/tag-rules/<id>/exceptions/` | Leaves a host out, or takes it in: `{"object_type": "device", "object_id": "…"}` |

- Write tags by id: `tag_ids` on an object, `add_tag_ids` and `remove_tag_ids` in a bulk update. A name isn't accepted.
- An id must be a tag that the tenant can use, or the answer is 400 and nothing is written. These calls never make a tag.
- Filter a list with `?tag=<slug>` or `?tag_id=<id>`. Several must all match. See [Filtering by tag](../api.md#filtering-by-tag).
- An object has its values in `custom_fields`, by key. An object reference is the id of the object. The values are checked: a wrong one, or a required field that is empty, gives 400.

## A tag rule

```json
{
  "name": "Old PostgreSQL",
  "object_types": ["device", "virtualmachine"],
  "condition": {"kind": "has", "field": "package", "match": {"names": ["*PostgreSQL*"]}},
  "steps": [
    {"version": {"cmp": "lte", "value": "14"}, "tag_ids": [12]},
    {"version": {"cmp": "between", "value": "15", "to": "16"}, "tag_ids": [13]}
  ],
  "keep": false,
  "take_over": false
}
```

- At most 10 steps. Without versions there is one step, with `version` as `null`.
- Steps with versions need exactly one package or software in `condition` that is installed, without a `version` of its own.
- After a change the rule runs in the background. `checked_at` says when it last ran, and `error` why it stopped.
- `condition` is a [tree](compliance.md#expression-trees), as in a compliance rule.
- `hosts` is how many hosts have a tag of the rule, of those you may view.
- `not_allowed` is the compliance rule made from it. A change of `enabled` switches both. Send `with_not_allowed: false` to
  switch only the tag rule.

## Tags on an object

Each tag of an object has `automatic`. It is `null` for a tag set by hand:

```json
{"name": "OBSOLETE", "automatic": {"since": "2026-12-24T01:10:00+00:00",
  "rules": [{"id": "…", "name": "Old PostgreSQL", "kind": "tag_rule"}]}}
```

- `tag_ids` replaces the tags that were set by hand. The tags of rules stay, with or without them in the list.
- An export of devices or virtual machines has a column `automatic_tags`. An import doesn't set those tags by hand.
