---
icon: lucide/route
---

# Routing API

The endpoints behind [routing](../../features/routing.md), all under `/api/routing/`. Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Lists and profiles

| Endpoint | |
|---|---|
| `prefix-lists/`, `community-lists/`, `as-path-lists/`, `policies/` | With their rules. Writing `rules: […]` replaces all rules |
| `prefix-list-rules/`, `community-list-rules/`, `as-path-list-rules/`, `policy-rules/` | One rule at a time. Filters `prefix_list`, `policy` and so on |
| `communities/`, `bfd-profiles/` | |
| `keychains/` | `psk` can only be written. `<id>/reveal-psk/` reads it |
| `rpki-caches/` | `ssh_private_key` can only be written. `<id>/reveal-psk/` reads it |
| `roas/` | Filters `aggregate`, `origin_asn`, `family` (4 or 6), `tag`. `roas/slurm/` takes the same and answers a SLURM file |

## On a device or VM

| Endpoint | Filters, besides `device`, `virtual_machine`, `site` and `status` |
|---|---|
| `static-routes/` | `vrf` (`global` for Global), `table`, `kind`, `prefix_obj` |
| `ip-rules/` | `family`, `action`, `table`, `vrf`. These are the policy rules, and `policy-rules/` are the rules of routing policies |
| `bgp-instances/` | `vrf`, `asn` |
| `bgp-address-families/`, `redistributions/` | `instance`, `bgp_af`, `ospf_instance`, `isis_instance`, `eigrp_instance` |
| `bgp-peer-groups/` | |
| `bgp-neighbor-afs/` | `session`, `peer_group`, `afi_safi` |
| `bgp-sessions/` | `instance`, `vrf`, `asn`, `remote_asn`, `peer_group`, `peer_device`, `af` |
| `ospf-areas/`, `ospf-instances/`, `isis-instances/`, `eigrp-instances/` | `vrf` |
| `ospf-interfaces/`, `isis-interfaces/`, `eigrp-interfaces/` | `instance`, `interface`, `area` |
| `vteps/`, `vtep-memberships/` | `l2vpn`, `vtep` |
| `ethernet-segments/`, `ethernet-segment-members/` | `segment`, `device`, `interface` |

- Write `virtual_machine_id` and not `device_id` for a VM. Its ports are `vm_interface_id`, `next_hop_vm_interface_id`, `vm_iif_id` and `vm_oif_id`.
- An address family and an instance take `redistributions: […]`.
- A session has `effective`, `afs`, and `effective_afs` when read alone. `address_families` is the list of families that are on.
- `POST bgp-sessions/<id>/create-peer/` makes the session at the far end.
- `ethernet-segments/` takes `interface_ids`, and `member_df_preferences: {interface_id: n or null}` in the same call.
- `/api/l2vpns/` has the filters `vxlan=1`, `vrf` and `vlan`.
- `?picker=1` gives a short row.

## Many at once {#bulk}

| Call | |
|---|---|
| `POST <list>/bulk-delete/` | `{"ids": […], "dry_run": true}`. Answers `deleted`, `skipped` with the reason, `impact` and `released`. Needs *delete* |
| `POST <list>/bulk-update/` | `{"ids": […], "fields": {…}}`. Needs *change*. An empty id clears the field |
| `GET <list>/bulk-edit-fields/` | Which fields `bulk-update/` takes |

`bulk-update/` takes `status_id`, `description`, `peer_group_id`, `bfd_profile_id`, `keychain_id`, `import_policy_id`, `export_policy_id`, `vrf_id`,
`next_hop`, `distance`, `add_tag_ids` and `remove_tag_ids`, depending on the list. Another key answers 400.

| Answer | When |
|---|---|
| 409, *In use: …* | Deleting something that is in use |
| 409 | Two static routes would get the same path |

## Import

A row with an `id` changes that object. Without one, Danbyte looks for the same:

| Object | Found by |
|---|---|
| Static route | Device, prefix and next hop |
| BGP instance | Device and VRF |
| BGP session | Instance and remote address |
| OSPF or IS-IS instance | Device and process |
| VTEP | Device |
| Lists and profiles | Name |

Rows of a VM need their `id`. An ASN is written as its number.
