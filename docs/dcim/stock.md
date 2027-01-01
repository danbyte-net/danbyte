---
icon: lucide/boxes
---

# Inventory & stock

The inventory has every part with a serial number: transceivers, disks, processors, memory, power supplies, fans and modules. A part is in a device, or in stock at a site. It keeps its serial number and history when it moves. Find it under **DCIM →
Modules & parts → Inventory**.

| Tab | Shows |
|---|---|
| **All** | Every part, and where it is |
| **Stock** | Parts that are in no device |
| **Counts** | How many of each part number, by site and location |

For what is in the ports of a device, see [Transceivers](inventory.md).

## Add a part

- To a device: open it and choose **Add → Inventory part**. A name such as `Disk[1-5]` adds five.
- To many devices: add it to their [device type](device-catalog/components.md#inventory-items).
- To stock: add it with a **Site** and a **Location**, and no device.

You need *add* on inventory items at that site.

## Take a part out {#removing-a-part}

Press **Remove** at a transceiver or a module, and choose:

| Choice | The part |
|---|---|
| **Move to stock** | Goes to a site and location. The status becomes *In Stock* |
| **Keep on device** | Stays on the device's list as *Spare* |
| **Scrap / RMA** | Goes to stock as *RMA* or *Scrapped* |
| **Delete** | Is gone. Only for modules |

The ports that a module brought [are removed with it](device-catalog/modules.md#install-and-remove-a-module).

## Put a part in from stock {#installing-from-stock}

- A transceiver: press **Set** at the port and choose **From stock**. Those that fit come first, and those at the same site.
- A module: press **Install…** at the bay and choose **From stock**.

## Move stock to another site

Tick the parts under **Stock** and choose **Send to site**. They go in a [delivery](../features/deliveries.md), and the other site confirms them.

## Parts on order {#parts-on-order}

Fill in **Order reference** and **Expected on**, and give the part a status marked *Planned*. The **Arrival** filter shows what is due or late. When they come, press **Received** on the
[Equipment tab](../models/site.md#the-equipment-tab) of the site, and fill in the serial numbers.

## Statuses {#inventory-states}

Each tenant starts with *Active*, *Spare*, *In Stock*, *RMA*, *Scrapped*, *Planned*, *Failed* and *Empty*. You can change them under **Customize → Statuses**. Danbyte sets the status when a part is moved.

## Report {#inventory-report}

**PDF report…** makes a list of the parts the filters show: totals, counts for each part, and every item, at most 20,000. A report that is too large is refused. Filter the list more, or leave out the items.

## Permissions

| To | You need |
|---|---|
| See parts | *view* on inventory items. For modules, *view* on modules |
| Move a part | *change* on inventory items, at both sites |
| Take out a module | *delete* on modules and *add* on inventory items |
| Install a module from stock | *change* on inventory items and *add* on modules |

Use the API: [Inventory API](../reference/api/inventory.md). How it works inside: [Inventory: how it works](../architecture/inventory.md).
