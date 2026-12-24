---
icon: lucide/network
---

# Prefixes and addresses: how it works

How [prefixes](../features/prefix-crud.md), [addresses](../ipam/ip-addresses.md), VLANs and VRFs are built, with the numbers and the reasons. For developers of Danbyte.

## What must be unique

| Object | Unique in |
|---|---|
| Prefix | tenant, VRF and `cidr` (`uniq_prefix_tenant_vrf_cidr`) |
| IP address | tenant, VRF and address (`uniq_ip_tenant_vrf_addr`) |
| VRF | tenant and name |
| VLAN in a group | tenant, group and VLAN ID, across all sites (`uniq_vlan_group_vid`) |
| VLAN without a group | tenant, site and VLAN ID (`uniq_vlan_site_vid`) |

**Global is `vrf = NULL`.** There is no row for it. So nobody can delete it, and no VRF of a user can clash with its name. The constraints use `nulls_distinct=False` (Postgres 15), without which two equal prefixes in Global would both be allowed.

A VLAN is a network of a site or a group, so two sites can both have VLAN 105 (#159). A VLAN doesn't belong to a VRF. Its `vrf` is only information about its interface.

An address and an IP range copy `vrf` from their prefix. Saving them works it out again, and a prefix that moves to another VRF updates everything in it at once. They can't disagree.

`VRF.enforce_unique` changes nothing for prefixes and addresses: the constraints always apply.

## The hierarchy isn't stored

A prefix has no parent field. What is inside what comes from the numbers. Deleting or changing a prefix then never leaves a wrong parent.

An address does have a prefix (`IPAddress.prefix`), always the smallest that holds it:

- A new prefix takes over the addresses it now holds best (`reparent_ips_into` in `api/views.py`). It takes from larger prefixes, never from one of the same size or smaller.
- A deleted one hands its addresses to the next larger prefix (`reparent_ips_out_of_batch`). When several are deleted together, none of them is a target. Before that rule, a parent and child deleted together lost the addresses (#215).
- Changing `cidr` is refused when an address or range would fall outside.

### The index

Containment in SQL casts the text to `inet`: `cidr::inet <<= x`. The GiST index `prefix_cidr_inet_gist` is on exactly this expression. A new query must use the same cast. `network(cidr::inet)` and `cidr::cidr` don't use the index.

The index reads every row, so a `cidr` that isn't a network can't be stored. Old rows from imports are handled by migration `api.0265`, which never deletes a prefix:

- What the API would accept is rewritten, for example `10.0.20.0/255.255.255.0` to `10.0.20.0/24`. It is logged and written to the change log.
- Anything else stops the migration before it changes a row. The check before an upgrade finds them first.

`manage.py prefix_cidrs` lists these rows, and `--set <id> <cidr>` repairs one. Migration `api.0262` builds the index `CONCURRENTLY`, because a plain build would also read the row versions that 0265 just replaced. See [upgrading](../getting-started/upgrading.md#prefixes-the-upgrade-cant-repair).

## Which addresses are hosts {#usable-hosts}

One rule (`api.models.usable_host_count`) is used for utilization, next available, the details card, pools and discovery. It is what `ip_network(...).hosts()` gives in Python.

| Prefix | Not a host | Hosts |
|---|---|---|
| IPv4 `/30` and larger | Network and broadcast | size − 2 |
| IPv4 `/31` (RFC 3021), `/32` | None | size |
| IPv6 `/126` and larger | The first address, for routers (RFC 4291) | size − 1 |
| IPv6 `/127` (RFC 6164), `/128` | None | size |

`utilization_pct` is empty for containers and for IPv6 prefixes that are too large to count. With `allocate_from_ranges`, it counts only inside the ranges, whatever the family.

## How an address is stored {#stored-form}

The column is `inet`, which would keep a mask. Danbyte stores only the host. `HostAddressField` removes a mask at every write, also in `bulk_create()` and scripts that skip the API. `save()` moves a length that differs from the prefix to `mask_length`.

Migration `api 0185` did the same for old rows. It leaves a row alone when the bare address is taken, and logs both. This finds what is left:

```sql
SELECT id, ip_address FROM api_ipaddress
WHERE masklen(ip_address) < CASE family(ip_address) WHEN 4 THEN 32 ELSE 128 END;
```

An address must be in its prefix. This is checked when the address or the prefix changes, so an old row that breaks the rule can still be saved from its form.

The addresses of a device come from `api/ip_usage.py`: assigned to it, to one of its interfaces, or its primary, out-of-band or secondary address. The tab, the count and the list use the same set. A list counts a whole page in one query.

## The gateway {#gateway}

`_autospawn_gateway` in `api/views.py` runs after a prefix is created. The address is looked for in the VRF of the prefix only: the same number in another VRF is another host (#331). If it fails, the prefix is still saved and the error is logged.

An address that exists moves into the new prefix only from a larger one. With `10.0.10.0/30` already there, `10.0.10.1` belongs to it. A new `10.0.10.0/24` then only notes `10.0.10.1` in its **Gateway** field and leaves the address, and its role, as they are.

**Set as gateway** on an address is `api/gateway.py`. It takes the gateway role only from addresses that the user may change, and leaves another role, such as *VIP*, on the new one. Changing `role` alone never touches `prefix.gateway`.

IPv6 is left out, because a `/64` has no obvious first host that is the gateway. A prefix that allocates only from its ranges is left out when the address is outside them, because it is then the provider's gateway.

## Free space {#free-space}

`api/prefix_space.py` does all of it on whole numbers, so IPv4 and IPv6 share the code. The list, *Next available*, the planner and the API use it, and the space map follows the same rule.

- Free space is worked out against every prefix of the tenant and VRF, also the hidden ones. A network that is offered is then really free. A hidden one is only not offered, and never named or counted.
- In an IPv6 prefix of `/64` or larger, used space is rounded up to whole `/64`s. A `/64` with one `/127` in it isn't free. Asking for something longer than `/64` is the exception.
- Free networks are the fewest aligned blocks that fill a gap (`aligned_blocks`).

| Limit | |
|---|---:|
| Free rows for each prefix, without and with a size | 8 and 16 (`LIST_LIMIT`, `SIZE_LIMIT`) |
| Most in one answer | 256 (`MAX_LIMIT`) |
| Networks in one plan | 1,024 (`MAX_PLAN_ITEMS`) |
| Prefixes from one from-to range | 32 (`MAX_RANGE_BLOCKS`) |

The planner places the largest first, each on a boundary of its own size. The preview sends its networks back when you confirm. If the space has changed, it answers 409.

### Two users at the same time

Every write that puts a prefix somewhere new takes a row lock on the prefixes that hold that place, before it checks: a create, an allocation, a plan, an import row, and an edit that changes `cidr` or `vrf`. Two writes then wait for each other and never get the same network. An edit of other fields takes no lock.

## The space map {#space-map}

`space-map/` is worked out in `api/views.py` and drawn by `components/space-map.tsx`. What a box is and does is in `lib/space-map.ts`, without React, so that it can be tested.

- A view shows at most eight bits, 256 boxes in a row. IPv6 goes in steps of four bits.
- Deeper rows (`?deeper=N`) are sent as runs and not as boxes. Thousands of boxes would be megabytes. A row stops at 65,536 networks (`SPACE_MAP_DEEP_CELLS`).
- Small prefixes in a box are drawn where they are and never larger than they are. Two that are at most 1/1,024 of the box apart are joined, and drawn fainter. With more than 16 parts, the box is cut in 16, and each part gets one bar as wide as what it holds.
- At most 256 prefixes are named (`SPACE_MAP_MAX_LABELS`), the largest first. With more than 24 on the map, only the outermost get a name above the rows.
- The zoom is in the address (`?zoom=`, `?out=`), one step in the browser's history each. A step that isn't inside the one before it ends the path.
- The preference for the depth can only make a view shorter. Below that depth it is ignored, because otherwise only one row would be left.
- An IP range doesn't make a network used, because a prefix round a DHCP pool is normal. It is marked, so that nobody cuts through it by accident.

## The address plan {#address-plan}

`api/address_plan.py` answers `site-plan/`, and also the **Address space** column of the Sites overview.

- A block is a prefix at the site that no other prefix of the site holds. Blocks that touch in one VRF are one group.
- Reserved prefixes are listed, but left out of every share and size, and get no child. Reserved and container are found by slug, because the name can be changed.
- At most 100 blocks, 512 prefixes and 128 gaps in a block, and 1,024 rows in all. Gaps have their own limit, so that neither pushes out the other.
- An address count is written as a prefix length, `/19 + /20`, or the nearest one with `≈`.

`site-space/` creates its prefixes through the normal create. Its preview is the same create, rolled back. It then refuses exactly what the create would.

## The tree {#tree}

`api/prefix_tree.py` sends one level at a time, 200 rows, so that a `/16` with 2,000 `/29`s opens at once. It reads the ids and networks that the user can view once, and builds the tree in one pass over the sorted list.

A prefix under a hidden one hangs from the nearest one above it that is visible. The hidden one is never named or counted.

## Renumbering {#renumber}

`api/renumber.py` has two steps: `build_plan` finds what moves, and `apply_plan` writes it in one transaction. Everything moves by the same distance, new network minus old.

- What points to a prefix or address with a foreign key needs no write.
- What carries an address as text is rewritten, if it can be matched to the VRF. Text without a VRF is only matched when the prefix is in Global.
- Everything else that has an address in the old network is listed with a reason. Nothing is left out silently.
- `Viewer` uses the rules of each object's own API. What the user can't view is only counted (#504). If a hidden row would have to change, the whole renumber is refused.

`api/renumber_runs.py` moves more than 500 prefixes and addresses in the background, still in one transaction. A request without a background run is refused above 5,000, because it would be cut off halfway. While it runs, a write in the old or new network gets an answer at once and doesn't wait for the lock. After a stop of the server, it starts again from the beginning.

## Tests

`tests_prefix_free_space`, `tests_space_map`, `tests_prefix_tree`, `tests_prefix_renumber`, `tests_prefix_renumber_visibility`, `tests_renumber_runs`, `tests_prefix_roles` (roles and the address plan), `tests_gateway_vrf`, `tests_prefix_auto_gateway`, `tests_ip_host_address`, `tests_ip_usage` and `tests_vlan_scope`, all in `api/`.
