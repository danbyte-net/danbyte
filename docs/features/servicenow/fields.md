---
icon: lucide/text-cursor-input
---

# ServiceNow: custom fields, tags and stock

Choices in the [import setup](../servicenow.md#importing-devices-and-sites) that not everybody needs.

## Columns to custom fields {#custom-fields}

On the step **Fields**, tick the columns you want. Danbyte suggests your own (`u_…`) and common ones, such as environment and owner. **Show all** has the rest.

| Choose | |
|---|---|
| **Custom field** | One you have, **New field**, or **Tag** |
| **Type** | For a new field. Danbyte suggests one |
| **When both differ** | As for other [fields](../servicenow.md#who-is-right) |

New fields are made when you save. If you untick a column later, its field and values stay. A value that doesn't fit is left out, with a note on the record. A choice that is missing is suggested the next time you open the step.

It needs the right to add custom fields in the whole tenant.

## Columns to tags {#tags}

With **Tag**, each device gets a tag with the value. With the prefix `Category: `, the value *Hardware* gives *Category: Hardware*. When the value changes, the tag does too. Tags you added yourself stay.

New tags are for the whole tenant, so somebody whose rights are limited to sites can't make them. The device then gets only those that exist.

## What is ordered and in stock {#hardware-assets}

Turn on **Planned and stock equipment** on the step **Equipment**.

| State in ServiceNow | In Danbyte |
|---|---|
| **On order** | A planned device at its site, with order number and delivery date |
| **In stock** | An item in [stock](../../dcim/stock.md) at its site |
| **In use** | It is linked to its device |
| Others | Nothing. The run lists them |

The [overview of sites](../site-overview.md) then shows what is coming and what is in stock. When it arrives or is installed, the review suggests the new status. Taking something out of stock always waits for you.

A planned device needs a device status marked [Planned](../catalogs-and-settings.md#statuses).
