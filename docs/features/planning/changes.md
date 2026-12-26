---
icon: lucide/calendar-check
---

# Planned changes

A planned change is an edit that you prepare now and apply later. Nothing changes until someone applies it.

!!! note
    Applying changes Danbyte, not the device. Danbyte never applies a change by itself.

For many changes that belong together, use a [change set](../change-sets.md).

## Plan a change {#planned-changes}

1. Open the object and choose **More → Plan a change**. Its form opens.
2. Change what you want, such as the rack and the status, and save.
3. Give it a **Title**, a **Date** and who is **Responsible**. All are optional.
4. Pick a **Task** if it belongs to one.

The object now has a mark in its header and in every list, that says what is planned and when. A planned move shows as an outline in the new place
of the rack.

New equipment doesn't need a planned change. Add the device with a [status that is planned](../catalogs-and-settings.md#statuses).

### What can't be planned

| | |
|---|---|
| Cables | Propose a [link](#links-between-sites) to another site, or use a change set |
| Users, groups and permissions | Changed directly |
| Passwords and keys | Left out of the plan. Set them on the object |
| Tags | |

## Apply it

1. Open the object's **Planning** tab, or the list under **Organization → Planning**.
2. Press **Apply** on the change. Or tick several and press **Apply** above the list. You then see for each one whether it is ready.

It does what saving the form does. The change log and the journal of the object say where the change came from.

| You see | Do this |
|---|---|
| Someone changed the same field meanwhile | Look at the value now, and press **Apply** again to overwrite it |
| A [compliance rule](../compliance.md#before-saving) would fail | **Apply anyway**, or correct the plan |
| A rule stops it | Someone with *override_block* on compliance rules can go on, with a reason |

**Cancel** puts a change aside. Deleting a task asks if you want to keep its changes.

## A cable to another site {#links-between-sites}

With permissions for your own site only, you can't add a cable that ends at another one. You propose it, and the other site accepts.

1. Press **Add cable** on the **Cables** list, or **Connect cable** on a port. If you may not add cables at all, the list has **Propose link**.
2. Pick the ports. When one is at a site you can't change, the button at the bottom becomes **Propose link**. Press it.
3. The local IT of the other site is told, and finds it under **Organization → Planning**. They press **Accept**, or **Reject** with a reason.

You can **Withdraw** it as long as it waits. Nobody can accept their own proposal, unless they can change both sites.

## Permissions {#permissions}

| To | You need |
|---|---|
| Plan a change | *add* on planned changes, and *view* on the object |
| Apply a change | *change* on planned changes, and *change* on the object |
| Apply a new object | *change* on planned changes, and *add* on that kind of object |
| Apply a planned blueprint | *change* on planned changes, and what [deploying](../blueprints.md#permissions) needs |
| Cancel, delete | *change* or *delete* on planned changes |
| Propose a link | *change* on the ports at your end, and *add* on planned changes |
| Accept or reject a link | *change* on the ports at the other end, and *change* on planned changes |

With permissions for some sites, this counts for the objects at those sites. **Read-only** can't plan.
