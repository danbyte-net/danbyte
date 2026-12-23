---
icon: lucide/route
---

# VLAN

L2 namespace, tenant-scoped (intentionally NOT VRF-scoped - VLANs and VRFs are
different layers).

## Fields

| Field | Type | Default | Notes |
|---|---|---|---|
| `id` | UUID | `uuid4()` | |
| `tenant` | FK → `Tenant` | required | |
| `vlan_id` | int | required | 1–4094 |
| `name` | char(255) | required | Free-form label |
| `site` | FK → `Site` | NULL | Optional |
| `status` | FK → `Status` | NULL | Active, Reserved, Deprecated or the tenant's own; new VLANs get the default |
| `group` | FK → `VLANGroup` | NULL | |
| `vrf` | FK → `VRF` | NULL | The VRF its interface is in, for information |
| `description` | text | `""` | |

## Constraints

A VLAN ID is unique in its group, or at its site when it has no group. Two sites can both have VLAN 105, because they are different networks that share a number (#159).

- `uniq_vlan_group_vid`: tenant, group and ID, across all sites of the group.
- `uniq_vlan_site_vid`: tenant, site and ID, without a group. VLANs with neither are unique in the tenant (`nulls_distinct=False`).

## Notes

- VLAN IDs are L2-scope; they don't belong to a VRF. A single VRF can carry traffic from many VLANs and vice versa.
- The display string is `"VLAN {vlan_id}: {name}"`.
