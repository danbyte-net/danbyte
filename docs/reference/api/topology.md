---
icon: lucide/share-2
---

# Topology API

The endpoints behind the [topology map](../../features/topology.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has what that one can't say: the modes, the limits and the refusals.

**Permissions.** All of them need *view* on devices, and show only the devices you may view. A layer such as circuits or OSPF
also needs *view* on its own objects. What you may not view is left out without an error.

## The map {#graph}

| Call | What it does |
|---|---|
| `GET /api/topology/` | Devices as `nodes` and cables as `edges` |
| `POST /api/topology/` | The same, with the query as JSON. For long device lists. A read-only token can't use `POST` |
| `GET /api/topology/logical/` | The Logical tab: VLANs as `rails`, and the devices and VMs in them. `site`, `role`, `vlan_group`, `include_vms=0` |
| `GET`, `POST /api/topology/routing/` | The Routing tab, see [below](#routing-topology-api) |
| `GET /api/topology/summary/` | Plain facts for a script or an AI assistant: counts, links between sites, and the neighbours of each device |
| `GET /api/topology/chassis/` | Virtual chassis with the members you may view. `q`. Needs *view* on virtual chassis |
| `GET /api/devices/<id>/map/`, `/api/cables/<id>/trace/`, `/api/interfaces/<id>/trace/` | The small maps. They take `include=card,link_ips` |
| `GET /api/devices/?picker=palette` | A light list of devices with role, type, place and status |

| Parameter | |
|---|---|
| `site`, `location`, `role`, `status`, `tag` | Filters |
| `device`, `depth` | One device and what is within 1 to 6 hops |
| `devices` | Exactly these devices, at most 10,000. An empty value is an empty map |
| `chassis` | With `devices`: also the members of these virtual chassis, at most 1,000 |
| `collapse_panels` | `0` keeps patch panels as nodes |
| `group_by` | `site` or `location`: one node for each, with counts |
| `group_clusters` | `1` adds `clusters`, and `cluster` on each host |
| `collapse_stations` | `0` keeps the modules of a PLC station as nodes |
| `include` | `card`, `link_ips`, `photo`. Ignored with `group_by` |
| `card_fields` | With `include=card`: the card lines of a saved view. Empty means name only |

An id that isn't valid answers 400 with the parameter's name.

### Nodes and edges

- Node ids start with `dev:`, `vm:`, `grp:` (a group), `pn:` (a provider network) or `cl:` (a cluster).
- Each edge has `pairs`, one for each pair of ports. `a_kind` and `b_kind` are the type of port. `a_end` and `b_end` are the end of
  the cable, `A` or `B`, that each port is on.
- With panels collapsed, an edge has `via` with the panels, and its pairs have the two real ends.
- `vc`, `cluster` and `station` are on a device that is in one. A device with `vc` never has `cluster`.
- Edges with type `circuit` start with `ce:` to a provider network and `cc:` between two devices. `color` is that of the
  circuit type, else of the status.

### Extra data

- **`card`**: `fields` in use, where they come from (`source`: `device`, `view`, `role`, `tenant`, `deployment` or `default`), and
  their `values`. A name that is shown elsewhere on the node has no value.
- **`link_ips`**: `a_ips`, `b_ips` and `subnets` on each pair, at most 8 each. Host routes and virtual addresses are left out. An
  address on the LAG or on a subinterface counts, and `a_via` or `b_via` names it. VRFs aren't compared.
- **`photo`**: the front photo with a marker for each cabled port. `x` and `y` are the middle of the marker, as a part of the
  picture. `aspect` is height divided by width.

## Routing {#routing-topology-api}

It takes the filters above. `depth` counts hops over the lines that are drawn.

| Parameter | |
|---|---|
| `layers` | `ebgp`, `ibgp`, `ospf`, `isis`, `static`, `circuits`, `cables`. All but `cables` by default |
| `vrf` | `all`, `global` or the id of a VRF |

- A line stands for everything between two routers in one table, and in one OSPF area or IS-IS level. `sessions`, `links` or
  `routes` lists what is in it. Static routes list the first 25, and `count` has them all.
- The values of a BGP session are those in use: the session's own, else the peer group's, else the instance's.
- `checks` lists the problems: `bgp_one_sided`, `bgp_as_mismatch`, `ospf_area`, `ospf_timers`, `ospf_mtu`, `isis_level`.
- `meta.layers` says which layers you may see. `meta.vrfs` lists the VRFs in use on the map.
- A keychain has a name and an id, never its key. Without *view* on it, it is `null`.
- A VM has no location, so `location` and `devices` leave VMs out.

## Saved views {#saved-views-api}

| Call | What it does |
|---|---|
| `GET /api/topology-views/` | `?picker=1` and `?summary=1` leave out `state`, which can be large |
| `POST`, `PATCH`, `DELETE /api/topology-views/<id>/` | Needs *add*, *change* or *delete* on topology views |
| `POST /api/topology-views/bulk-delete/` | `{"ids": []}` |
| `GET`, `PUT /api/topology-views/default/` | `{"id": null}` for none. `PUT` needs *set default* on topology views or a tenant administrator |

- Send `base_updated_at`, the `updated_at` you read, with a change. When someone else saved since then, it answers 409. Without
  it, the last one to save wins.
- A default view you may not see reads as `null`.

### What is in `state`

At most 8 MB. A key the server doesn't know is kept as sent. A wrong value in one of these answers 400 with the key's name.

| Key | Holds |
|---|---|
| `filters` | The filters and the display settings |
| `filters.diagram` | `mode`, `face`, `photo_anchor`, `line`, `labels`, `fields`, `chassis` |
| `filters.portName` | `name`, `label` or `description` |
| `filters.clusters`, `filters.modules` | `on` or `off` |
| `filters.chassis` | The virtual chassis placed on the map, at most 1,000 |
| `filters.routing` | `mode`, `layers`, `fields`, `vrf`, `checks` |
| `positions_by_style` | Positions for each tab. On `diagram` and `routing` they are the middle of the card |
| `zones_by_style` | Zones, bands and AS boxes for each tab |
| `chassis` | For a virtual chassis or cluster: `orient`, `off`, `side`, `open`. At most 10,000 |
| `links` | For two devices, `"<id>\|<id>"` sorted: `line`, `flip`. At most 20,000 |
| `nodes` | For a device: `face`, `anchor`, `line`. At most 10,000 |
| `notes` | At most 500, with `text` of at most 200 characters |
| `hidden` | `sites`, `locations`, `roles`, `kinds`, `devices`, `edges` |

- A list of positions or hidden cards can have 50,000 entries.
- A band has `kind: "band"` and `orient`, `h` for a row and `v` for a side band. A row also takes `rule` (what it is made from, at most
  100 ids), `layout` (`stack` or `row`), `exits` (`v` or `h`), `per_row` (1–200, where 200 is all on one line), `align` and `line`.
- `chassis` in `filters.diagram` and `orient` in `chassis` are `v` for top-down and `h` for left-right.
- A view can name devices that a reader may not see. The map leaves them out.

## Card lines {#card-lines-api}

| Call | What it does |
|---|---|
| `GET /api/topology-card/` | The lines in use in this tenant |
| `GET`, `PUT /api/deployment/topology-card/` | For all tenants. Administrators only |
| `GET`, `PUT /api/tenant-settings/topology-card/` | For this tenant, with `override`. Tenant administrators only |
| `PATCH /api/devices/<id>/` with `topology_card` | For one device. `[]` is name only, `null` uses the settings above it |

The keys are `status`, `monitor`, `primary_ip`, `secondary_ip`, `oob_ip`, `loopback`, `serial`, `asset_tag`, `device_type`,
`manufacturer`, `platform`, `software_version`, `warranty_end`, `role`, `description`, `cluster`, `virtual_chassis`, `region`,
`site`, `location`, `room`, `rack`, `cabinet`, `tags` and `cf_<key>`. At most 8 in a list. `status` and `monitor` are the badge, not a
line.

## PDF {#pdf-export-api}

`POST /api/topology/export/pdf/` puts an SVG on one sheet. `POST /api/diagram/export/pdf/` is the same for other drawings, with
`kind`: `topology` or `application-flows`, which needs *view* on application flows instead.

| Field | |
|---|---|
| `svg` | Needed |
| `title`, `meta.view`, `meta.filters` | For the title block. The tenant and the date come from the server |
| `paper` | `size`: `a4`, `a3`, `letter`, `tabloid`. `orientation`: `landscape`, `portrait` |
| `title_block` | `false` leaves it out |

| Limit | | Answer |
|---|---|---|
| Request | 10 MB | 413 |
| SVG | 8 MB, 60,000 elements, 80,000 characters of text | 413 |
| A picture in it | PNG, JPEG or WebP as `data:`, 3 MB, 36 million pixels | 413 |
| Time to make it | 30 seconds | 413 |
| At once | 1 for each user, 2 on the server | 429 |

- A symbol counts each time it is used.
- Scripts, styles, event handlers and links to other files are removed. A file that isn't an SVG answers 400.
- `?print=1` answers `{"url"}`, a link that works for five minutes, for the same user and tenant. Add `?download=1` to it to save the
  file. A new one replaces the old one. It answers 503 when the server can't keep the PDF.

## Address of the map {#map-address}

The parameters of `/topology/map`, for links that you build yourself. A setting with its default value can be left out, and an unknown value
counts as the default. `/topology` with any of them goes on to the map.

| Parameter | Values, default first |
|---|---|
| `tab` | `diagram`, `hierarchy`, `logical`, `routing` |
| `view` | The id of a saved view, or `none` |
| `site`, `location`, `role`, `status`, `tag` | An id, for `tag` its slug, or `all` |
| `device`, `depth` | One device and 1 to 6 hops |
| `devices`, `chassis` | Ids with commas between, at most 200 each |
| `group` | `none`, `site`, `location` |
| `mode` | `detailed`, `simple` |
| `face`, `anchor` | `card`, `photo`; `ports`, `edge` |
| `line` | `straight`, `elbow`, `bendy`, `cyclical` |
| `labels` | `subnet,ip,port`. Empty is none |
| `portname` | `name`, `label`, `description` |
| `color` | `cable`, `type`, `status`, `speed`, `none` |
| `dir` | `lr`, `tb`. A map with photos starts with `tb` |
| `stack` | `off`, `v`, `h` |
| `lag` | `on`, `off` |
| `panels` | `1` shows patch panels |
| `clusters`, `modules`, `deps`, `unknown` | `off`, `on` |
| `levels` | Roles in order with a vertical bar between. `+` puts a role on the level above it, `:2` adds room. `none` turns them off |
| `vlangroup`, `vms` | Logical tab. `vms=0` hides VMs |
| `vrf` | Routing tab: `all`, `global` or an id |
| `q` | The text in **Find on map…** |

`tab=wiring`, `tab=stencil` and `tab=flat` from older links open the Diagram.
