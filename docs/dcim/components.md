---
icon: lucide/component
---

# Ports and parts of a device

The **Components** tab of a device has its interfaces, ports and parts. A new device gets them from its
[device type](device-catalog/components.md).

| Under | What it has |
|---|---|
| **Interfaces** | [Interfaces](interfaces.md) with addresses and VLANs |
| **Console** | Console ports and console server ports |
| **Power** | Power ports and outlets |
| **Cooling** | [Intakes and outflows](../features/cooling.md#cooling-intakes-and-outflows) |
| **Front ports**, **Rear ports** | The two sides of a patch panel |
| **Hardware** | Modules, device bays, antennas and [inventory items](inventory.md) |

**Columns** chooses what a table shows, and **Download** exports it. Your choice is kept for you.

## Add many at once {#adding-many-components-at-once}

Write a range in the name. `Disk[1-5]` makes Disk1 to Disk5, and `Eth[01-04]` makes Eth01 to Eth04. At most 128 at once. All other fields are the
same for each.

- They are made in order. If a name is taken, the ones before it stay.
- Front ports also step the strand. `Front[1-24]` on a rear port with 24 strands wires them all.
- For more than 128 interfaces, use **Bulk add**. See [Add many interfaces at once](interfaces.md#add-many-interfaces-at-once).

To give existing devices the ports that were added to their type, see
[Sync an existing device to its type](device-catalog/components.md#sync-an-existing-device-to-its-type).

## Edit many at once {#edit-many-at-once}

Tick the rows and press **Edit**. Fields left on **Keep current** aren't changed. **Delete**, **Rename** and **Clone** are on the same bar.

Edit and delete of more than 1,000 rows run in the background. Rename and clone take at most 1,000.

Every component has a **Description** of 255 characters, for example for a ticket number.
