---
icon: lucide/component
---

# Device catalog: ports and parts of a type {#component-templates}

A device type lists the ports and parts that the model has. Every new device of the type gets them, so you never type 48 interfaces by hand.

## Add ports to a type

1. Open the device type and its **Components** tab.
2. Pick the kind, such as **Interfaces** or **Power ports**, and press **Add**.
3. Write the **Name**. A range such as `Gi1/0/[1-48]` adds 48 at once.
4. Pick the **Type** and save.

You need *change* on device types. Existing devices don't change until you [sync them](#sync-an-existing-device-to-its-type).

| Kind | Worth knowing |
|---|---|
| **Power outlets** | Name the inlet that feeds the outlet, so that a trace can follow it |
| **Front ports** | Each belongs to a rear port |
| **Cooling intakes**, **Cooling outflows** | See [Cooling](../../features/cooling.md#cooling-intakes-and-outflows) |
| **Module bays** | A place for a card or power supply, see [Modules](modules.md) |
| **Inventory** | Parts with a serial number, such as disks, processors and memory. See [Inventory](../inventory.md) |
| **Aux ports** | All other connectors: USB, HDMI, SD card, alarm contacts, antenna connectors |
| **Services** | A TCP or UDP service on every device of the type. Tick **Monitor** to check it |

Write `{position}` in a name for the number of the member in a stack, see [Names in a stack](../virtual-chassis.md#position-aware-interface-names).

### Change many at once

Tick the rows for **Edit**, **Rename**, **Clone** and **Delete**. **Rename** finds and replaces a part of the names, and shows the new ones first. Marks on photos and
places on the panel follow the new name. Rename and clone take at most 1,000 rows.

## Sync an existing device to its type {#sync-an-existing-device-to-its-type}

To give a device the ports you added to its type:

1. Open the device and choose **More → Sync from type**.
2. Look at the list. It has what the device is missing, and what is *not in type*: ports that the type doesn't have.
3. Confirm.

Ports that are not in the type are kept, unless you tick **Also remove**.

!!! warning
    Removing a port also removes its cables. Its IP addresses stay, but are no longer assigned to anything.

It needs *change* on the device. A sync compares names only. It never renames a port or changes its type, and it leaves the ports of installed modules alone. An
empty bay gets its default module.

### All devices of a type {#sync-all-devices}

**Sync devices** on the device type does the same for all its devices, in the background. It says first how many will change. Devices you may not change are
skipped and counted.

## Antennas {#antennas}

- An antenna inside an access point is a part of it. Add it under **Antennas** on the type, or on the device.
- An antenna on a mast or a wall is a device of its own. Give its type an antenna and an aux port with the right connector, and draw the
  cable between the two aux ports.

An antenna has a type, gain in dBi, bands, polarization and connector. **Direct mount** is for one that is screwed on without a cable.

## Chassis with whole devices in it {#device-bays-chassis-nesting}

A blade server in a chassis is a device of its own, with its own ports and addresses.

1. Set **Subdevice role** to **Parent** on the type of the chassis, and to **Child** on the type of the blade.
2. Add **Device bays** to the chassis type.
3. On the chassis, open **Components → Hardware** and press **Install…** at a bay.

For a card that adds ports to the device itself, use a [module](modules.md).

## Parts {#inventory-items}

Under **Inventory** you list disks, processors, memory, power supplies and fans. On the device they are under **Components → Hardware**.

- **Kind** decides the fields: a disk has media and capacity, a processor has cores.
- **Slot** says where the part is, such as *DIMM A1*.
- **Status** shows a failed part in red on the panel. Each tenant starts with Active, Planned, Failed and Spare.
- **Add another** saves the part and opens the next one, with the next name and slot.

Tick several parts to change their status, kind, speed or tags together.
{ #bulk-editing-parts }
