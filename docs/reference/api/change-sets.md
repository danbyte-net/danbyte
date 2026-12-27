---
icon: lucide/file-stack
---

# Change sets API

The endpoints behind [change sets](../../features/change-sets.md), under `/api/change-sets/`. Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte.

## Add a change {#add}

Send the normal request with the set in a header:

```http
POST /api/racks/
X-Danbyte-Change-Set: 987ba55a-818b-4776-90cf-6d273397213b

{"name": "UTR-R1", "site_id": "…"}
```

The answer is 202 with the object as it will be, and `change_set`. Use its `id` in the next requests to the same set.

| Answer | When |
|---|---|
| 409 `change_set_refused` | A set can't hold this |
| 409 `change_set_not_open` | The set is merged, closed or unknown |

Nothing is written by a refusal.

## Read with the changes {#view}

Send `X-Danbyte-View: <set>` with a `GET`. The same header is in the answer: `<set>; now`, `<set>; reviewed` when the set has changed since its review, or
`live` when this call can't show it. A file answers 409 `not_live`, and a write `looking_only`.

## Sets {#sets}

| Call | What it does |
|---|---|
| `GET /` | Sets. Filters `state`, `waiting=me`, `author`, `submitted_by`, `approver` (an id or `me`), `without_approval=1`. `sites=1` adds the sites |
| `POST /` | Starts one: `name`, `description`, `risk` (`low`, `medium`, `high`), `planned_from`, `planned_to`, `impact`, `rollback`, `change_number`, `change_url` |
| `GET <id>/changes/` | The changes with the result of the last review, its `token`, the `rules` it breaks, `approval`, and the linked `problems` |
| `POST <id>/changes/<change>/remove/` | Takes a change out |
| `POST <id>/changes/<change>/settle/` | `field`, and `keep`: `mine` or `live`. In an undo, `field` can be `object`, and `keep` also `ask` |
| `GET <id>/compare/?with=<other>` | Objects that both sets change |
| `POST <id>/review/` | Reviews |
| `POST <id>/submit/` | Asks for approval |
| `POST <id>/approve/` | Technical: `token`, `comment` |
| `POST <id>/approve-business/` | Business: `token`, `plan` (from `approval.plan`), `comment` |
| `POST <id>/send-back/`, `withdraw-approval/` | `comment` |
| `POST <id>/merge/` | `token`. `solve` (`problem`, `text`, `at_fault`) also solves a linked problem: both happen, or neither |
| `POST <id>/undo/` | Prepares an undo, or merging again. Answers 201 with a new set |
| `POST <id>/close/`, `reopen/` | |
| `GET <id>/activity/`, `report/` | What happened, and the PDF |
| `POST <id>/comments/` | `text`, and `change` to write about one change. Not with an API token |
| `rules/` | The approval rules: `when` (`always`, `sites`, `types`, `tags`, `roles`, `risk`, `deletes`), `match`, `technical`, `business` and their groups |
| `GET types/` | What a set takes, and why not the others |

With `"background": true`, a large review, approval or merge answers 202 with a `run`. Without it, a review stops after 45 seconds with 409 `too_long`.

| 409 on `merge/` | Then |
|---|---|
| `not_reviewed`, `merge_failed` | Review again |
| `not_approved`, `approval_outdated` | Ask for approval, or send `reason` with *merge_unapproved* |
| `outside_window` | Send `outside_window` with a reason |
| `rule_blocked` | Send `past_rule` with a reason and *override_block* |

An API token can't approve or send back.

## Propose only {#propose}

A write by a token that may only propose answers 202:

```json
{"id": "0b6c…", "name": "UTR-R1", "proposed": true,
 "change_set": {"id": "987b…", "name": "backup-sync, 22 Dec", "url": "/change-sets/987b…",
                "detail": "Proposed in the change set backup-sync, 22 Dec. Nothing is live until a person has reviewed and merged it."}}
```

The id of the set is also in the header `X-Danbyte-Proposed`. Use the object's `id` in the next requests, they go to the same set. Reads are live, so send
`X-Danbyte-Change-Set` to read what is new in the set. Such a token can also name, review, submit and close the sets it started. In a
[script](../../features/scripts.md), the record has `proposed` and `change_set`.
