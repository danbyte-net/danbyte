---
icon: lucide/network
---

# Prefixes

A prefix is an IP network, such as `10.0.10.0/24`. It holds addresses and smaller prefixes, and belongs to a VRF and usually to a site.
Find them under **IPAM → Prefixes**.

| To | See |
|---|---|
| Add addresses to a prefix | [IP addresses](../ipam/ip-addresses.md) |
| Find a free network, or place many at once | [Free space](../ipam/free-space.md) |
| See a prefix as a map | [Space map](space-map.md) |
| Plan the networks of a site | [Address plan of a site](../ipam/address-plan.md) |
| Move a network to new numbers | [Renumber a prefix](../ipam/renumber.md) |
| Import a list | [Import & export](import-export.md) |
| Use the API | [Prefixes API](../reference/api/prefixes.md) |

## Add a prefix {#add-a-prefix}

1. Open **IPAM → Prefixes** and press **Add prefix**.
2. Type the network under **Prefix (CIDR)**, for example `10.0.10.0/24`.
3. Pick the **VRF**. Without one, the prefix is in the **Global** table.
4. Pick the **Site**, and fill in what else you know.
5. Press **Create prefix**, or **Save and add another**.

You need *add* on prefixes.

For a network inside another one, open the larger prefix and choose **More → Add child prefix**. The site, the VRF and the role are then
filled in. The same happens when you start from a free row or from the space map. You can change them before you save.

| Field | Worth knowing |
|---|---|
| **Status** | *Container* is for a prefix that only holds other prefixes. *Reserved* holds space [for later](../ipam/address-plan.md#reserved-space) |
| **Role** | What the network is for, see [Prefix roles](#prefix-roles) |
| **VLAN** | The VLAN that carries it |
| **Gateway** | Leave it empty, and Danbyte can [create it](#gateway) |
| **Location** | A part of the site, such as a building |
| **Assign IPs in this range to the site** | New addresses in the prefix get its site |
| **Allocate only from ranges** | Only the IP ranges inside the prefix are free to use. For a part of a provider's network. See [IP ranges](../ipam/ranges.md#ip-ranges) |

Each VRF can hold the same prefix once. A network between two sites, such as a tunnel or a WAN link, gets no site. It can then be picked
from both.

!!! note "Addresses move into the new prefix"
    Addresses that are already in Danbyte and fit in the new prefix move into it. They keep their status, name and device. Addresses in a
    smaller prefix stay there.

## The gateway address {#gateway}

When you save a new prefix without a gateway, Danbyte adds the address for you, with the gateway role. The site decides which one, in
**Gateway policy** on its form:

| Gateway policy | In `10.0.10.0/24` |
|---|---|
| **First usable address** (the default) | `10.0.10.1` |
| **Last usable address** | `10.0.10.254` |
| **No automatic gateway** | None |

If the address exists already, it gets the gateway role.

No gateway is added when:

- the prefix has no site, or is IPv6
- its status is *Container*
- you filled in a gateway
- **Automatic gateway** is off on the prefix. Turn it off for loopbacks and point-to-point links
- the prefix allocates only from its ranges, and the address is outside them

This happens only when the prefix is created. Turning **Automatic gateway** off later doesn't remove a gateway. To change the gateway of a
prefix, edit its **Gateway** field.

Which role counts as the gateway role is set under **IPAM → IP roles**. See [Statuses & roles](catalogs-and-settings.md).

## The list {#the-list}

The list shows each VRF as a group, with smaller prefixes indented under the larger ones. **Global** comes first.

![The prefix list: nine prefixes of the Global table, the smaller ones indented under the larger ones, with status and role in color](../assets/ipam/prefix-list.png)

| To | Do |
|---|---|
| Rank all prefixes, for example by utilization | Click a column. The list is then flat |
| Group by site instead of VRF | **Group by → Site** in the filters. Only while the working site is **All sites** |
| Open one part of the network | Switch the left side from **Filters** to **Tree** |
| See free networks between the prefixes | Tick **Show free space**, see [Free space](../ipam/free-space.md) |

A filter shows only the prefixes that match. When the larger prefix doesn't match, the smaller ones move to the top level. The tree is
drawn for one page of the list, so a page can start in the middle of a network.

### Browse by tree {#browse-by-tree}

1. Choose **Tree** above the filters, then **Global** or a VRF.
2. Open a prefix with its arrow. The number is how many prefixes are directly in it.
3. Click a prefix. The list then shows it and everything in it.

Under **Filter prefixes**, type the start of a network (`10.1`) or an address (`10.1.2.7`). An address finds the smallest prefix that holds
it. The ✕ on **Within 10.1.0.0/16** above the list goes back to all prefixes.

The tree is also beside the **IP addresses** list, the **Prefixes** and **IPs** tabs of a VRF, and the **IPs** and **Child prefixes** tabs
of a prefix. On a prefix, clicking another one opens its page.

With the keyboard: the arrow keys move, open and close, and ++enter++ selects.

## Prefix roles {#prefix-roles}

A role says what a network is for, such as IT, OT or Management. A prefix has one role or none. Its color is used in the lists, on the space
map and in the address plan. Danbyte comes without roles.

Add them under **IPAM → Prefix roles**. A role is for all sites or [for one site](../access/site-separation.md#local-vs-global-catalog-entries).

A prefix can have a role for all sites, or one of its own site. Danbyte refuses to move a prefix to another site while it has a role of the
old one. The same goes for its location.

## The prefix's page

| Tab | What it has |
|---|---|
| **Overview** | Facts, usable addresses, the next free ones and use |
| **IPs** | The [addresses](../ipam/ip-addresses.md) in it |
| **Child prefixes** | The prefixes in it |
| **Map** | The [space map](space-map.md) |
| **Monitoring** | [Checks and discovery](monitoring.md) for the whole prefix |
| **DNS**, **Static routes**, **Flows** | What uses the network |
| **Records** | Documents, journal and change log |

## Edit or delete

**Edit** opens the form. A new network must still hold every address and range in the prefix. If it doesn't, Danbyte names them and refuses.

**Delete** first says what happens to the addresses in it:

- They move to the next larger prefix that holds them, and keep their device and interface.
- Addresses that no other prefix holds are deleted.

!!! warning
    Deleting a prefix that has no larger one above it deletes its addresses too.

Smaller prefixes stay.

### Many at once

Tick prefixes in the list. The bar at the bottom has **Check now**, **Auto-discover**, **Discover now**, **Edit**, **Export** and **Delete**.
More than 1,000 are deleted 1,000 at a time.

How it works inside: [Prefixes and addresses: how it works](../architecture/addresses.md).
