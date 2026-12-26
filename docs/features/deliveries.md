---
icon: lucide/truck
---

# Deliveries

A delivery moves devices and stock parts from one of your sites to another. The other site sees them as arriving and confirms what came. Find deliveries under **Organization → Work → Deliveries**.

## Send something {#sending}

1. On a device, choose **More → Send to site**. For several, tick them in **Devices**, under **Inventory → Stock** or on a site's [Equipment tab](../models/site.md#the-equipment-tab), and press **Send to site**.
2. Pick the site. Fill in **Expected on**, the carrier and a message if you want.
3. Choose the **Status on the way**. **Keep its status** is for a device that stays in use.
4. Under **Also tell**, add users and groups who should know.
5. Check the list, and press **Send**. Nothing is sent while a row is in the way.

You need *add* on deliveries at your site, and *change* on what you send. You don't need any permission at the other site.

### What goes along {#what-sending-does}

| | |
|---|---|
| Addresses, VLANs, role | Stay |
| Rack, cabinet, location | Are left behind |
| Tags and custom fields that only your site has | Are removed, and come back if you cancel |

These must be sorted out first: cables, a stack, a device bay, a tile on a floor plan, a marker on the site map, virtual machines on it, a type that only your site has. A part must be out of its device.

### Change it on the way {#changes-on-the-way}

**Edit** changes the date, carrier, tracking and message. A new date tells the other site again. A device that you move or delete by hand is taken out of the delivery.

## Confirm what came {#confirming}

1. Open the delivery and press **Confirm delivery**.
2. Fill in serial numbers and asset tags. ++enter++ goes to the next field, for a barcode scanner.
3. Choose **Delivered**, **Missing** or **Damaged** for each row.
4. Pick the status and save.

What is missing or damaged stays open, and you can confirm it later. The sender is told. **Received** on the Equipment tab does the same.

## Cancel or decline {#cancel-and-decline}

The sender can press **Cancel delivery** until something is confirmed. The other site can press **Decline** and give a reason. Everything goes back as it was: site, status, tags, and the place in the rack if it is still free. A place on a DIN rail isn't
put back.

## Who is told {#who-is-told}

| Who | When |
|---|---|
| Users with a role for only that site, such as [local IT](permissions.md#site-roles-local-it-in-one-click) | Sent, new date, cancelled, late |
| The site's own list and mailbox, on its **Overview** under **Deliveries** | The same |
| Those under **Also tell** | The same |
| The sender | Declined, confirmed, late |

They get a notification, a card in the corner and an email. Users turn the email off under [**Preferences → Profile → Task emails**](../reference/app-settings.md#prefs-task-emails). A mailbox gets no serial numbers and no link.
{ #the-corner-card }

The delivery's page has **Activity** with all that happened, and whether each email was sent. **Add note** writes a line there.
{ #activity }

## Checks on the way {#monitoring-on-the-way}

A device that is on its way is still checked, and gives alerts. To stop that, tick **Pauses checks** on the planned status that you send with, under **Customize → Statuses**.

## Permissions {#rights}

| To | You need |
|---|---|
| See a delivery | *view* on deliveries at one of the two sites |
| Send | *add* on deliveries at your site, and *change* on each device and part |
| Edit or cancel | *change* on deliveries at the sending site |
| Confirm or decline | *change* on deliveries at the receiving site. To confirm, also on the devices and parts |
| Delete | *delete* on deliveries at the sending site, when it isn't on its way |

An administrator can require permission at the other site too, under **Settings → Sites & people → Deliveries → Every site can send to every other site**.

A site with an open delivery can't be deleted.

Use the API: [Sites and places API](../reference/api/sites.md#deliveries).
