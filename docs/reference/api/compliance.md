---
icon: lucide/shield-check
---

# Compliance API

The endpoints behind [Compliance](../../features/compliance.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

Reading needs *view* on compliance rules.

| Call | What it does |
|---|---|
| `/api/compliance-rules/` | Rules. `scope` and `condition` are [trees](#expression-trees), `null` for none. `refs` names what they point at |
| `POST /api/compliance-rules/preview/` | Tests a rule without saving it. At most 25 objects of each type as a sample |
| `GET /api/compliance/fields/?object_types=…` | The fields and operators for these types |
| `GET /api/compliance/summary/` | The overview: totals, one row for each rule, and `top_offenders` |
| `GET /api/compliance/evaluate/` | The violations, 5,000 at most. Filters below |
| `GET /api/compliance-rules/<id>/violations/` | The objects that fail one rule |
| `GET /api/compliance-rules/<id>/results/` | Stored results of a [check on connections](../../features/compliance/checks.md#connections). `state` is `failed`, `unknown` or `passed` |
| `GET /api/compliance/run/`, `POST /api/compliance/run/` | How the background run stands, and asking for one |
| `GET /api/compliance/devices/<id>/` | One device. It also needs *view* on it |
| `GET /api/compliance/packs/`, `GET /api/compliance/packs/<key>/` | Rule packs, and what each rule would find. Saves nothing |
| `POST /api/compliance/packs/<key>/` | `add` with keys of rules, `update: true` to take what is new |
| `POST /api/compliance/triage/` | `action`, `items`, `until` and `note` |

- `evaluate/` can be narrowed with `severity`, `object_type`, `rule`, `object`, `site`, `tag`, `state` and `q`. The
  totals stay whole.
- On a rule, `error` says why it is broken, and `not_checked` why there was nothing to judge.
- `action` is `acknowledge`, `snooze` (needs `until`) or `clear`, for 1,000 items at most. All are done or none.

## Trees {#expression-trees}

```json
{"kind": "group", "op": "and", "terms": [
  {"kind": "cmp", "field": "role", "cmp": "in", "values": ["<role id>"]},
  {"kind": "cmp", "field": "name", "cmp": "matches", "value": "^srv-"},
  {"kind": "empty", "field": "cf.owner", "negated": true}
]}
```

`cmp` is `=`, `!=`, `~`, `!~`, `>`, `<`, `>=`, `<=`, `matches` or `not_matches` with a `value`, or `in` or `not_in` with
`values`.

| Limit | |
|---|---:|
| Groups in groups | 3 |
| Conditions in a tree | 50 |
| Values in a condition | 200 |
| Characters in a value | 255 |
| Size of a tree | 16 KB |

A wrong tree is refused with 400, and the `path` of each fault. Every id must belong to the tenant and be one that you
may view.

## Filters in the address of the page {#filters-live-in-the-url}

The page keeps its filters in its address, so you can bookmark or send it:

```text
/compliance?tab=violations&severity=critical,warning&type=device&state=open
```

Others are `q`, `rule`, `device`, `site` (`none` for no site), `tag` and `group=rule`. On the overview: `rq`,
`failing=1` and `by=severity` or `by=type`.
