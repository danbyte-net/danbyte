---
icon: lucide/snowflake
---

# Cooling

Danbyte compares the heat of the devices in a rack with what the rack's cooling takes away, and refuses a liquid-cooled device in a rack that has no liquid cooling. You can also record the cooling units and the pipes to each device.

| To | Do this |
|---|---|
| Know whether a rack gets too warm | [Set the cooling of racks and types](#a-racks-cooling) |
| See what goes down with a cooling unit | [Add the units and feeds](#cooling-sources-and-feeds) |
| See which loop cools a device | [Add intakes and outflows](#cooling-intakes-and-outflows) |

## Racks and devices {#a-racks-cooling}

1. On the [device type](../dcim/device-catalog.md#device-types), set **Cooling**: air, liquid, hybrid or immersion. Empty means air.
   { #how-hardware-is-cooled }
2. On the rack or its type, set under **Cooling** what it takes and how many kW it removes.

A device can have its own cooling when that [field is shown](../dcim/devices.md#built-in-fields). It wins over the type's.

### Which devices a rack takes {#which-hardware-a-rack-takes}

| Rack | Takes |
|---|---|
| Not set | Everything |
| **Air** | Air-cooled |
| **Hybrid**, **Liquid** | Air, liquid and hybrid |
| **Immersion** | Air and immersion |

A device that doesn't fit is refused. The same goes for a blade in a chassis and a module in a device.
{ #blades-and-modules }

When you change the rack's cooling later, its devices stay. The **Capacity** card then says how many don't fit, such as *2 mismatched*. Click it for the list.

### How the heat is counted {#heat-load-and-capacity}

The heat of a device is the **Heat output (W)** of its type. Without one, it is the power it draws. A PDU gives no heat. A blade without a rack of its own counts in the rack of its chassis.

What the rack can take away is its own capacity, or else what its primary cooling feeds deliver. **Cooling** on the rack's page shows both, such as *3.2 kW / 10 kW*. A [floor plan](floor-plans.md#color-by) can be colored by it.
{ #on-the-floor-plan }

## Cooling units and feeds {#cooling-sources-and-feeds}

1. Open **Facilities → Cooling → Cooling sources** and press **Add cooling source**. Pick the site and the type, such as a chiller or a CRAH, and fill in the **Rated capacity (kW)**.
   { #cooling-sources }
2. Open **Cooling feeds** and press **Add cooling feed**. Pick the source and the **Rack**.
   { #cooling-feeds }

| Field of a feed | |
|---|---|
| **Type** | **Primary** counts for the rack. **Redundant** must be able to carry the rack alone, and isn't added |
| **Max utilisation (%)** | How much of the feed the rack may use, 80 % at first |
| **Flow**, **Supply**, **Return** | Litres each minute, and temperatures in °C |

What a feed delivers is its capacity times **Max utilisation**.
{ #capacity }

**Affected** on a source or a feed lists the racks and devices behind it, as for [power](power.md#affected).
{ #affected }

Several can be changed or deleted at once, also [as for power](power.md#editing-and-deleting-several-at-once).
{ #many-at-once }

## Liquid to each device {#cooling-intakes-and-outflows}

A liquid-cooled device has an intake. A CDU also has an outflow that feeds other devices.

1. On the device, open **Components → Cooling** and add an intake.
2. Under **Fed from**, pick a cooling feed, or the outflow of a CDU.
3. On a CDU, add an outflow and pick the intake that feeds it.

Put them on the [device type](../dcim/device-catalog/components.md) to have them on every new device.

The **Cooling path** card on the device then shows the way from the unit to the device.
{ #cooling-path }

| It says | Do this |
|---|---|
| **Not connected** | Fill in **Fed from** on the intake, or the intake of the CDU's outflow |
| **Loop** | The path comes back to the same device. Correct one of the intakes |
| **Too deep** | There are more than 8 devices in a row |

When intakes say what flow they need, the feed's page compares it with its own. The rack's **Devices** tab can list liquid-cooled devices without a connected intake.
{ #flow }

## Permissions

Sources, feeds, intakes and outflows each have their own permissions. What you may not view reads *Hidden*.

Use the API: [Power and cooling API](../reference/api/facilities.md#cooling). How it works inside: [Power and cooling: how it works](../architecture/facilities.md).
