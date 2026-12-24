---
icon: lucide/grid-3x3
---

# Space map

The **Map** tab on a prefix's detail page lays out the address space *inside*
that prefix: which prefixes are there, what each is for, and where there is
room for a new one.

## What it shows

For each subnet size that fits inside the prefix, the map draws one chip per
aligned subnet at that size. The same rule holds everywhere, with or without
prefix roles:

- **Green** - available. You can make a prefix here, in free space or in an
  empty part of a container or a prefix that is already split.
- **Filled, with an edge** - a prefix, in its
  [role's](prefix-crud.md#prefix-roles) colour, or grey without one, with its
  role or description where that fits. Each prefix is drawn like this once, in
  the row of its own size.
- **Empty and grey** - overlaps a prefix. Something smaller sits in the block,
  shown faintly where it is, so the block can't be made as a whole. Zoom in for
  the room around it.
- **Faded** - unavailable; point at it for the reason. *In use by
  10.20.136.0/24*: that prefix is a subnet in use, neither a container nor
  split into smaller ones, so its space is not offered - the same rule as the
  [free rows in the list](prefix-crud.md#free-space-in-the-list). *Reserved*:
  [held for later](prefix-crud.md#reserved-space). *Unavailable*: a prefix you
  may not view.

To split a subnet that is in use, open its own map or zoom into it. There its
space is available. A prefix that only holds others should have the *Container*
status; its space is available everywhere.

A small number marks [stray IPs](#stray-ips), an amber line an
[IP range](#ip-ranges). The legend lists only what is on the map in front of
you.

The faint parts are never drawn larger than they are: prefixes at most a pixel apart
are drawn as one stretch, fainter when there are gaps in it, and when a block
holds many small ones scattered across it (more than 16 separate runs), each
sixteenth of the block that holds any gets one thin bar, as wide as what it
holds and placed where it sits.

Each row is one subnet size with one count, for example
`/24  63 of 64 available`.

Point at a chip for its details. The prefix it sits in is outlined at the same
time, so you never have to work out which block holds a subnet. The keyboard
does the same: Tab to a chip.

## Roles on the map

A thin line runs along the top of everything in a prefix: in the colour of its
[prefix role](prefix-crud.md#prefix-roles), grey without one. So an available
`/24` in IT still shows whose space it is. The most specific role counts.

- **Aligned** names the main roles above the rows - IT, OT, Lab - each once,
  with its description and CIDR. **Show more names** adds the prefixes inside
  them and those without a role; one inside another sits on a line below. With
  more than 24 prefixes on the map only the outermost are named. Small
  neighbours with the same role can share one name (*OT 7 prefixes*); point at
  it for the list. Your choice is kept.
- **Grid** writes a prefix's role and description over its address. For the
  space inside, it names the role on the first chip of its block in each row.

The roles on screen follow the legend. Without roles the map works the same,
in grey.

Only prefixes you may view are named. The 256 largest prefixes with a role are
listed above the rows, with a count of the rest; a smaller one still shows its
colour.

The API sends the `roles` on the map by id, and `labels` on
`GET /api/prefixes/<id>/space-map/`: the named prefixes by id with their
`cidr`, `role` id, `description`, `prefixes` and `empty`. A cell has `role`,
`label`, `taken`, `room`, `closed` (`reserved` or `hidden`), `name`,
`inner_spans` and `role_spans`; a row has `available_count`, and a deep row also
`filled` and `role_runs`.
`reserved` says the block on screen is in
[reserved space](prefix-crud.md#reserved-space), where the map offers no new
prefix.

A site's whole address space, blocks in several places included, is in its
[address plan](prefix-crud.md#address-plan).

## Clicking a chip

A chip with one thing to do does it on click; a chip with several opens a
menu.

| Chip | Click |
|---|---|
| Available | Menu: **New prefix …**, **Register an IP here**, **Open …** (the prefix it is in, if any) and **Zoom into …**. |
| A prefix | Menu: **Open …** and **Zoom into …** (its own space). |
| Overlaps a prefix | **Zooms in**. Inside a prefix, a menu with **Open …** and **Zoom into …**. |
| In use, or reserved | The same as available, without **New prefix …**. |

Blocks too small to split further (IPv4 `/31`, IPv6 `/128`) have no
**Zoom into …**.

**New prefix …** opens the new-prefix form with that block pre-filled
and the site, role and VRF of the smallest prefix containing it, so you
only confirm and save. Saving (or cancelling) brings you back to the map, zoomed
where you were, with the new prefix drawn - so the next block is one click away.
**Register an IP here** does the same.

The two create actions only show when you may add prefixes or IPs. Without
either, a free block has just **Zoom into …**, so a click zooms straight in.
**New prefix …** also hides when your access is limited to some
sites and the prefix is shared or another site's space (see
[Prefixes](prefix-crud.md#who-sees-what)).

## Really available

A block outside every prefix is drawn available by the same rule as the prefix list's free rows, Next
available, allocate and the planner: every prefix in the VRF takes space,
including ones you may not view. A block taken by a prefix you can't see is
drawn as *Unavailable*, never named or linked. So a green chip outside every
prefix is a block the list offers too, and a create there is not refused for overlapping hidden space.

## Zooming

Zooming re-roots the map at a block. A breadcrumb above the grid shows the path
from the prefix down to the block on screen; click any step to go back to it,
or the zoom-out button to go up one level.

The zoom path is part of the page address
(`?tab=map&zoom=10.196.224.0/19,10.196.238.128/26`), and every zoom is a step
in the browser history. The browser's Back button zooms out again; Back from a
prefix you opened off the map, or from the create form, lands on the same
zoomed view; and a reload or a shared link opens it directly.

When the block on screen is, or sits inside, an existing child prefix, the
breadcrumb links to it (`in 10.196.200.0/24`). Free blocks there belong to that
prefix: **Register an IP here** parents the new IP under it, not under the
prefix the map started from.

Zooming is also how you get past the eight-bit limit below. A `/18` draws its
`/19`-`/26` rows; zoom into a `/26` and the map carries on to `/31`.

### Zooming out of a prefix

A prefix inside a larger one (its masters, shown under its name) can also zoom
**out** on its own Map tab, to see what sits around it. The breadcrumb then
starts at the outermost master (`10.196.192.0/18 › 10.196.238.0/24 ›
10.196.238.128/28`):

- **Zoom out** steps one bit at a time - the `/28` to its `/27`, then the
  `/26` - drawing its neighbours around it.
- The **▾** beside it lists every size from the outermost master down to the
  prefix, to jump several bits at once; *this prefix* goes back.
- A master on the breadcrumb zooms straight out to it.

The prefix is outlined wherever the map draws it, and each block holding it
gets a dashed outline to follow down; picking the prefix's own chip (**Back
to …**) returns to it. The view is part of the page address (`?out=…`), like
the zoom path.

Everything on the map works from the keyboard: Tab to a chip, Enter to click it
(or open its menu), arrow keys inside the menu. After a zoom, focus stays in the
map.

## Grid or aligned

**Grid** draws up to eight chips a line, each labelled. **Aligned** draws each
row on one line, so every chip sits under the block it splits - a `/22` under
its own `/20` - like slices of the row above; a chip too narrow for its whole
address shows only its colour, and its tooltip names it. The choice is kept per
user (`space_map_layout`).

## Stray IPs

Sometimes a free block has no child prefix but *does* already contain
individual IP addresses - IPs that are not inside any child prefix drawn on the
map. That includes IPs parented straight to the prefix you are viewing: zoomed
into `10.196.238.128/28`, its own `.129` and `.130` count as stray, since no
smaller prefix holds them. The space map marks those chips with a small count of the
IPs inside, so loose addresses don't hide behind a plain "looks free" chip.

Create a prefix over one of those chips and the form warns that the existing
IPs will be **adopted** - re-parented under the new prefix when you save, so
the new prefix correctly owns them.

!!! note "Why this matters"
    Without it, you could create a prefix on top of existing addresses and the
    addresses would still be parented elsewhere - a silent mismatch. Adopting
    them keeps everything consistent.

## IP ranges

An [IP range](ipam-objects.md#ip-ranges) (a DHCP pool, a reservation) is not
a prefix, so it doesn't make a block used: carving a subnet around a pool is
normal. But the map shows where ranges sit, so you don't carve over one by
accident. A free or partly used chip a range reaches gets an amber strip along
its bottom edge, placed where the range is, and its tooltip names it
(`Available · range 10.196.196.10–50`, or `3 ranges`). The row label counts those
chips.

A range that sits wholly inside a child prefix belongs to that prefix, and is
not marked. Only ranges in the prefix's VRF count.

## IPv6

The map works for **IPv6** too, the same way. Because a v6 block has
astronomically many subnets, the map shows a couple of nibble-aligned levels (a
`/64` shows its `/68`s and `/72`s) rather than thousands of cells. Partly used
blocks zoom in on click like IPv4 ones, which is the natural way to navigate a
sparse v6 plan one level at a time. A bar for a tiny child in a huge block
(a `/128` in a `/56`) still shows as a thin sliver.

## How deep it draws

Each view draws at most eight bits below the block on screen (256 chips per
row), stopping at `/31` for IPv4 and `/128` for IPv6; zooming carries on from
there, down to `/31` or `/128`.

Past those eight bits, **Show /25 (512)** under the last row adds the next
row, one per click, down to your depth preference (a `/16` goes all the way to
its 32,768 `/31`s; a row stops being offered past 65,536 subnets). Such a row
is drawn as one strip: prefixes filled, stray IPs a green edge and IP ranges an
amber one, where they sit, and the rest available. Point at it -
or Tab to it and use the arrow keys (Shift for bigger steps) - and its heading
names the subnet there and its state; a click or Enter zooms in so that
subnet becomes a chip of its own. The API is `?deeper=N` on the space map,
which also answers `more` with the row it would add next.

If that's more than you want to scan, set a shallower cap under
[**Preferences → Display → Maps → Space map, IPv4**](../reference/app-settings.md#prefs-site-map) or **IPv6** - e.g. stop IPv4 at `/24`. The
preference only ever makes a view *shallower*, never deeper than the eight-bit
limit. It trims the views above it: with `/24`, a `/18` shows `/19`-`/24`, and
a zoom into a `/20` shows `/21`-`/24`. Once you zoom into a block at or below
the cap (a `/24` here), there is nothing left for the cap to trim, so that view
draws its full eight bits (`/25`-`/31`) rather than one row per click. IPv6
zooms keep their nibble steps the same way.

## Limits

- **Eight bits of chips per view.** A very large block (say a `/8`) won't try
  to draw millions of `/24`s - it shows the next handful of sizes (IPv6 steps a
  nibble at a time, capped at 256 cells per row). Deeper rows come as strips,
  one click each, up to 65,536 subnets a row; zoom in for the rest.
- **Down to the host boundary.** IPv4 stops at `/31`; IPv6 at `/128`. A single
  IPv4 host (`/32`) isn't shown - that's what the
  [IPs tab](../dcim/ip-assignment.md) is for.
- A prefix you may not view takes its block, unnamed - see
  [Really available](#really-available).
- IP ranges and IPs don't make a block used; they are marked on free and partly
  used chips (the amber strip, the stray-IP count).

## Free space elsewhere

The prefix list shows the same free space as rows between the real prefixes
(**Show free space** in its sidebar), finds the next free block of a size,
and plans several subnets at once - see
[Prefixes → Free space in the list](prefix-crud.md#free-space-in-the-list)
and [Plan subnets](prefix-crud.md#plan-subnets). They follow the same rule as
this map: a block a hidden prefix takes is never offered. The planner's preview strip uses this map's
colours.
