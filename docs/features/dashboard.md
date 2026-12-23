---
icon: lucide/layout-dashboard
---

# Dashboard

The dashboard is your home page - a customizable, at-a-glance view of your
network built from live IPAM, DCIM, and monitoring data for the current tenant.

## Reading the dashboard

The page is a mosaic of tiles:

- **Stat tiles** - single big numbers you can click through to the full list: IP
  addresses, prefixes, devices, sites, VLANs, and firing alerts.
- **Chart widgets** - breakdowns and gauges, such as reachability, IPs by status
  or role, prefixes by family, devices by type or site, and your busiest
  prefixes by utilization. The **donut legends and bars are clickable** - click a
  slice or bar to jump to that object's list (e.g. a *Devices by type* bar → the
  Devices list).

  *Top prefixes* and *IPs by scope* count every address in the tenant, so
  the server keeps them for up to **5 minutes** per tenant and per reader's
  access and scope. Adding, editing or deleting a prefix or an address
  shows at once; an import or bulk change that writes addresses directly
  can take up to those 5 minutes to show.
- **Map widgets** - a live **OSM map** of your sites/devices/cables, and a
  **Floor plan** widget that renders one of your floor plans read-only with live
  tile status (monitoring rings + rack utilisation), each linking to its full
  page. The floor plan widget draws the plan as its page shows it to a viewer:
  the plan's saved *Display* settings (hidden objects, area names, photos,
  Color by, cables, background muting) and its walls, rooms and areas, text
  labels, trays and cable routes. It frames the plan's content - the whole
  grid when the plan has a background - and refits when the widget is
  resized. Hovering a tile shows its popover; clicking a rack, device or
  cabinet opens it on the full floor plan. Nothing can be edited from the
  widget, and a session's Display changes on the floor plan page do not carry
  over to it.
- **Certificate widgets** - **Certificate health** (expiry buckets across the
  whole inventory), **Expiring certificates** (expired or within 30 days), and
  **Expired certificates** (already past expiry). Add them from *Add widget*.
- **Support coverage** - devices per [coverage status](support-coverage.md),
  narrowed by site and manufacturer, and the support contracts that end
  soonest. A count opens the devices list filtered to it.
- **Vulnerabilities** - open [vulnerability records](vulnerabilities.md#the-vulnerabilities-page)
  per priority (Fix first, High, Medium, Low), those known exploited (CISA
  KEV) and those new this week (a match first seen in the last 7 days).
  Counts follow your scope; each opens the Vulnerabilities page filtered to
  it. Shows *Vulnerability data is off* while the feature is off.
- **Site widgets** - **Sites by risk**, **Needs attention**, **Arriving
  equipment** and **Fullest sites**, from the
  [Sites overview](site-overview.md). See [Site widgets](#site-widgets).
- **PRTG widgets** - **Sensor** (one channel of one [PRTG sensor](prtg.md#sensors)
  as a gauge, lookup bar, value or sparkline over 1h, 24h or 7d) and
  **Sensor alarms** (the down and degraded sensors). See
  [Sensor widgets](#sensor-widgets).
- **Activity widgets** - **Changelog** (the latest audit changes across the
  tenant: who changed what, each linking to the full change and out to the audit
  log) and **Recent activity** (latest monitoring status changes).
- **Monitoring widgets** - **Availability** (seven days, time reachable over
  time measured, as a gauge), **Alerts per day** (opened against resolved, the
  last seven days), **Latency** (median and 95th percentile per hour over
  the week, one check kind at a time, busiest first; past a week, one point
  a day), **Flapping** (the checks currently flagged, with a
  link to confirm them) and **Status history** (the status strips of the
  addresses and devices you pick - the same strip and availability figure
  their Monitoring tabs draw, over 1h to 90d, refreshed every minute; pick
  them while editing the dashboard - tick several in the picker, or in its
  advanced search, and add them in one go - up to twelve per widget, and add
  the widget more than once to watch different sets). Add them from *Add
  widget*; all follow the same site scoping as the monitoring pages, and
  without view on IP addresses they, and **Recent activity**, stay empty.

Colours come from your own statuses and roles where you've set them, so the
charts speak your network's language. A donut fills the tile: in a wide tile
the legend sits beside the ring and takes only the width its names need; in a
narrow one the ring sits on top and the legend flows underneath.

Every chart segment is a **deep link**: click a slice or bar (or a legend row)
and it opens the matching list already filtered - *IPs by status* → the IP list
for that status, *Devices by type* → those devices, *Firing alerts by severity*
→ the alerts list, and so on. The monitoring **Certificate & key health** tiles
work the same way. The other charts open where their data lives:

- the **Reachability** gauge → the checks list, **Availability** → Explore;
- an **Alerts per day** bar → that day's state changes on History;
- the **Latency** chart → the Latency view;
- the **SLA** widget's budget bar → the agreement. Its white marker is how much
  of the period has gone: a bar past it is spending the budget faster than time
  passes. Hover it for both figures.

Over a time frame longer than a week, time axes show the date, not the
weekday, so every point has its own label.

Availability and Latency read the hourly and daily
[rollups](monitoring.md#uptime-sla), the same records as Explore and the
Latency view they open, so the figures agree:

- availability is time up over time measured, with stale counted as
  unmeasured;
- a latency point is the probe-weighted mean of each check's own median
  and 95th percentile for that hour;
- the open hour is as the rollup timer last wrote it, at most five minutes
  behind.

### What a page load asks for

The dashboard reads its figures in one request, and only the figures the
widgets on show need. A widget you have not placed costs nothing. Adding one
while editing fetches its figures; the rest stay on screen meanwhile. Your
first visit with no layout of your own reads everything once, since the
tenant's starting layout comes with it.

The rest of the page loads lazily as well:

- the dashboard switcher reads the list of dashboards when you open it;
- a **Floor plan** widget reads the one plan it shows, and the full list of
  plans only while you edit the layout, for its picker.

API clients can do the same: `GET /api/dashboard/?include=recent_ips,latency_by_kind`
computes only those keys and returns the others empty. Without `include`
every key is computed. The counts, the check and alert totals and the
reachable share always come. An unknown key is a 400.

The [site widgets](#site-widgets) and a map colored by risk read the Sites
overview instead, in one request for all of them. With none of them placed it
is not asked for.

## What opens first

The Dashboard link opens the first of these that applies:

1. **Your own choice**: a dashboard you picked with **Open as my dashboard**,
   or else a layout you saved yourself.
2. **Your group's**: the [starting dashboard](permissions.md#starting-dashboard)
   set on a group you are in. With several, the first group by name wins.
3. **The tenant default**, when an admin set one.
4. **The built-in layout.**

A dashboard you can no longer see, or one that was deleted, is passed over for
the next in line. A landing page of your own in your preferences comes before
your group's dashboard, not before one you picked. **Reset** drops your own
layout, so your group's dashboard applies again.

## Customizing it

Click **Edit layout** to rearrange; the dashboard stays clean and read-only
otherwise. In edit mode each tile gets a drag grip and a remove button.

| Action | Effect |
|---|---|
| **Edit layout / Done** | Toggle edit mode on/off. |
| **Add widget** | Opens a list of widgets you haven't added yet. |
| **Drag the ⠿ handle** | Move the widget - it snaps to grid cells and the others re-pack live. |
| **Drag the corner grip** | Resize - also snapping to cells. Each widget has sensible min/max sizes, so the changelog can go full-width (or near full-screen) while a small gauge can't be stretched into empty border. |
| **× on a widget** | Removes that widget. |
| **Reset** | Drops *your* layout: you fall back to the next in [what opens first](#what-opens-first). |
| **Set as new-user default** *(admins)* | Saves your current layout as the starting dashboard for new users of the tenant. (Until 0.17 a layout saved this way was ignored and new users got the built-in one.) |

Widgets cope with their given size: lists and tables scroll inside the tile,
charts sit centred, and the map / floor plan stretch to fill.

!!! note
    Your layout (positions **and** sizes) is saved **to your account**, so it
    follows you across browsers and devices. A layout saved before this
    existed is picked up from the browser and adopted automatically - nothing
    resets. New users start from their group's dashboard, the tenant's
    admin-set default or the built-in layout, the first of these that exists.

## Named dashboards

Besides your own dashboard, you can build named ones: "Aarhus DC", "Core
SLA", the NOC wall. The dashboard title is a switcher. It lists your own
dashboard, every named one you can see, and **All dashboards**
(`/dashboards`), where **New dashboard** starts one.

A named dashboard has its own layout and settings:

| Setting | What it does |
|---|---|
| **Who sees it** | Only you, everyone in the tenant, or chosen groups. You can share with groups you are in; someone who manages users can share with any group. |
| **Time frame** | 24 hours, 7, 30 or 90 days, for the monitoring charts and the figure widgets. |
| **Refresh** | When opened, or every 30 seconds up to 15 minutes. |
| **Scope** | Sites, regions, device roles, device types, tags and SLAs. Widgets that support it show only what matches. Empty means everything. |

Only the owner can edit a named dashboard. Anyone who can see one can
**Duplicate** it into a private copy of their own, or pick **Open as my
dashboard**, so that the Dashboard link opens it instead of their own layout.
**Stop opening this one**, or **My dashboard** in the switcher, goes back.
When that dashboard is deleted, the Dashboard link opens their own layout
again.

On **All dashboards**, tick rows to reveal the bulk bar. **Delete** first shows
what would happen: your own dashboards go, and one someone else shared with
you stays, named with the reason - only its owner deletes it
(`POST /api/dashboards/bulk-delete/`, `{ids, dry_run}`).

Every widget loads its data with the **viewer's** permissions, never the
owner's. A shared dashboard shows each viewer only what they could already
see.

A scope narrows what the widgets count:

- **Devices** match on their own site, role, type and tags.
- **Addresses** match on their site, their prefix's site or their device's
  site, and on their device's role and type.
- **Prefixes** match on their site and tags.
- An **SLA** scope means the addresses of that agreement's members.
- **Monitoring widgets** (check status, alerts, availability, latency,
  flapping, recent activity) follow the scoped addresses.
- The **figure widgets** below take the whole scope.
- **Counts of VLANs, VRFs, cables, interfaces, BGP sessions and static
  routes** stay tenant-wide.

- The **site widgets**, and the levels on a map colored by risk, follow the
  scope's sites and regions (with their sub-regions) only.

### The built-in Sites dashboard

**Sites** comes with Danbyte, for someone who looks after many sites: the risk
levels, the sites that need attention, a map colored by risk, arriving
equipment, the fullest sites, firing alerts and your own tasks. It is in the
switcher and on **All dashboards** for everyone who may view more than one
site, and it opens for nobody by itself.

It is read-only. **Duplicate** makes an ordinary private copy to edit and
share, and **Open as my dashboard** works as on any other. It compares sites,
so the [working site](../access/working-site.md) does not narrow it.

### TV mode

**TV** shows the dashboard full screen with nothing else on the page, for a
wall display. To cycle through several dashboards, give the URL a list:
`/dashboards/<id>?tv=1&cycle=<id1>,<id2>,<id3>&every=60`. Each dashboard
stays up for `every` seconds, 10 at the least.

### Widgets for SLAs and monitoring figures

| Widget | What it shows |
|---|---|
| **SLA** | One agreement's figure against its target. A bar shows the error budget spent, with a mark for how much of the period has gone. Pick the agreement while editing; add the widget more than once for several. |
| **SLAs** | Every active agreement with this period's figure and budget left. |
| **Availability by group** | Availability per site, role, device type or check type, worst first. |
| **Slowest against normal** | The checks furthest above their own usual latency. |
| **Coverage** | How much of the time was measured, overall and per check type. |
| **Maintenance** | Maintenance and outage events not yet closed, soonest first. |

The figure widgets read the [rollups](monitoring.md#uptime-sla), so they cover
the whole time frame even beyond the raw results' thirty days.

### Site widgets

They show the figures of the [Sites overview](site-overview.md), by its rules:
only what you may view counts, and a number you may not see is left out, not
shown as 0. They need view on sites.

| Widget | What it shows |
|---|---|
| **Sites by risk** | How many sites are at High, Medium, Low and No data. Each opens the overview on those sites. |
| **Needs attention** | The sites at High or Medium, worst first, with their main reasons. Press the level for all of them. |
| **Arriving equipment** | Planned devices and parts per site with the earliest expected date, late ones first. |
| **Fullest sites** | Rack space used per site, fullest first. Opens the site's Capacity tab. |

The **Map** widget has **Color by risk** while you edit the layout, off until
you tick it. The site markers then take the color of the risk level in place
of their own color and monitoring ring. Hover a marker for the level in words,
or a cluster for how many sites it holds at each level.

### Sensor widgets

Both need [PRTG monitoring](prtg.md) to be on.

| Widget | What it shows |
|---|---|
| **Sensor** | One channel of one PRTG sensor, with the sensor's state pill and a link to its device's or VM's Sensors tab with the panel open. While editing, pick a **Device** or **VM**, the **Sensor**, the **Channel** (*Primary* by default), the display - **Gauge**, **Lookup bar**, **Value** or **Sparkline** with its range (1h, 24h, 7d) - and an optional **Title** that replaces the widget's. Add it more than once for several. |
| **Sensor alarms** | The down and degraded sensors, worst and newest first, for every connection or one: sensor, device or VM, state and since when, capped to 5, 10 or 20 rows, with a link to the PRTG page's **Alarms** tab. |

The widgets keep only ids and read the sensor live on every refresh of the
dashboard, with the viewer's permissions: a sensor that is gone, or PRTG
switched off, reads *No data*; a device or VM the viewer cannot see reads
*No access*. A sparkline follows the sensor panel's rule: a number that did
not move reads *Steady over the last …*, a lookup channel shows its state
timeline.

## API

| Endpoint | |
|---|---|
| `GET /api/dashboards/` | The named dashboards you can see. `built_in` beside `results` holds the built-in ones offered to you; they are not in `count`. |
| `GET /api/dashboards/sites/` | The built-in Sites dashboard. 404 for someone who may view fewer than two sites; changing or deleting it is a 403. |
| `POST /api/dashboards/sites/duplicate/` | A private copy of it. |
| `GET /api/dashboards/home/` | `id` of the dashboard that opens first, or null, and `source`: `own`, `group` or null. |
| `PUT /api/dashboards/home/` | `{"id": ...}` picks one for yourself, `sites` included; null goes back to your own layout. |

## Related

- [Sites overview](site-overview.md) - where the site widgets' figures come from.
- [Monitoring](monitoring.md) - where reachability and alert data come from.
- [Tags & custom fields](tags-and-custom-fields.md) - define the statuses and
  roles that colour your charts.
