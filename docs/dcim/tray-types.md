---
icon: lucide/columns-3
---

# Tray types

A tray type is a ready-made cable tray: its level, size and lanes. Pick it when you draw a tray, and the tray gets all of them. Find them under **DCIM → Catalog → Tray types**.

A tray doesn't need a type. The list starts empty.

## Add a tray type {#add}

1. Press **Add tray type**.
2. Type a **Name**, such as `Overhead basket 300`, and set the **Level**, **Width** and **Side height**.
3. Under **Lanes**, press **Add lanes**. It is the same [lane editor](../features/floor-plans/cables.md#tray-lanes) as on a floor plan, without the cables.
4. Press **Create tray type**.

You need *add* on tray types.

A tray that is already drawn can be the start of a type: open its **Lanes** and choose **Start from → Save as tray type…**.

What you leave empty, such as the color or the width, stays as it is on the tray.

## The default {#default}

Tick **Default for new trays**, and each new tray gets the type. Somebody who draws a tray can still pick another type or none.

A type with a **Site** can be picked on the floor plans of that site only. When a site has a default of its own, its new trays get that one and not the default of all sites.

There is one default for all sites, and one for each site. When you make another type the default, it takes over.

## Use it on a tray {#use}

- **A new tray**: pick the **Type** when you name it.
- **One tray**: pick the **Type** in the tray's panel on the floor plan, or under **Edit** on its page.
- **Many trays**: tick them under **DCIM → Connections → Cable trays** and press **Edit**.

The lanes belong to [the whole run](../features/floor-plans/cables.md#tray-lanes) of the tray. A run that has lanes keeps them, unless you tick **Replace the lanes of its run too**.

## Change a tray type {#change}

Trays keep what they have when you change their type. After you save, Danbyte lists the trays that differ:

1. Look at **Changes**: what the tray would get.
2. Tick the trays to change. Trays with something in **Changed by hand** aren't ticked.
3. Press **Change N trays**.

To see the list again, choose **More → Use on its trays…** on the page of the type. You need *change* on the trays.

## Delete a tray type {#delete}

The trays keep their size and lanes, and have no type after that.

With [site separation](../access/site-separation.md) on, a site can have [its own tray types](../access/local-catalogs.md).

Use the API: [Floor plans API](../reference/api/floor-plans.md#tray-types).
