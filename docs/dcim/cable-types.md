---
icon: lucide/spool
---

# Cable types

A cable type is one cable that you buy: its maker, its sizes, and the lengths and colors it is sold in. Pick it when you add a cable, and the medium, color and length are filled in. Find them under **DCIM → Catalog → Cable types**.

A cable doesn't need a type. The list starts empty.

## Add a cable type {#add}

1. Press **Add cable type**.
2. Type a **Name**, such as `Cat6A patch`, and pick the **Medium**.
3. Fill in the **Outer diameter** and the **Minimum bend radius** if you know them. Use the bend radius for an installed cable. Many data sheets also give a larger one, for pulling the cable in.
4. Under **Sold in**, add a row for each part number.
5. Press **Create cable type**.

You need *add* on cable types.

**Add several** makes the rows for you. Type the lengths, such as `0.5 1 2 3 5`, and tick the colors. You get a row for each length in each color. Then copy the column with part numbers from a spreadsheet and paste it into the first row: they fill the rows below too.
{ #add-several }

A row without a length is a cable that you cut yourself.

| Field | |
|---|---|
| **Fibres** | For a fibre cable. A cable takes the number when you pick the type |
| **Profile** | Under **More**. The shape of the cable: round, zip cord or ribbon |
| **Jackets side by side** | How many a ribbon has |
| **Pitch** | From the middle of one jacket to the middle of the next |

## Use it on a cable {#use}

On the cable form, **Cable type** is one search field for everything: `cat6a blue 2` finds the blue Cat6A patch cable of 2 m. You can type the name, maker, part number, medium, color and length, in any order. Press ++enter++ to take the first one. The ones you used last are on top.

It works the same for [many cables at once](cabling.md#cabling-a-run-of-ports).

To give cables that you already have a type, tick them in the list of cables and press **Edit**.

## What a cable takes from its type {#what-a-cable-takes}

| | |
|---|---|
| **Medium** | Always that of the type. Change it on the type, and all its cables change |
| **Outer diameter**, **Minimum bend radius** | Those of the type, unless you fill them in on the cable under **Size** |
| **Color**, **Length**, **Fibres** | Filled in when you pick the type. After that they belong to the cable |

The cable's page says where each size is from, and 3D draws the cable that thick. Without one, Danbyte uses the size of the 3D model of the cord, and else the [usual diameter for its medium](../architecture/racks.md). A bend radius that nobody filled in is shown as empty.

## Delete a cable type {#delete}

A type that cables use can't be deleted. The message says how many there are. Open its **Cables** tab, tick them, and give them another type first.

With [site separation](../access/site-separation.md) on, a site can have [its own cable types](../access/local-catalogs.md). The form offers only those that one of the two ends may use.

Use the API: [Cables and interfaces API](../reference/api/cabling.md#cable-types).
