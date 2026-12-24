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

- Write tags by id: `tag_ids` on an object, `add_tag_ids` and `remove_tag_ids` in a bulk update. A name isn't accepted.
- An id must be a tag that the tenant can use, or the answer is 400 and nothing is written. These calls never make a tag.
- Filter a list with `?tag=<slug>` or `?tag_id=<id>`. Several must all match. See [Filtering by tag](../api.md#filtering-by-tag).
- An object has its values in `custom_fields`, by key. An object reference is the id of the object.
