---
icon: lucide/building-2
---

# Sites

A site is a place where you have equipment: a data center, an office, a building. Devices, prefixes, VLANs and racks belong to a site, and a user can be limited to some sites. Find them under **Organization → Sites
→ Sites**.

## Add a site

1. Press **Add site** and fill in the **Name**. It can be used once in the tenant.
2. Fill in the **Address** to see the site on the [map](../features/site-map.md).
3. Save.

You need *add* on sites.

| Field | Worth knowing |
|---|---|
| **Short name** | Used where names are made for you, such as in [blueprints](../features/blueprints.md) and on [labels](../features/label-templates.md). Can be used once |
| **Region** | See [Regions and locations](../features/regions-locations.md) |
| **Time zone** | The site's page shows the time there |
| **Gateway policy** | Which address becomes the gateway of a new prefix: the first, the last or none. See [Gateways](../features/prefix-crud.md#gateway) {: #gateway-policy } |
| **VRFs** | Only a note of the VRFs in use there |

## The site's page {#detail-page}

It has the devices, prefixes, VLANs, circuits, racks, cabinets, locations, floor plans and contacts of the site. **Access** says who may work there.

To compare all sites, choose **Overview** on the list of sites. See [Sites overview](../features/site-overview.md).

## Equipment on its way {#the-equipment-tab}

The **Equipment** tab has three groups:

| Group | What is in it |
|---|---|
| **Arriving** | Devices and parts with a status marked *Planned*. **Late** when their day has passed |
| **Not installed** | Devices in the statuses you pick, such as *Staged*, and all parts in stock |
| **Installed** | The number of the other devices |

### Add what you ordered {#add-planned-equipment}

1. Press **Add planned**.
2. Pick the device type and fill in the **Name**, such as `sw-[01-10]` for ten devices. At most 128.
3. Fill in **Expected on** and **Order reference**. With a **Rack** and **First position**, the devices are placed above each other.
4. Press **Preview**. It shows names and units that are in use.
5. Add them. All are added, or none.

### When it arrives {#received}

1. Tick the rows and press **Received**.
2. Fill in serial numbers and asset tags. ++enter++ goes to the next field, so you can use a barcode scanner.
3. Pick the status and save.

A number that is already in use is shown at its row, and nothing is saved until you correct it.
{ #send-to-site }

**Send to site** sends the ticked rows to another site in a [delivery](../features/deliveries.md).

### When it is installed {#installed}

Tick the devices and press **Installed**. Check the status, and pick a rack and position for those that have none.

Adding needs *add* on devices at the site. Receiving and installing need *change* on every ticked row. At most 500 rows at once.
{ #permissions-and-api }

## Capacity {#the-capacity-tab}

The **Capacity** tab adds up the racks of the site: space, power, cooling and ports, for each floor plan. Choose above the cards what the small plans are colored by. The colors are green, amber and red as
[on the rack](../dcim/racks.md#capacity).

**Not on a floor plan** has the racks that aren't placed. Racks on a plan you may not view aren't shown there.

## Delete a site

A site with racks, cabinets, circuits, power panels or cooling units can't be deleted. Move or delete them first.

!!! warning
    The site's locations, floor plans and parts in stock are deleted with it. Devices, prefixes and VLANs stay, but have no site.

Use the API: [Sites and places API](../reference/api/sites.md).
