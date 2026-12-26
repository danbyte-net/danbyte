---
icon: lucide/chart-bar-stacked
---

# Address plan of a site

The address plan shows what a site's networks are split into, what each part is for and where there is room. Open the site, then
**Prefixes → Plan**. **List** beside it has the same prefixes as a table.

## Give a site its networks {#a-sites-address-scope}

The prefixes at a site are its address space. A user with permissions for one site can only add prefixes inside it, or where no other prefix
is.

| Button | What it does |
|---|---|
| **Add address space** | Adds new prefixes |
| **Assign prefix** | Moves an existing prefix to this site |

To take a prefix away from a site, edit it and empty **Site**.

### Add address space {#add-address-space}

1. Press **Add address space**.
2. Type a prefix (`10.20.64.0/18`), or a range (`10.20.64.0 - 10.20.111.255`).
3. Check the prefixes that are shown. A range becomes the fewest prefixes that cover it, here `10.20.64.0/19` and `10.20.96.0/20`.
4. Pick the status, role and VRF for all of them.
5. Press **Create**.

You need *add* on prefixes. If one can't be added, none are. A range can become at most 32 prefixes. No gateway address is added.

## Read the plan {#address-plan}

Each block of the site has a bar and a table. Blocks that lie next to each other are shown together, with their first and last address.

![The address plan of a site: a bar in the colors of IT, OT and Management, and below it a table of the prefixes with their role, use and largest free network](../assets/ipam/address-plan.png)

The bar is drawn to scale. A part with a [role](../features/prefix-crud.md#prefix-roles) has the color of the role, one without is grey, and
free space is empty. Click a part to go to its row.

| Column | Shows |
|---|---|
| **Prefix** | The prefix, two levels deep. With the name of the site if it is at another one |
| **Role** | Its role. **Free** for free space |
| **Used** | How much is split into smaller prefixes. Without any, how many addresses are in use |
| **Largest free** | The largest network that still fits |

With *change* on the prefixes, you can set the role and the description in the table.

### Add a network in the plan

- **Add child** on a prefix: pick a **Size**, and the next free network of that size is filled in.
- **Add** on a free row: the same, in that space.

### Limits

| | At most |
|---|---:|
| Blocks shown | 100, with a link to the others |
| Prefixes in one block | 512 |
| Free parts in one block | 128 |

What is left out is counted below the table. Space that is taken by a prefix you can't view is shown grey, as *In use*.

## Hold space for later {#reserved-space}

Give a prefix the status **Reserved** to keep it for a later extension. It isn't counted as free, and has no **Add child**. Set it to
**Active** when you need it.

!!! warning
    Reserved is only a mark. An import or the API can still add prefixes in it.

It must be the built-in status, which you can rename. A status of your own called *Reserved* has no effect.

## Example: one /18 for IT and OT {#example}

1. Make two prefix roles for all sites, **IT** and **OT**.
2. Assign `10.20.0.0/18` to the site and open **Plan**. It says `/18 free`.
3. Press **Add child**, pick `/19`, set the role **IT** and create it.
4. Press **Add** on the free `10.20.32.0/19`, and set the role **OT**.
5. A new hall is planned. Press **Add address space**, type `10.20.64.0 - 10.20.111.255`, and pick the status **Reserved**.

The site still counts as fully split. When the hall opens, set the two new prefixes to **Active**, and the space is free to use.

The [Sites overview](../features/site-overview.md) shows the same for all sites, and opens the plan of each.

How it works inside: [Prefixes and addresses: how it works](../architecture/addresses.md#address-plan).
