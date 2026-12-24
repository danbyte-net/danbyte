---
icon: lucide/list-filter
---

# Filter and sort lists

The long lists sort, filter and count on the server: devices, interfaces, cables, virtual machines, prefixes, VLANs, circuits, racks, MAC addresses, port utilization and [lifecycle](lifecycle.md#lifecycle).

```bash
# Planned devices of one site, by name, the second 50
curl -s -H "Authorization: Token $TOKEN" \
  "$DANBYTE/api/devices/?page=2&page_size=50&ordering=name&f_status=$PLANNED&f_site=$SITE"
```

| Parameter | What it does |
|---|---|
| `ordering=name`, `ordering=-name` | Sorts by a column, a field such as `site.region`, or `custom_fields.<key>`. Empty values are last |
| `f_<filter>=a,b` | Rows with any of these. `__none__` is empty. Write a comma in a value as `\,` |
| `f_<filter>=2..10` | From and to, for numbers. Either can be left out |
| `expr=<json>` | The **Advanced** filter, see below |
| `view=table` | Only what the table on the page shows. `include=a,b` adds fields |

Several filters must all be true. A column or filter that the list doesn't have is a 400.

An `expr` looks like this:

```json
{"kind": "group", "op": "and", "terms": [
  {"kind": "cmp", "field": "status.name", "cmp": "=", "value": "active"}]}
```

| Call | Answers |
|---|---|
| `GET /api/<list>/facets/` | The choices of each filter with their `count`, and the columns to sort by. At most 500 for each |
| `GET /api/<list>/table-ids/` | The ids of all that match, at most 50,000 |

## The filters of each list {#filters}

| List | `f_…` |
|---|---|
| Devices | `status`, `role`, `platform`, `type`, `manufacturer`, `site`, `eol`, `coverage`, `cooling`, `software_version`, `software_target`, `ips` (numbers), `tags` |
| Interfaces | `device`, `status`, `tags` |
| Cables | `type`, `status`, `tags` |
| Virtual machines | `cluster`, `group`, `status`, `power`, `synced_from`, `site`, `role`, `platform`, `eol`, `software_version`, `software_target`, `tags` |
| Prefixes | `family`, `status`, `dhcp`, `vlan`, `zone`, `site`, `utilisation` (percent), `vrfName`, `tags`, `cf_<key>` |
| VLANs | `status`, `vlan_id` (numbers), `site`, `vrf`, `zone`, `tags` |
| Circuits | `provider`, `type`, `status`, `tags` |
| Racks | `site`, `role`, `status`, `cooling`, `tags` |
| Port utilization | `site`, `rack`, `role`, `type` |
| MAC addresses | `vendor`, `location`, `interfaces`, `ips`, `description` (`yes`, `no`), `tags` |

- Values are ids, except for manufacturer, cluster, group, vendor, and the role and type in port utilization, which are names.
- `__global__` is the global table, for `vrf` and `vrfName`. An empty status of an interface is `none`.
- For custom fields of prefixes, ask for the counts with `facets/?cf_facets=owner,rack_row`.
- With `view=table` and no `ordering`, prefixes come VRF by VRF, as the page shows them.
- Power, cooling and ports of racks can't be sorted by.

## MAC addresses {#mac-list}

`GET /api/macs/` has one row for each MAC, and its `id` is the MAC in small letters. Sort by `mac` or `location`. `expr` takes `mac`, `vendor.name`, `location.site.name`, `location.location.name`, `location.device.name` and `location.port_name`.

`summary.building` is true while the list is being built after an upgrade. It isn't complete then.

## Other names for a filter {#aliases}

Some lists also take a name with `_id`. Both with different values is a 400.

| List | Also takes |
|---|---|
| Addresses (`/api/ips/`) | `device_id`, `virtual_machine_id`, `assigned_interface_id`, `assigned_vm_id` |
| What is on a device: interfaces, cables, ports, modules, tunnels, reservations, deploy runs, host keys, logins | `device_id` |
| MAC objects, Ethernet segments, PRTG sensors | `device_id`, `interface_id` |
| IS-IS and EIGRP interfaces | `interface_id` |
| Virtual disks, VM interfaces, virtual networks and changes | `vm_id`, `virtual_machine_id` |
| Links to Oxidized and PRTG, application groups | `device_id`, `virtual_machine_id` |
