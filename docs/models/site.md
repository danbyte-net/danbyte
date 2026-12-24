---
icon: lucide/map-pin
---

# Site

A physical location - DC, office, POP, edge.

## Fields

| Field | Type | Default | Notes |
|---|---|---|---|
| `id` | UUID | `uuid4()` | |
| `tenant` | FK → `Tenant` | required | |
| `name` | char(255) | required | |
| `code` | char(32) | `""` | **Short name** in the UI, e.g. `KBH`. Generated names use it in place of the name: [blueprints](../features/blueprints.md#placeholders) (`{{ site.short_name }}`) and [labels](../features/label-templates.md). Unique per tenant when set (case-insensitive on save); blank on any number of sites. The Sites list filters by it and global search finds it. |
| `location` | char(255) | `""` | Free-form postal address (city, street, …). Labelled **Address** in the UI (to avoid clashing with the `Location` object), where the site page's Overview has a copy button for it. The API also exposes it read+write as `address`, an alias of this field - either name works; `location` is kept for backward compatibility. |
| `time_zone` | char(63) | `""` | IANA name (e.g. `Europe/Copenhagen`); validated against the zoneinfo set. The detail page shows the current local time so you can read the offset between sites. |
| `description` | text | `""` | |
| `gateway_policy` | choice | `first` | `first` · `last` · `none`. Skips container prefixes and prefixes with `auto_gateway` off |
| `vrfs` | M2M → `VRF` | empty | Documentation only - "VRFs operating at this site" |
| `tags` | M2M Tag | empty | |
| `custom_fields` | JSONB | `{}` | |

## Constraints

`unique_together = ("tenant", "name")`; `code` is unique per tenant when not
blank (`uniq_site_tenant_code`).

## Gateway policy

When a new `Prefix` is created at a site and the prefix's `gateway` field is
empty:

- `first` → the first usable host (network + 1) becomes an `IPAddress(role=gateway)`
- `last` → the last usable host (broadcast − 1) becomes the gateway
- `none` → no autospawn

See [Gateway autospawn](../features/prefix-crud.md#gateway) for the full flow.

## Detail page

The site page shows **Overview**, **Devices**, **Prefixes** and **Access** on
its bar and the rest in [groups](../features/detail-tabs.md):

| Group | Tabs |
| --- | --- |
| **Space** | Locations, Racks, Cabinets, Floor plans, Capacity |
| **Equipment** | Equipment, Virtual machines |
| **Network** | VLANs, Circuits |
| **Records** | Contacts, Documents, Planning, Journal, Change log |

The tabs carry live counts (devices, prefixes, VLANs, circuits,
contacts). A **Circuits** tab lists the circuits terminating at the site - a
circuit's termination links to a site, so each site shows the WAN links landing
there, with the far end (another site or a provider network). `GET
/api/circuits/?site=<id>` powers that list.

The Sites list has **SLA** and **Availability** columns. A site's SLA is the
agreements [provided for it](../features/sla.md#the-parts-of-an-agreement),
with each agreement's whole figure; its availability is over the site's
devices. The Circuits tab shows each circuit's SLA and availability too.

**Overview**, beside **List** on the Sites page, shows every site's risk,
CVEs, equipment, capacity and alerts in one table: see
[Sites overview](../features/site-overview.md).

## The Equipment tab

What is on its way to the site, what is there but not installed, and how much
is installed.
The tab shows to anyone who may view devices or inventory items.

| Group | What is in it |
|---|---|
| **Arriving** | Devices and parts whose status is marked [Planned](../features/catalogs-and-settings.md#statuses), soonest expected first. Those past their **Expected on** day carry the **Late** badge. A row on its way in a [delivery](../features/deliveries.md) shows where from and links to it. |
| **Not installed** | Devices in one of the **Not installed** statuses, and every part in the stock pool at the site, returned and scrapped ones too. |
| **Installed** | Every other device, as a number: **Open in Devices** opens the Devices list filtered to them, which pages and filters however many there are. |

**Not installed** above the table picks which device statuses belong there. It starts as
the built-in *Staged* and *Inventory*, where the tenant has them, and the
choice stays in the URL (`?ready=`). The table holds the first 500 of each
group; the group's number counts all of them.

### Add planned equipment

**Add planned** makes the devices of an order at once: device type, **Name**
and **How many**, role, a planned status, **Expected on**, **Order reference**,
rack and first position. Name and number follow each other: `sw-[01-10]` is ten
devices, as in
[the device form](../dcim/devices.md#adding-many-devices-at-once), at most 128.
With a position, the first device goes there and the others above it;
half-width devices go two to a unit.

**Preview** lists every name with what stands in its way: a name in use, or a
unit that is taken or outside the rack. Nothing is written until all are free,
and then all are added or none.

### Received

Tick the arriving rows and choose **Received**. One grid takes each row's
serial number and asset tag - Enter goes to the next box, so a barcode scanner
can fill it - and then the status:

- **Devices** take any status that is not planned. It is filled in when there
  is one such status, and yours to pick when there are several.
- **Parts** take a status for inventory items; a part in stock is suggested
  *In stock*.

A device does not become a [stock item](../dcim/stock.md): a stock item has no
interfaces, cabling or addresses, so those would be lost. A spare device stays
a device, in a status such as *Staged*.

A serial number or asset tag entered twice, or already on something else, is
named on its row and nothing is saved until it is changed. Serial numbers are
compared among devices and among parts, asset tags across both and installed
modules; capitals make no difference.

Receiving a row that is on its way in a [delivery](../features/deliveries.md)
counts as delivered there, so the delivery closes when nothing is left on its
way.

### Send to site

Tick devices or parts in stock and choose **Send to site** to send them to
another site of the tenant in a [delivery](../features/deliveries.md#sending).
Rows already on their way are left out.

### Installed

Tick devices and choose **Installed**. The status is filled in with the
default status for devices and can be changed. A device without a rack position
gets a rack and a position to pick; leave them empty to install it without.
Parts are installed from [the Inventory page](../dcim/stock.md#installing-from-stock)
or on their device.

### Permissions and API

Adding needs **add** on devices, at this site. Receiving and installing need
**change** on every ticked row's type, at this site. Each is checked when it is
saved, and all rows are saved or none. Every device and part gets its own entry
in the [change log](../features/change-log.md).

| Endpoint | What it does |
|---|---|
| `GET /api/sites/{id}/equipment/` | `arriving` and `ready` (`count`, `late`, `rows`), `installed` (`count`, `statuses`; null without view on devices), `ready_statuses`, `planned_devices_marked`, `can_add`, `add_max`. `?ready=<status ids>` names the *Not installed* statuses. |
| `POST /api/sites/{id}/equipment/add/` | `name`, `device_type_id`, `status_id`, and optionally `role_id`, `expected_on`, `order_ref`, `rack_id`, `position`, `rack_side`, `face`. `dry_run: true` answers the preview only. |
| `POST /api/sites/{id}/equipment/receive/` | `rows` (`id`, `kind`: `device` or `part`, `serial_number`, `asset_tag`), `status_id` for devices, `part_status_id` for parts. |
| `POST /api/sites/{id}/equipment/install/` | `status_id` and `rows` (`id`, and optionally `rack_id`, `position`, `face`, `rack_side`). |

Receiving and installing take up to 500 rows. A refused save answers 400 with
`rows`: the errors by row id.

## Racks and cabinets

A site's **Racks** tab lists its racks - name, role, status, width and units
used - and **Cabinets** its DIN-rail cabinets, wherever in the site they
stand; a location's tabs list only its own.

## The Floor plans tab

The site's [floor plans](../features/floor-plans.md): its
[site-wide](../features/floor-plans.md#site-wide-floor-plans) ones, whose
Location reads **Whole site**, and those of its locations, each opening its
last-viewed or first floor. **Add floor plan** opens the new-plan form with
the site picked. The tab shows to anyone who may view floor plans;
`GET /api/floor-plan-stacks/?site=<id>` powers it.

## The Capacity tab

How full the site's racks are, floor plan by floor plan. The tab shows when
the site has racks and you may view racks; it sits after **Cabinets**.

- **One card per floor plan** of the site: its name - which opens the
  [floor plan](../features/floor-plans.md) - and location (**Whole site** for a
  site-wide plan), a thumbnail of its
  rack tiles (only those, each marked on its front edge), and its racks added
  up: **Racks**, **Devices**, **Space** (units used, with the share),
  **Power** (demand over supply, as the rack page reads it), **Cooling**
  (heat over cooling capacity - see [Cooling](../features/cooling.md)) and
  **Ports** / **Panel ports** (in use over counted). A plan with no racks
  says so.
- **Space · Power · Cooling · Ports · Panel ports** above the cards picks
  what the thumbnails are coloured by, on the racks' one scale: green up to
  the tenant's warning level, amber above it, red above its critical level
  (80 % and 95 % unless changed, see [Racks](../dcim/racks.md)), grey where
  there is nothing to measure (no supply, no cooling capacity, no ports). The
  choice stays in the URL (`?measure=power`).
- **Not on a floor plan**: the site's racks that no floor plan places, by
  name, with the same figures.
- The ports open **DCIM → Connections → Port utilization** filtered to the
  site (`/port-utilization?site=<id>`), for the per-device breakdown.
- Under **Power**, *PDU rating* and *No supply* count the racks whose supply
  is only their PDUs' inlet rating, or that have no supply figure at all -
  their demand still adds to the total. Under **Cooling**, *No capacity*
  counts the racks without a cooling capacity - their heat still adds up -
  and *Mismatched* the devices their racks' cooling does not take.

A rack on a floor plan you cannot view is on no card - not on *Not on a
floor plan* either, as it does stand on one.

## Capacity

`GET /api/sites/{id}/capacity/` adds up the site's racks floor plan by floor
plan, for the site page's Capacity tab. The site's `rack_count` (on its own
`GET /api/sites/{id}/`) says whether it has any racks at all.

| Field | What it holds |
|---|---|
| `floor_plans` | One entry per [floor plan](../features/floor-plans.md) of the site: its `name`, `location`, `grid_width` / `grid_height`, the `racks` of the site that stand on it with their `totals`, and `tiles` - its rack tiles only (`rack_id`, `x`, `y`, `w`, `h`, `orientation`), enough to draw a thumbnail. |
| `unplaced` | The site's racks that stand on no floor plan, with their `totals`. |
| `totals` | Every rack of the site you can view. |
| `count_virtual` | Whether virtual interfaces were counted as ports. |

A rack carries its `role`, `status`, `u_height`, `u_used` and `u_pct` (units
in use, as a percentage), `power` (with `supply`: `feed`, `pdu_rating` or
null), `cooling` (its heat against its cooling capacity), `ports`,
`panel_ports` and `device_count` - the figures its own
[rack page](../dcim/racks.md#api-a-floor-plans-racks-and-their-ports) gives
it. `totals` add these up, with the number of `racks` and `devices`; under
`power`, `pdu_rating` and `no_supply` count the racks whose supply is only
their PDUs' rating, or that have no supply figure at all; under `cooling`,
`budget` and `no_supply` count the racks with a cooling capacity and without
one, and `mismatched` the devices their racks' cooling does not take (see
[Cooling](../features/cooling.md)).

It needs **view** on sites (another tenant's site, or one outside the sites
you are limited to, is a 404), and lists only the floor plans and racks you
can view. A rack on a floor plan you cannot see is in the site's `totals` but
on no card - it is not "on no floor plan". A rack's figures count every
device in it, as its units and power do. The answer costs about twenty
queries, whatever the site holds.

## Coming in Phase 4

`SiteMasterSubnet` - explicit CIDR blocks "owned" by a site, used to validate
new prefix creation at that site. Until then, a site can host any CIDR.
