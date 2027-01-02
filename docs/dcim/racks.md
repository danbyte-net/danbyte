---
icon: lucide/container
---

# Racks

A rack shows which device is in which unit, and how much space, power, cooling and ports are left. Find racks under
**DCIM → Racks & cabinets → Racks**.

![A rack with its facts, its capacity and the front with every port](../assets/racks/rack.png)

| To | See |
|---|---|
| Read the drawing, move devices in it, see it in 3D, print it | [Elevation and 3D](racks/elevation.md) |
| Say how cables run through the rack | [Cables in the rack](racks/cables.md) |
| Put devices on a DIN rail | [Cabinets](cabinets.md) |
| Place racks in a room | [Floor plans](../features/floor-plans/equipment.md) |
| Use the API | [Racks API](../reference/api/racks.md) |

## Add a rack

1. Open **DCIM → Racks & cabinets → Racks** and press **Add rack**.
2. Fill in **Name** and **Site**.
3. Pick a **Rack type** if you have one. It fills in the sizes. Otherwise set **Height (U)** and **Width**.
4. Save.

You need *add* on racks at that site.

| Field | Worth knowing |
|---|---|
| **Role** | Your own, such as *Network* or *Storage*. Its color shows in lists and on floor plans {: #rack-roles } |
| **Location**, [**Room**](rooms.md) | Where it stands. **Rack elevations** on a location shows all its racks beside each other |
| **Starting unit**, **Descending units** | How the units are numbered |
| **Outer width**, **Outer depth (mm)** | The size of the whole rack. Used on floor plans and in 3D |
| **Weight budget**, **Power budget (W)**, **Cooling** | What the rack may hold. See [Capacity](#capacity) |
| **Look** | How it is drawn [in 3D](racks/elevation.md#look) |

You can't make a rack smaller than its devices allow. The message names those that are in the way.

### Rack types {#rack-types}

A rack type is a model of rack. It gives new racks their sizes, budgets and look. Add them under **DCIM → Racks & cabinets → Rack types**, or press
**Import from library**.

A type can also have **accessories**, usually its two vertical PDUs. Tick **Create … accessories** when you add a rack, and they are made as devices with their
outlets, named after the rack. It needs *add* on devices at the site.

When you change a type, its racks keep what they have. To copy the changes to a rack:
{ #syncing-a-rack-with-its-type }

1. Open the rack and choose **More → Sync type**.
2. Look at the preview: sizes and budgets that differ, accessories to add, and PDUs to put right.
3. Confirm.

A sync never deletes a device. PDUs that the type no longer has are only listed.

## Mount a device in a rack {#mount-a-device-in-a-rack}

On the device's form, pick the **Rack** and then:

| Field | |
|---|---|
| **Position (U)** | The lowest unit it uses. Units in use are grey |
| **Face** | **Front** or **Rear**. Empty takes both sides |
| **Side (half-width)** | Left or right, for a [half-width](#half-width-devices) device |

Or click a free unit in the drawing beside the fields, or drag the device there to another one. You can also press **Assign** at a free unit on the rack's page, or drag a device to another unit there.

Danbyte refuses a place where the device doesn't fit:

- A device with **Full depth** on its type fills both sides. Two short devices can share a unit, one at the front and one at the rear.
- The device must be at the same site as the rack.
- The rack's cooling must be able to take it, see [Cooling](../features/cooling.md#which-hardware-a-rack-takes).

A device type can't get a height or depth that no longer fits where its devices are.

To find old records that break these rules, run `manage.py check_dcim_integrity`. It changes nothing.

### Half-width devices {#half-width-devices}

Set **Rack width** to **Half width** on the device type. Two such devices then stand beside each other in one unit.

### Vertical PDUs {#zero-u-side-mounting-vertical-pdus}

A vertical PDU hangs on the side of the rack and uses no unit.

1. Give its device type 0 **Rack units (U)**.
2. On the device, set **Side mount (0U)** to the left or right rail.
3. Set **Channel** to the side it is reached from, front or rear. Empty shows it on both.

**Offset from base (mm)** and **Span (U)** say where it starts and how long it is. The base is the lower edge of the lowest unit; use a negative offset, down to -200, for a strip that starts below it. Without an offset, it starts where its device type says under **Rack mounting**, or at the base. Without a span, it is drawn over about three quarters of the rack. **0U channel** puts it in one of the
rack's [channels](racks/cables.md#pathways).

The room beside the rails is what the **Outer width** has more than the rails. The rack's form shows how much that is.
{ #zero-u-space-room-for-pdus-and-cabling }

## Capacity {#capacity}

The **Capacity** card has the used and free units, ports, power, cooling and weight. The same figures are on floor plans, on the site's
[Capacity tab](../models/site.md#the-capacity-tab) and in the racks list, where you can add **Power**, **Cooling**, **Ports** and **Panel ports** under **Columns**.

| | How it is counted |
|---|---|
| **Used** | Units with a device. Vertical PDUs and devices with **Exclude from utilization** don't count |
| **Power** | What the devices draw, of what the rack has |
| **Cooling** | The heat of the devices, of what the cooling takes away. See [Cooling](../features/cooling.md) |
| **Ports**, **Panel ports** | [Ports in use](devices.md#what-counts-as-a-port), with patch panels apart |
| **Weight** | The weight of the device types, of the budget. Types without a weight aren't counted |

The power a rack has is the first of these that is known:

1. the rack's **Power budget (W)**;
2. its primary [power feeds](../features/power.md);
3. the rating of its PDUs. With two or more, they are taken as an A and a B side and the smaller side counts, because each must carry the rack alone.

What the devices draw is the allocated draw of their power ports. Where that is empty, the maximum counts and the figure is marked *nameplate*. The draw of a PDU
itself isn't counted, because it is the draw of the devices behind it.

The bars are green, amber from 80 % and red from 95 %. A tenant administrator can change that under **Settings → Devices & maps → Devices → Rack capacity**.

## Move a rack to another site {#move-a-rack-to-another-site}

1. Open the rack and choose **More → Move to site…**.
2. Pick the **Site** and, if you want, a **Location**.
3. Look at the list and confirm.

All devices in the rack go with it and keep their unit. Their old location and room are removed, and so is the link of their tile on a floor plan.

The move is refused while something is still tied to the old site. The list says what:

- a cable or power feed from outside the rack;
- a VLAN, an address or a cluster of the old site;
- a stack or chassis with members in another rack;
- a rack with the same name at the new site;
- with [site separation](../access/site-separation.md), a type, status or tag that only the old site has.

You need *change* on the rack and on every device in it, at both sites.

## Several racks at once {#work-on-several-racks-at-once}

Tick racks in the list to print [labels](../features/label-templates.md), export or delete them. A rack with devices in it isn't deleted.

## Photos {#images}

**Images** on the **Overview** holds photos of the rack. It needs *change* on racks.

How it works inside: [Racks: how it works](../architecture/racks.md).
