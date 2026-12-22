---
icon: lucide/layout-list
---

# Sites overview

Every site on one page, worst risk first. Open **Sites** and switch from
**List** to **Overview**; the choice stays in the URL
(`/sites?view=overview`).

## The columns

| Column | What it counts at the site |
|---|---|
| **Risk** | High, Medium, Low or No data - see [Risk](#risk). Press it for the reasons. |
| **CVEs** | Different open CVEs on its devices and virtual machines, with the [Fix first](vulnerabilities.md) ones on their own badge. A CVE on forty devices is one. *No data* when none was found and no device there has a known software version. |
| **Devices**, **Racks** | Those installed. |
| **Capacity** | Rack units used of all units in its installed racks. |
| **Arriving** | Planned devices and parts, with the late ones marked. |
| **Address space** | Its top-level prefix blocks - the first, then **+N** - how much of them is split into smaller prefixes, and each [prefix role](prefix-crud.md#prefix-roles)'s share as a pill (*IT /19*, *OT /19*). An address counts for its most specific labelled prefix, and each VRF is its own space. [Reserved](prefix-crud.md#reserved-space) space is in neither figure; it has its own badge. Opens the site's [address plan](prefix-crud.md#address-plan); the map button opens its [site map](prefix-crud.md#site-map) over the page. |
| **In stock** | Parts in the [stock pool](../dcim/stock.md). |
| **Open alerts** | Firing alerts, less those [explained](monitoring.md) by a device that is down upstream. |
| **Ending soon** | Support, warranty, hardware and OS dates within 90 days, as the [Lifecycle overview](lifecycle-overview.md) counts them. |
| **Open tasks** | Unfinished [tasks](planning.md) linked to the site or to something at it. |
| **Software version known** | Installed devices with a known software version. |

Columns sort, hide and download as on other lists; **Region**, **Risk** and
**Address space** filter. The address-space filter finds sites with **No
address space** and those with **Unlabelled space**: block space no prefix
role covers, IPv4 or IPv6. **Prefix role** finds the sites with space for a
role. A link from a dashboard limited to some sites also filters on
**Site**; untick it there to see the rest. Sites come sorted by risk, then by how many Fix first CVEs they have.

A number is a link when the list it opens shows the same number. Where the
list would show another, the number is plain text.

## Risk

| Level | Any of |
|---|---|
| **High** | A Fix first CVE · a critical alert · equipment past end of support |
| **Medium** | A High priority CVE · a critical compliance violation · support or lifecycle ending within 90 days · a support contract, warranty or software past its date · rack space over the tenant's critical level |
| **Low** | None of these, and enough to judge by |
| **No data** | Vulnerability checking is off · no devices · too few devices with a known software version |

- There is no score: the level is the worst reason, and every reason is
  listed.
- **Too few** is under half: below 50 % of the installed devices with a known
  software version, "no CVE" says nothing about the site
  (`MIN_VERSION_COVERAGE_PCT`). A site with a High or Medium reason keeps
  that level whatever its coverage.
- Fix first and High come from the tenant's
  [vulnerability policy](vulnerabilities.md). A CVE with an approved exception
  does not count.
- A critical violation is an open one of an enabled rule with severity
  **Critical**; acknowledged and excepted ones do not count.
- The capacity level is the tenant's **critical** capacity threshold, the one
  [rack pages](../dcim/racks.md) use.

## Planned equipment

Something planned is on its way, not installed. On this page a device, rack or
part whose status is marked **Planned** counts under **Arriving** only: not as
a device, rack, stock, capacity, alert, CVE, violation or ending date.

Only the status's **Planned** tick decides it, never its name. No status has
the tick until you set it, the built-in *Planned* included. Until a status for
devices has it, the page says so and counts every device as installed. With
**change** on statuses, **Mark a status…** beside that notice - and on a site's
[Equipment tab](../models/site.md#the-equipment-tab) - picks the status, lists
what the tick changes and sets it. You can also edit the status under
[Statuses](catalogs-and-settings.md#statuses) and tick **Planned**.

[ServiceNow hardware assets](servicenow.md#hardware-assets) on order or in
stock arrive here as planned devices and stock items.

Give incoming equipment an **Expected on** date. It is **late** from the day
after, while its status is still planned. The site's
[Equipment tab](../models/site.md#the-equipment-tab) lists it, and receives
and installs it.

## What you see

- Each number counts only what you may view of that type. Without view on a
  type, or at a site your permission does not reach, it is **-**, not 0, and
  the risk is worked out without it. The level and the reasons never tell of
  something you may not view.
- Someone limited to some sites sees those sites.
- The [working site](../access/working-site.md) does not narrow the page: it
  is there to compare sites.

## On a dashboard

The same figures come as [dashboard widgets](dashboard.md#site-widgets), and
the built-in [Sites dashboard](dashboard.md#the-built-in-sites-dashboard)
puts them on one page.

## API

`GET /api/sites/overview/` answers every site at once, sorted as the page
shows them. It needs **view** on sites; an API token gets what its user may
view. `?site=` and `?region=` narrow it to those sites, ids separated by
commas; a region includes its sub-regions.

| Field | Holds |
|---|---|
| `results[].risk` | `level` (`high`, `medium`, `low`, `no_data`) and `reasons`: `code`, `level`, `count` (a percentage for `capacity`), `linked` |
| `results[].cves`, `fix_first`, `devices`, `racks`, `stock`, `alerts`, `ending`, `tasks` | A number, or null when you may not view what it counts |
| `results[].capacity` | `used` and `total` units, `pct` |
| `results[].arriving` | `devices`, `parts`, `late_devices`, `late_parts`, and `first_expected_on`, the earliest expected date among them or null. `devices` is null while no device status is marked planned |
| `results[].coverage` | `known` of `total` installed devices |
| `results[].address_space` | `first` block, `blocks`, `family`, `used_pct` (the share split into smaller prefixes), `roles` (`id`, `name`, `color`, `size` as prefix lengths), `reserved` (the size held for later, in no other figure) and `unlabelled`; null when you may view no prefix at the site |
| `results[].linked` | The numbers whose list shows the same |
| `vulnerabilities_enabled` | Vulnerability checking is on for the tenant |
| `planned_devices_marked` | A status for devices is marked planned |

The number of database queries does not grow with the number of sites.
