---
icon: lucide/calendar-clock
---

# Lifecycle

**Software & lifecycle → Lifecycle** shows what loses support next, and where: hardware, operating systems, software,
support contracts and modules, the soonest first.

![The Lifecycle page: devices with the source, the status, a bar for the time that is left and the end date](../assets/monitoring/lifecycle.png)

Danbyte has no dates of its own. Fill the list from one or more of these:

| Source in the list | Where its dates come from |
|---|---|
| **Hardware** | The device type. [Enter them](lifecycle.md#the-fields), or import a [model pack](../dcim/model-packs.md) that has them |
| **OS** | The platform. Enter them, or use [end-of-life data](end-of-life-data.md) |
| **Coverage** | Your [support contracts and warranties](support-coverage.md) |
| **Software** | Each [installed application](applications.md#installed-software), or end-of-life data |
| **Module** | **Replace by** on an installed module, such as a [UPS battery](../dcim/ups.md#modules) |

## Read the list {#the-page}

Each device or VM has a row for each source, so one device can be there several times. Click a number above the table to
see only those: *Past*, *≤ 90 d*, *≤ 180 d*, *≤ 1 y*, *Later* or *No date*.

| Status | Means |
|---|---|
| *Supported*, *Covered*, *Not due* | The end is far away |
| *Support ending*, *Expiring*, *Replace soon* | The end is near: 180 days for hardware, software and modules, 90 days for contracts, unless an administrator changed it |
| *End of life*, *Expired*, *Replacement due* | The end has passed |
| *Not covered* | No contract and no warranty |
| *Unknown* | No dates |

The bar shows how much of the time has passed. Red means over, amber means soon.

**Show undated** adds what has no date. **Download** saves the list as you have filtered it.

## See which versions are running {#versions-view}

Press **Versions** at the top. It counts devices and VMs for each platform and
[software version](lifecycle.md#software-target), and says whether that is the version you want. Click a number to see
which they are.

## Permissions

You see what you may view. Software also needs *view* on installed software, and modules on modules. A contract you may not view is only called
*Contract*, without its number.

Use the API: [Lifecycle API](../reference/api/lifecycle.md). How it works inside:
[Lifecycle: how it works](../architecture/lifecycle.md).
