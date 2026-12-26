---
icon: lucide/database
---

# Data model

The whole shape on one page. Boxes are models, arrows are FKs.

```
Organization                                 [Tag] (global today; per-tenant Phase 5)
  │
  ▼
Tenant ──── hard isolation boundary ──────┐
  ├─ sites    : Site[]                    │
  ├─ vrfs     : VRF[]                     │
  ├─ vlans    : VLAN[]                    │
  ├─ device_types : DeviceType[]          │  every domain model
  ├─ devices  : Device[]                  │  carries  tenant FK
  ├─ prefixes : Prefix[]                  │
  ├─ ip_addresses : IPAddress[]           │
  └─ cables   : Cable[]                   │
                                           │
VRF (tenant-scoped)                        │
  └─ prefixes : Prefix[]                   │
  └─ ip_addresses : IPAddress[]            │
  └─ sites    : Site[]   (M2M, docs only)  │
                                           │
Site (tenant-scoped, location)             │
  ├─ name                                  │
  ├─ gateway_policy : first | last | none  │
  └─ vrfs   : VRF[]   (M2M, docs only)     │
                                           │
Prefix (tenant + vrf scoped)               │
  ├─ cidr                                  │
  ├─ status : container | active | reserved | deprecated
  ├─ site → Site                           │
  ├─ vlan → VLAN                           │
  ├─ vrf  → VRF | NULL (Global)            │
  ├─ gateway : IP string                   │
  ├─ custom_fields : JSONB                 │
  ├─ tags : Tag[]   (via TaggedItem)       │
  └─ ip_addresses : IPAddress[]            │
                                           │
IPAddress (tenant + vrf scoped)            │
  ├─ ip_address                            │
  ├─ status : available | assigned | reserved | dhcp_pool | floating
  ├─ role   : '' | gateway | loopback | vip | hsrp | vrrp | anycast | secondary
  ├─ scope  : public | private | cgnat | special   (read-only, derived from the address)
  ├─ prefix → Prefix                       │
  └─ vrf    → VRF | NULL                   ┘
```

!!! note "Read-only derived API fields"
    The serialized `IPAddress.scope` (above) and `DeviceType.manufacturer` (the
    manufacturer's name, echoed on the nested device-type) are **read-only**
    convenience fields - they back list filters (the IP *scope* facet, the
    device *manufacturer* facet) and carry no schema/migration of their own.

## Mixins, by which every domain model gets ...

```python
class TimestampedModel(Model):
    created_at = DateTimeField(auto_now_add=True)
    updated_at = DateTimeField(auto_now=True)
    class Meta: abstract = True

class CustomFieldsMixin(Model):
    custom_fields = JSONField(default=dict, blank=True)
    class Meta: abstract = True

class TaggableMixin(Model):
    tags = TaggableManager(blank=True, through=TaggedItem)
    class Meta: abstract = True
```

`Prefix`, `IPAddress`, `Site`, `DeviceType`, `Device`, `VLAN`, `Cable` all
multi-inherit these three.

## Custom Tag with color

`core.Tag` subclasses taggit's `TagBase` to add `color` (hex string). The
`TaggedItem` through-model uses `GenericUUIDTaggedItemBase` because all our
content models have UUID PKs (the default `IntegerField` `object_id` overflows
on UUID values).

## Uniqueness constraints

| Model | Unique on |
|---|---|
| `Tenant` | `(org, slug)` and `(org, name)` |
| `Site` | `(tenant, name)` |
| `VRF` | `(tenant, name)` |
| `VLAN` | `(tenant, vlan_id)` |
| **`Prefix`** | **`(tenant, vrf, cidr)` with `nulls_distinct=False`** ← critical |
| **`IPAddress`** | **`(tenant, vrf, ip_address)` with `nulls_distinct=False`** |
| `DeviceType` | `(tenant, name)` |
| `Device` | `(tenant, name)` |

## Natural name order

Names that carry numbers sort the way people read them - `DIMM 2` before
`DIMM 10`, `Ethernet1/2` before `Ethernet1/10`, `R2` before `R10` - never
the plain `1, 10, 11, 2` of a byte compare. In PostgreSQL that is the
`natural_sort` ICU collation (`und-u-kn-true`, migration `api/0099`);
`api.natural` wraps it:

| Helper | Use |
|---|---|
| `natural("name")` | `Collate(field, "natural_sort")` for `order_by` and `Meta.ordering`; works across relations (`natural("device__name")`) and reverses with `.desc()`. `NATURAL_NAME` in `api/viewsets.py` is `natural("name")`. |
| `natural_key(value)` | A Python sort key for a list already in memory (`sorted(rows, key=lambda r: natural_key(r["name"]))`). |

Every device and VM component (interfaces, front/rear/console/power ports,
outlets, bays, modules, inventory items, antennas, VM interfaces, virtual
disks), every component template, and racks and locations (site, then name)
carry a natural `Meta.ordering`, so a related list such as
`device.interfaces.all()` - serializer nesting, spec sheets, config
rendering - is in that order without an explicit `order_by`. List endpoints
order the same way, including the device name that leads a cross-device
component list. In the UI, `naturalCompare` (`frontend/src/lib/natural-sort.ts`)
is the same order for client-side sorts, and every `DataTable` column that sets
no `sortingFn` of its own sorts its text with it. Its collator is pinned to
`en` (root order, as `und` is on the server): the browser's own locale would
reorder names per language - Danish sorts `Aalborg` after `Z`.

The device and VM lists read their pages off `(tenant_id, name COLLATE
natural_sort)` indexes (`device_tenant_natname_idx`, `vm_tenant_natname_idx`),
so a page does not sort the whole tenant; the interface list, ordered by
device name first, uses the device index too. An index only serves an
`ORDER BY` with the same collation, so a large list ordered by `natural(...)`
needs its own such index.

!!! note "After upgrading"
    Rendered configs and the routing config context list interfaces in
    natural order, including those under FHRP, BGP, OSPF, IS-IS, EIGRP and
    LDP. The first render after upgrading from an earlier version can differ
    from a stored bundle or a device's running config by line order alone.

## Stored list summaries

Some lists filter, count and sort on values that are worked out from other
rows - a MAC's vendor from the OUI table, where the network learned it, how
many interfaces carry it. Worked out per row in Python, such a list had to
load the whole tenant on every visit. These values are stored instead, in
summary tables the lists read with ordinary SQL (`api/list_summaries.py`):

| Table | One row per | Holds | Read by |
|---|---|---|---|
| `MacSummary` | MAC value a tenant records (key: the MAC trimmed and lower case) | `interfaces`, `vm_interfaces`, `ips`, `mac_objects` (how many rows of each source carry it), `vendor_override` (the first MAC object's), `oui_vendor` / `oui_source`, `learned_device` / `learned_interface` / `learned_port` (where the network learned it), `hex` | the MAC list (`/api/macs/`) |
| `DevicePortStat` | device with a counted port | the ports by kind (physical and virtual interfaces, front ports) and state (`*_total`, `*_connected`, `*_reserved`, `*_marked`) - the headline and the percentage are summed at read, by the *Count virtual interfaces as ports* setting | the Port utilization list (`/api/port-utilization/`) |
| `ListSummaryDirty` | summary row to rebuild | `tenant`, `kind`, `key` | the background job, the lists |
| `ListSummaryState` | tenant and kind | `built_at`, `cursor` (an unfinished build's place) | the lists, `list_summaries` |

The rules every summary keeps:

- **Rebuilt, never adjusted.** A row is recomputed from its sources; there
  are no running deltas to drift. A write that may change one *marks* it
  (`ListSummaryDirty`, in the writer's transaction - the model signals in
  `api/summary_hooks.py`, the audited bulk updates through
  `audit.bulk.bulk_updated`, a poll's learned MACs, an OUI change, the cable
  ends the cable API writes with `bulk_create`), and the
  marked rows are rebuilt by a job after the commit and by the list before it
  reads. The nightly `list_summaries` reconcile puts right anything a writer
  missed.
- **Per tenant, scoped like the rows.** A summary row belongs to one tenant
  and a list reads only the active tenant's, through the caller's permissions:
  the stored counts are used as they are only for a caller who may view every
  row they count; anyone else's filters and counts read the rows they may view.
- **Derived, so not audited.** Summaries are never edited and never
  change-logged; the writes behind them are.

The Lifecycle page needs no stored table: `LifecycleEntry` is a database
view (`api_lifecycle_entry`, `api/lifecycle_view.py`) with one row per
device hardware, device OS, device coverage, VM OS and installed application,
each value picked in its source's own branch. PostgreSQL refuses to alter a
column a view reads, so a migration that changes one drops the view first and
creates it after; `core.tests_migration_safety` fails a migration that does
not.

## Conventional VRF = NULL

We don't seed a "Global" VRF row. `vrf=NULL` *is* the Global VRF - that's why
`nulls_distinct=False` is load-bearing. See [Tenant + VRF](tenant-vrf.md) for
the full reasoning.
