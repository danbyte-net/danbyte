---
icon: lucide/network
---

# Prefixes and addresses API

The endpoints behind [prefixes](../../features/prefix-crud.md) and [IP addresses](../../ipam/ip-addresses.md). Every field with its type is
in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Prefixes {#prefixes}

| Call | What it does |
|---|---|
| `GET /api/prefixes/` | The list. Filters `search`, `vlan`, `vrf`, `site`, `location`, `role`, `contained_in`, `within`, `tag`, `tag_id` |
| `POST`, `PATCH`, `DELETE /api/prefixes/<id>/` | One prefix |
| `GET /api/prefixes/<id>/delete-impact/` | What deleting does to the addresses: `moved`, `removed`, `parent` |
| `GET /api/prefixes/tree/` | One level of the [tree](#tree) |
| `POST /api/prefixes/<id>/populate/` | Adds addresses from `start` to `end`, at most 1,024 |
| `GET /api/prefixes/<id>/space-map/` | The [space map](#space-map) |
| `GET /api/prefixes/site-plan/?site=<id>` | The [address plan](../../ipam/address-plan.md) of a site |
| `/api/prefix-roles/` | The roles. `?usable_at=<site id>` lists what a prefix at that site can have |

- `vrf=global` is the Global table. On a write, leave out `vrf_id` or send `null`.
- `within` is the id of a prefix: that one and every one in it, in its VRF.
- `role=<id>,<id>` finds several roles, and `role__isnull=true` those without.
- `permissions.add_child` says whether you can add a prefix inside this one.
- `auto_gateway` and `allocate_from_ranges` are the two switches of the form.

## Addresses {#addresses}

`GET /api/ips/` has the filters `search`, `dns_name`, `prefix`, `vrf`, `within`, `site`, `status`, `role`, `assigned_interface`, `assigned_vm`,
`device`, `virtual_machine`, `monitoring_excluded`, `scope`, `tag` and `tag_id`.

- `ip_address` takes `10.0.0.1/31`. A length other than the prefix's is stored in `mask_length`. A `mask_length` you send wins.
- `cidr` is the address with its length in use.
- `vrf` can't be written. It is always the prefix's.
- `device` and `virtual_machine` find every address it uses. `assigned_interface` and `assigned_vm` only look at the address's own assignment.
- The names of objects you can't view are `null`.
- `POST /api/ips/<id>/set-gateway/` makes it the gateway of its prefix, and answers with the address. It needs *change* on both.
- `monitoring_excluded` and `availability_since` are read only. They have [calls of their own](monitoring.md).

## The tree {#tree}

| Parameters | Answer |
|---|---|
| `vrf`, `offset`, `limit` | The top prefixes of a VRF. 200 unless you ask for more, at most 1,000 |
| `parent=<id>` | The prefixes directly in that one |
| `q=<text>` | The matches and what is above them. `truncated` when there are more than 200. With `parent`, only inside that one |
| `reveal=<id>` | The path from the top to that prefix, with its `index` at each level |

Each row has `id`, `cidr`, `parent` and `child_count`, which counts only what you can view.

## Free networks {#free-space}

What is free is worked out against every prefix of the VRF, also those you can't view. They are never named. IPv6 is offered in whole `/64`s
unless you ask for something smaller.

| Call | What it does |
|---|---|
| `GET /api/prefixes/?free=1` | Adds `free` and `free_totals` to the list, for the prefixes on that page |
| `GET /api/prefixes/available/` | Free networks as a list |
| `POST /api/prefixes/<id>/allocate/` | Creates the next free one. `{"length": 29}` and any prefix field |
| `POST /api/prefixes/<id>/plan/` | Places several at once |
| `POST /api/prefixes/site-space/` | Adds address space to a site |

| Parameter | Meaning |
|---|---|
| `length` | The size. Without it, the largest free networks |
| `within` | In `available/`: one parent, as an id or as a network with `vrf` |
| `scope` | Only inside this network |
| `strategy` | `first` (lowest address) or `best` (smallest gap) |
| `limit` | For each parent in the list, in all in `available/`. At most 256 |

```bash
curl -X POST https://danbyte.example/api/prefixes/$PARENT/allocate/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"length": 29, "description": "Printers"}'
```

`allocate/` answers 201 with the prefix. The site is the parent's unless you send one. Two calls at the same time never get the same network.

| Answer | When |
|---|---|
| 400 | `cidr` or `vrf_id` was sent, or the scope or size doesn't fit |
| 403 | The network isn't in the space of your sites |
| 404 | You can't view the parent |
| 409 | There is no room. It names the largest free network |

### Plan several {#plan}

```json
{"requests": [{"count": 2, "length": 24, "description": "servers-{n}"},
              {"count": 5, "length": 29, "keep_together": true}],
 "scope": "10.0.0.0/22", "strategy": "first", "reserve_growth": false,
 "dry_run": true}
```

- A request also takes `status_id`, `vlan_id`, `site_id`, `location_id` and `tag_ids`. At most 1,024 networks.
- The answer has `fits`, and `items` with a `cidr` or a `reason`. `strip` is for drawing, as fractions of the scope.
- `dry_run` is `true` unless you send `false`. It then creates all or none, and answers `created`.
- Send the networks of the preview as `cidrs`. If the space has changed, the answer is 409.

### Address space of a site {#site-space}

```json
{"site_id": "…", "space": "10.20.64.0 - 10.20.111.255", "vrf_id": null,
 "status_id": "…", "role_id": "…", "description": "Hall 5", "dry_run": true}
```

`space` is a prefix or a range, which can become at most 32 prefixes. `dry_run` is `true` unless you send `false`. The answer has `cidrs`,
`first`, `last`, `size` and `created`. No gateway is added. A prefix that exists answers 400, one outside your sites 403.

## Renumber {#renumber}

`POST /api/prefixes/<id>/renumber/` with `{"new_prefix": "2001:db8:1230::/60", "dry_run": true}`. You need *change* on everything it changes.

| Field of the answer | |
|---|---|
| `changes`, `total` | One row for each changed field, with `old` and `new`. At most 2,000 rows |
| `unchanged`, `unchanged_total` | What has an address in the old network and stays, with the `reason`. At most 2,000 rows |
| `linked` | What follows by itself, as counts |
| `hidden_total` | How many you can't view |

- `dry_run` is `true` unless you send `false`.
- `"background": true` answers 202 with a `run` when more than 500 prefixes and addresses move. Without it, more than 5,000 answer 400. 503
  means that there is no job queue.
- Another size or family, or something in the new network, answers 400 under `new_prefix`. What you can't change answers 403.
- While it runs, a write in the old or new network answers 409 with the code `renumbering`.

## Space map {#space-map}

`within` is the block to draw, `deeper=N` adds rows below the last one, and `v4_max` and `v6_max` are the smallest sizes.

- `more` is the row that `deeper` would add next.
- A row has `available_count`, and a deep row `runs` and not `cells`.
- A cell is `closed` when nothing can be added: `used`, `reserved` or `hidden`.
- `roles` and `labels` hold the names by id.
