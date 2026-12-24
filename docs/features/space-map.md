---
icon: lucide/grid-3x3
---

# Space map

The space map draws the room in a prefix: which networks are taken, what they are for, and where a new one fits. Open a prefix and its **Map**
tab.

Each row is one size, such as `/24`, and each box is one network of that size. The row says how many are available.

![The space map of a /18: rows of boxes from /19 to /22, green where a network is available and in the color of the role where there is a prefix](../assets/ipam/space-map.png)

| Box | Meaning |
|---|---|
| Green | Available. A new prefix fits here |
| Filled | A prefix, in the color of its [role](prefix-crud.md#prefix-roles) |
| Empty and grey | Something smaller is in it, so it can't be used as a whole. Zoom in to see the room around it |
| Faded | Not available. Point at it to see why: in use, [reserved](../ipam/address-plan.md#reserved-space), or a prefix you can't view |
| A small number | [Addresses](#stray-ips) that aren't in a smaller prefix |
| An amber line | An [IP range](../ipam/ranges.md#ip-ranges) |

A thin line on top of a box has the color of the role it lies in.

A network in use isn't offered for smaller ones. If a prefix only holds others, give it the status *Container*. To split a network that is in
use, open its own map.

## Add a prefix from the map

1. Click a green box.
2. Choose **New prefix**. The network, site, role and VRF are filled in.
3. Save. You are back on the map, at the same place.

**Register an IP here** adds an address instead.

## Zoom {#zooming}

| To | Do |
|---|---|
| Zoom in | Click a box, and choose **Zoom into** if there is a menu |
| Go back | Click a step in the path above the map, or use the Back button of the browser |
| See the neighbours of a prefix | Press **Zoom out** on its map. The arrow beside it lists the sizes |
| See smaller networks in the same view | Press **Show /25** below the last row |

A view shows eight sizes, for example `/19` to `/26` in a `/18`. The place you are at is in the address of the page, so you can send the link.

## Two ways to draw it {#grid-or-aligned}

- **Grid** shows eight boxes in a line, each with its address.
- **Aligned** puts every box under the network it is a part of. The names of the roles are above the rows, and **Show more names** adds
  the smaller ones.

Your choice is remembered. The keyboard works too: Tab goes to a box, Enter opens it.

## Addresses without a prefix of their own {#stray-ips}

A green box with a number has that many addresses in it. They are in the larger prefix. When you add a prefix there, they move into it, and the
form says so.

An IP range doesn't take space either. The amber line warns you before you put a prefix across a DHCP pool.

## Limits {#limits}

- IPv4 goes down to `/31` and IPv6 to `/128`.
- An IPv6 row steps four bits at a time, such as `/68` and `/72` in a `/64`.
- A row has at most 65,536 networks. For smaller ones, zoom in.
- To draw fewer sizes, set **Space map, IPv4** or **IPv6** under
  [**Preferences → Display → Maps**](../reference/app-settings.md#prefs-site-map).

The same free space is in the [prefix list](../ipam/free-space.md). All blocks of a site are in its [address plan](../ipam/address-plan.md).

How it works inside: [Prefixes and addresses: how it works](../architecture/addresses.md#space-map).
