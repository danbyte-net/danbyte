---
icon: lucide/zap
---

# Power

Danbyte can show how power gets from the panel to each device, how much a rack uses, and what goes down when a panel or feed is turned off.

```
Power panel → Power feed → PDU → Power port of the device
```

| | Is | Where |
|---|---|---|
| Power panel | The distribution board at a site | **Facilities → Power → Power panels** |
| Power feed | A circuit from the panel to a rack | **Facilities → Power → Power feeds** |
| Power port | Where a device takes its power in | On the device |
| Power outlet | Where a PDU gives power out | On the PDU |

## Set up the power of a rack

1. Press **Add power panel**, and give it a **Name** and a **Site**.
   { #add-a-power-panel }
2. Press **Add power feed**. Pick the panel and the **Rack**, and fill in voltage and amperage.
   { #add-a-power-feed }
3. Add the PDU as a [device](../dcim/devices.md), and [connect](../dcim/cabling.md) its power port to the feed.
4. Connect the power ports of the other devices to the outlets of the PDU.

You need *add* on power panels, power feeds and cables.
{ #device-power-ports-outlets }

| Field of a feed | |
|---|---|
| **Type** | **Primary** or **Redundant**. Only primary feeds count as the supply of the rack |
| **Side** | A or B. Used by the [compliance rule](compliance/checks.md#power-feeds) for power on two feeds |
| **Phase** | **Single phase** or **Three phase** |
| **Max utilization (%)** | How much of the feed you want to use at most |

On an outlet, name the inlet that feeds it, and the phase. On a power port, fill in the maximum and the allocated draw in watts.

How a rack's power is added up is under [Capacity](../dcim/racks.md#capacity). Danbyte plans with these figures. It doesn't measure.

To count what hangs on a UPS, edit its power panel and choose the device under **Supplied from UPS**. See [UPS and batteries](../dcim/ups.md).

To see where power is short, color a [floor plan](floor-plans.md#color-by) by **Power**.

## What is affected {#affected}

The **Affected** tab of a panel or feed lists the racks and devices behind it:

| Mark | Means |
|---|---|
| **Outage** | The rack has no other feed |
| **Reduced redundancy** | Another feed still works |

**Plan maintenance** makes a [maintenance](maintenance.md#events) with them.

## Change or delete several {#editing-and-deleting-several-at-once}

Tick rows for **Edit** or **Delete**. When one value isn't right, nothing is changed.

A panel with feeds is kept, unless you tick **Delete their feeds too**.

!!! warning
    When a feed is deleted, its cable to the PDU is deleted too.

Use the API: [Power and cooling API](../reference/api/facilities.md).
