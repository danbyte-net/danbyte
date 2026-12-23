---
icon: lucide/search
---

# Free space

The prefix list can show the free networks between your prefixes, find one of the size you need, and place many at once.

## Show the free networks {#free-space-in-the-list}

1. Open **IPAM → Prefixes** and tick **Show free space** in the filters.
2. Below each container and each split prefix, the free networks are now listed with a **Free** mark.
3. Press **Create** on one. The form has the network, the VRF, the site and the role filled in.
4. Pick a smaller **Size** if you don't need all of it.

![The prefix list with free networks between the prefixes, each with a Free mark and a Create button](../assets/ipam/free-space.png)

Each prefix shows its first 8 free networks, and **+ N more free** shows the others. Free rows aren't counted, selected or exported. The view
is in the address of the page, so a link or a [saved view](../features/saved-views.md) keeps it.

## Find a network of one size {#find-a-size}

| Field | What it does |
|---|---|
| **Free size** | Shows only free networks of this size, such as `/29` |
| **Next available** | Shows only the first one |
| **Scope** | Looks only inside this network, such as `10.20.0.0/19` |

The other filters, such as VRF and site, also decide where it looks.

## Place many at once {#plan-subnets}

1. Open a container or a split prefix and choose **More → Plan subnets…**. The button is also above the list while it shows the free space
   of one prefix.
2. Add a row for each size, for example 2 of `/24` and 5 of `/29`. Write `servers-{n}` as the description to number them.
3. Tick **Keep together** to get the networks of a row side by side.
4. Pick the **Order**, and a **Scope** if they must be in one part.
5. Press **Preview**.
6. Press **Create all**.

![The Plan subnets dialog with a preview of three /24 networks that all fit](../assets/ipam/plan-subnets.png)

| Setting | What it does |
|---|---|
| **Lowest address first** | Fills from the start of the prefix |
| **Best fit** | Uses the smallest gaps first, so that large ones stay whole |
| **Leave room to grow** | Keeps the next network of the same size free after each one |

If one doesn't fit, the preview says why and nothing can be created. If someone took the space after your preview, Danbyte asks for a new one.
At most 1,024 networks at once.

To move existing networks, see [Renumber a prefix](renumber.md).

## What counts as free {#who-sees-what}

- Only prefixes take space. Single addresses and IP ranges don't: they move into the prefix you add.
- A prefix you can't view takes its space too. It isn't offered to you, and isn't named.
- IPv6 is offered in whole `/64`s, unless the prefix itself is smaller.
- Space in a prefix that is in use is not offered, unless it is a container or already has smaller prefixes.

You need *add* on prefixes. With permissions for some sites, you can only add inside the space of those sites. A shared prefix then has no
**Create**.

How it works inside: [Prefixes and addresses: how it works](../architecture/addresses.md#free-space).
