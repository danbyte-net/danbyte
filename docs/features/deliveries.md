---
icon: lucide/truck
---

# Deliveries

A delivery moves devices and stock parts from one site of the tenant to
another. The sending site picks a site and presses **Send**; the equipment
shows as arriving at the destination, the destination's local IT is told, and
they confirm what came. Any site may send to any other: head office to a
branch, a branch back to head office, or one branch to the next.

Deliveries live under **Organization → Work → Deliveries**. Open ones are
also on the [Planned](planning.md#planned) list (late first), on the planning
calendar on their expected day, and on the Planning tab of the sites they
travel between and of the devices and parts in them.

## Sending

**Send to site** is on:

- a device's page, under **More**;
- the **Devices** list, for the ticked rows;
- **Inventory → Stock**, for ticked parts in stock;
- a site's [Equipment tab](../models/site.md#the-equipment-tab), for ticked rows
  not already on their way;
- the **Add device** form, as *Send to another site*: the dialog opens once the
  device is made. It shows only when another site can be picked.

The dialog asks for the site, and optionally **Expected on**, carrier,
tracking and a message. Once a site is picked it shows what will happen to each
row, who will be told, and whether checks keep running on the way. **Send** is
held while anything is in the way. Nothing moves until every row can go, and
then all of them go at once.

All rows must be at one site. A device or part is in at most one open delivery.

### What sending does

Each row moves to the destination. **Status on the way** is a
[planned status](catalogs-and-settings.md#statuses), so the row counts as
arriving there, or **Keep its status**: an active device stays active and the
delivery alone says it is on its way. Picked for you: the only planned status,
else the only one that also pauses checks (the built-in **On the way**), else
**Keep its status**.

Device tables show a truck beside the name of a device on its way; hover it
for where it goes, press it for the delivery.
A device on its way can't be sent again: its menu offers **Open delivery**
instead, where the date, carrier and tracking can be changed, and the Send
dialog names any device already on its way and keeps Send off.

| On the row | What happens |
|---|---|
| Rack, cabinet, DIN rail, location | Left behind, and named in the preview. |
| IP addresses | Kept, and counted in the preview. |
| VLANs of the old site on its ports | Kept, and named in the preview. |
| Role | Kept: roles belong to the whole tenant. |
| Tags and custom fields local to another site | Dropped, named in the preview, and put back if the delivery is cancelled. |
| Device type or module type local to another site | In the way: pick a shared type, or make it shared. |

These are in the way and must be sorted first: cables, a stack, a device bay
(in one or holding one), a floor plan tile, a site map marker, virtual machines,
a cooling source it feeds, a cluster at another site. For a part: fitted in a
device or a port, part of another part, or holding parts not in the delivery.

Where [site separation](../access/site-separation.md) is off, nothing is local
to a site and only the first group applies.

### Changes on the way

**Edit** on the delivery changes the date, carrier, tracking and message. A new
date moves **Expected on** on every row still on its way and tells the
destination again.

Changes made by hand are followed:

- Moving a row to another site takes it out of the delivery.
- Giving a row a status that is not planned, at the destination, counts as
  delivered. So does **Received** on the Equipment tab.
- Deleting a device or part takes it out of the delivery.
- A site with an open delivery cannot be deleted. Once closed, a delivery keeps
  the site's name.

A delivery with nothing left on its way closes: *Delivered* if anything
arrived, *Cancelled* if nothing did.

## Confirming

**Confirm delivery** on the delivery opens a grid of the rows still open, like
**Received** on the Equipment tab: serial number, asset tag, a note, and per row
**Delivered**, **Missing** or **Damaged**. Enter goes to the next box, so a
barcode scanner can fill it.

Delivered rows get a status that is not planned, at the destination, with the
same checks as **Received**: a serial number or asset tag entered twice, or
already in use, is named on its row and nothing is saved. Missing and damaged
rows stay open and can be confirmed later. A row sent with its own status keeps
it, with its serial number and asset tag. Once every row is delivered the
delivery is *Delivered*; until then it is *Partly delivered*.

## Activity

The delivery's page lists its devices and parts, and under them **Activity**: what
happened, latest first, with who did it and what they wrote.

| Line | Says |
|---|---|
| Made, Sent | From where to where, and how much. |
| Changed | The date, carrier, tracking, message or responsible person, before and after; rows added or taken out while it was being prepared. |
| Told | Who got the bell, and what became of the email: sent, failed, or not sent because there is no address, they turned it off in their preferences, or no mail server is set up. |
| Confirmed | What was received, missing or damaged, with the note on each row, and whether the delivery is complete. |
| Taken out | A row moved elsewhere, fitted in a device or deleted by hand. |
| Declined, Cancelled | The reason, and what went back. |
| Overdue | Once, when both sides are told. |
| Note | What somebody wrote with **Add note**. You can edit and delete your own. |

Several of one kind within ten minutes are one line, which opens for each device
or person. *Email sent* means the mail server took it; whether it reached the
person is not known here.

People at both sites see the activity. Devices and parts you may not view are
counted, not named; people follow [whose names people see](../access/local-it.md#whose-names-they-see).
An email address shows only to people who may view users, and the address of the
shared mailbox to people who may view the site.

A delivery from before 0.22.0-dev2 shows what was stored at the time: when it was
made, sent, edited, confirmed and closed, and who was told. Whether emails went
out was not kept, so nothing is said of it.

The list of deliveries can show **Last activity**; turn it on under **Columns**.

## Cancel and decline

**Cancel delivery** is for the sender, while nothing has been confirmed.
**Decline** is for the destination, with a reason. Both put each open row back:
its site, status, expected date, tags and custom fields, as they were before
sending. A row changed by hand since then keeps the change, and the dialog says
which. A rack place is put back only when it is still free; a DIN rail place is
not put back.

A declined delivery shows as *Declined*, with who declined it and why.

## Who is told

| Who | When |
|---|---|
| The destination's local IT | Sent, new date, cancelled, late. |
| The site's own list | The same. |
| Whom the sender picks under **Also tell** | The same. |
| The sender | Declined, the result of confirming, late. |

**Local IT** is everybody who may change devices at the site through a grant
limited to that site, such as the [site editor role](permissions.md#site-roles-local-it-in-one-click).
A grant for the whole tenant does not count. The site's own list is set on the
site's Overview, in the **Deliveries** card: people, groups and a shared
mailbox. The card also says how many are told. Editing it needs change on the
site.

**Also tell**, in the Send to site dialog, adds people and groups for this
delivery, say *Network admins*: their mail reads "Anna Berg sent 3 devices
your way". The list has a **People** and a **Groups** tab; ticks on both are
added together, and people show with their [avatar](permissions.md#avatars). It offers whoever may see deliveries at the destination, so nobody
gets a link they can't open; give someone access to the site and they are
offered. The API lists them at `GET /api/deliveries/recipients/?site=` and
takes `tell_user_ids` and `tell_group_ids` on send.

When nobody would be told, the Send dialog says so.

Everybody told gets the [bell](planning.md#personal-emails-the-bell-mentions),
and a mail unless *Deliveries* is off under [**Preferences → Profile → Task emails**](../reference/app-settings.md#prefs-task-emails). Nobody
is told about a delivery they may not view. The shared mailbox gets the facts
only: sites, contents, date and carrier, with no serial numbers, tracking or
link.

When something is damaged or missing, the sender's mail says how many in its
subject and lists the items by name, to people who may view them.

A delivery past its date is told once, to both sides, and then listed in the
daily *Your work* mail until it arrives.

### The corner card

People told about a delivery see a card in the corner: one card for all of
them, never one per delivery. It stays until it is opened or closed, and the
server remembers which, so it does not come back on another browser.

## Monitoring on the way

A planned status may also **Pause checks**: devices in it are not checked and
raise no alerts until they arrive. It is off for every existing status. Tick it
under **Statuses**, where a status is marked **Planned**. When the status used
for sending does not pause checks, the Send dialog says that checks keep
running.

## Rights

| To | Needs |
|---|---|
| See a delivery | View on deliveries at the sending or the receiving site. |
| Send | Add on deliveries at the sending site, and change on every row there. |
| Cancel, edit | Change on deliveries at the sending site. |
| Confirm, decline | Change on deliveries at the destination. Confirming needs change on each row there. |
| Delete | Delete on deliveries at the sending site; never while on its way. |

No rights are needed at the destination to send there. This is the one way a
device or part leaves the sender's own sites. With **Settings → Sites & people →
Deliveries → Every site can send to every other site** off, sending also needs change on devices at the
destination.

The site roles include deliveries: existing site editors can send and confirm
after the upgrade without being set up again. Rows somebody may not view are
counted on the delivery, not named. API tokens have the same rights as their
owner.

## API

| Endpoint | What it does |
|---|---|
| `GET /api/deliveries/` | The list. `?state=`, `?open=true`, `?site=`, `?device=`, `?part=`, `?responsible=` (a user id or `me`), `?search=`. |
| `GET /api/deliveries/{id}/` | One delivery, with `items` and `hidden` (rows the reader may not view). |
| `GET /api/deliveries/{id}/activity/` | What happened, latest first: `kind`, `at`, `by`, `text`, `comment`, `rows` with `hidden`, `changes`, `told` (`name`, `bell`, `mail`) and `note` for a journal note. |
| `PATCH /api/deliveries/{id}/` | `expected_on`, `carrier`, `tracking`, `note`, `responsible_id`. |
| `DELETE /api/deliveries/{id}/` | One being prepared, or closed. |
| `POST /api/deliveries/send/` | `destination_id`, `devices`, `parts`, and optionally `status_id` (or `keep_status: true`), `expected_on`, `carrier`, `tracking`, `note`, `responsible_id`. `dry_run: true` answers the preview only; `prepare: true` saves it unsent. `supplier` instead of a sending site records a delivery from outside: its rows are already planned at the destination. |
| `POST /api/deliveries/{id}/send/` | Sends one being prepared. |
| `POST /api/deliveries/{id}/cancel/` | `reason`. `dry_run: true` lists what would stay as it is. |
| `POST /api/deliveries/{id}/decline/` | `reason`. Also takes `dry_run`. |
| `POST /api/deliveries/{id}/confirm/` | `rows` (`id`, `kind`, `outcome`: `delivered`, `missing` or `damaged`, `serial_number`, `asset_tag`, `note`), `status_id`, `part_status_id`. |
| `GET /api/deliveries/destinations/` | The sites one may send to. |
| `GET /api/deliveries/card/`, `POST /api/deliveries/card/close/` | The corner card. |
| `GET`/`PUT /api/deliveries/contacts/{site id}/` | A site's own list: `users`, `groups`, `mailbox`. |

A preview or send answers `rows` (`blocked`, `notes`), `blocked`, `from`, `to`,
`status`, `told` (`people`, `mailbox`) and `checks_keep_running`. A refused
send answers 400 with the same body. Deliveries have numbers, notes and a
[change log](change-log.md), and every device and part moved has its own entry.
