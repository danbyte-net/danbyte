---
icon: lucide/battery-charging
---

# UPS and batteries

See how much a UPS carries, how long its batteries last, and when to replace them.

The card **UPS** on the device's page has:

| | |
|---|---|
| **Rated** | What it can deliver with the power modules that are fitted |
| **Load** | The allocated draw of everything that gets its power from it |
| **One module lost** | What is left if one power module fails. Red when that is less than the load |
| **Batteries** | How many battery strings are complete, and their energy |
| **Runtime** | How long the batteries last at this load, and at full load |
| **Replace batteries by** | The first date a battery is due |

## Set up the type {#type}

Edit the device type. In the **UPS** card, set **Kind** to *UPS* and fill in what the data sheet says.

- **Built-in battery** is for a battery that is part of the unit. For batteries you can replace, use modules.
- **Runtime** is the table from the data sheet. Press **Add runtime table**, enter the minutes for each load, and add a column for each number of battery strings. Danbyte only shows a runtime when the table has a column for the strings you have.

A type from a [model pack](model-packs.md) can have this filled in.

## Power modules and batteries {#modules}

1. Make a module type for each: **Kind** is *Power module* or *Battery module*. A battery has its energy and its life in years.
2. Add module bays to the device type.
3. If several batteries work together as one string, give their bays the same **Group**, such as `String 1`. The string counts when all its bays have a battery. A bay without a group is a string of its own.
4. On the device, open **Modules** and install them.

Enter **Installed** when you install a battery. **Replace by** is then worked out from the life of its type. You can also enter your own date. Everything with a date is in the [Lifecycle list](../features/lifecycle-overview.md), under the source **Module**.

## Battery cabinets {#cabinets}

Make a device for each cabinet, with a type that has **Kind** *Battery cabinet*. Give the cabinet and the UPS a power port of the type *DC terminal*, and connect them with a cable. Cabinets may be connected one behind the other. Their strings count with those of the UPS.

## What counts as load {#load}

Danbyte follows the cables from the outlets of the UPS, through PDUs, to each power port. It adds up the **Allocated draw** of those ports.

If the UPS feeds a power panel, edit the panel and choose the UPS under **Supplied from UPS**. What hangs on the feeds of that panel then counts too.

The (i) beside the load says how many power ports have no allocated draw, and how many feeds have no cable.

The figures come from what you have recorded. Danbyte doesn't measure the load or the batteries.

Use the API: [Device catalog API](../reference/api/device-catalog.md#ups).
