# Tags and rules API

The calls behind [Rules on software](../../features/software-rules.md) and [Automatic tags](../../features/automatic-tags.md).
Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `GET /api/compliance/fields/?object_types=device` | The fields a condition can use. A field of kind `has` lists its `parts` |
| `POST /api/compliance/installed/` | What is on your hosts now, at most 50, with `hosts` for each. With `search` it gives names, without it versions |
| `POST /api/compliance-rules/preview/` | Counts for a rule that isn't saved: `in_scope`, `failing` and `unknown` for each type |
| `GET /api/compliance-rules/<id>/results/?state=unknown` | The hosts that were not checked. `failed` and `passed` give the others. `object_type` picks one type |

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
