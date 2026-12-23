---
icon: lucide/network
---

# Prefixes

A **prefix** is a block of address space written in CIDR form - for example
`10.0.10.0/24`. This page covers creating, editing, and deleting prefixes, and
the time-saving inheritance that fills in context for you.

## Add a prefix

There are three ways into the prefix form, and each carries different context
with it:

| You start from… | The new prefix inherits… |
|---|---|
| The **Add prefix** button on the prefix list | Nothing - it starts as a top-level block. |
| **More ▸ Add child prefix** on a prefix's detail page | The **site**, **role** and **VRF** of the parent prefix. |
| A free row in the prefix list, an available chip in the [Space map](space-map.md), or **Add child** in a site's [address plan](#address-plan) | The **site**, **role** and **VRF** of the smallest existing prefix that contains the new block. |

They are only filled in for you: change any of them before you save. A prefix
inside Lab starts as Lab, and you can still make it Management.

!!! tip "Let the children inherit"
    Building out a network under a parent? Use **Add child prefix** instead of
    the global **Add prefix** button. You'll skip re-picking the site, role and
    VRF every time, and you won't accidentally split a block across the wrong
    VRF.

## A site's address scope

A site can *own* one or more prefix ranges - together they're the site's
**address scope**. Site-scoped editors (see
[Permissions → Site roles](permissions.md#site-roles-local-it-in-one-click)) can
only carve child prefixes inside those ranges, so the scope doubles as a guardrail.

Open a site and use its **Prefixes** tab (the address scope is also summarised on
the site's **Edit** form). Two ways to populate it:

- **Add address space** - create one or more new prefixes at this site, from a
  prefix or a from-to range; see [below](#add-address-space).
- **Assign prefix** - pull an *existing* prefix into the site. Search, pick one,
  and it's moved into the site's scope. You can assign several in a row.

To remove a range from a site, edit that prefix and clear its **site**.

### Add address space

A site's space is every block at it, and need not be one aligned prefix: a
site that outgrew its `/18` gets another block, next to the first or far from
it. **Add address space** takes either form:

- a prefix, `10.20.64.0/18`
- a range, `10.20.64.0 - 10.20.111.255`, which becomes the fewest aligned
  prefixes that cover it exactly - here `10.20.64.0/19` and `10.20.96.0/20`

The prefixes show before anything is written. **Status**, **Role**, **VRF**
and **Description** go on every one. They are created all or none: when one is
refused - it exists already, or overlaps space outside your sites - nothing is
created, and the message says why. A range may become at most 32
prefixes; start and end it on larger boundaries, or add it in parts.

Each goes through the normal create, so the change log, the role rules and the
site limits are those of any new prefix, and the preview refuses what the
create would. None gets a gateway address, whatever the site's
[gateway policy](#gateway-autospawn): the space is there to be split. A single
prefix with a VLAN, tags or a gateway is still made from **IPAM → Prefixes →
Add prefix**.

`POST /api/prefixes/site-space/` does the same - see the
[API reference](../reference/api.md#free-space-in-prefixes).

### Reserved space

Space held for a later extension is a prefix at the site with the built-in
**Reserved** status. On the site's plan and in the
[Sites overview](site-overview.md), it is:

- shown with its status and an empty bar
- left out of the split share, the free space and each role's size
- without **Add child**, as on the prefix's own page, its
  [Map tab](space-map.md) and in the prefix list

Set it to **Active** to take it into use. Reserved is a marker, not a lock: the
server refuses nothing inside it, and an import or the API can still create
prefixes there. The built-in status counts whatever you rename it to; a status
of your own named "Reserved" does not.

## Prefix roles

A **prefix role** says what a block of address space is for: IT, OT,
Management, Guest. It is a catalog under **IPAM → Prefix roles**, with a
name, a colour and a description; a prefix carries at most one, shown as the
role's pill in the prefix list (with a **Role** filter), on the prefix's page
and in the site's address plan. Pick it on the prefix form, change it for many
prefixes at once in **Bulk edit**, or set the `role` column (the role's slug)
in a CSV import. Danbyte ships no roles; each tenant makes its own.

A role is **global** or **local to one site**, like the other
[local catalogs](../access/site-separation.md#local-vs-global-catalog-entries):
head office makes the shared ones, and a site editor adds local ones for their
own site ("Lab", "Building B"). Promoting a local role to global is head
office's. A prefix may carry a global role or a role local to its **own**
site, of its own tenant - never another site's local role. Moving a prefix to
another site while it carries a local role, or moving a role in use at one
site to another, is refused. So is moving a location
to another site while its prefixes carry a local role. A prefix with a
location is always at the location's site, and a bulk edit that sets another
site on it is refused. A NetBox import that moves a prefix to another site
drops its local role.

`GET /api/prefixes/?role=<id>[,<id>]` lists the prefixes with those roles and
`?role__isnull=true` those with none. The roles themselves are at
`/api/prefix-roles/`; `?usable_at=<site id>` lists what a prefix at that site
may carry.

## Address plan

A site's **Prefixes** tab has two views: **List**, every prefix at the site,
and **Plan**, the site's address plan: what its space is split into, what each
part is for, and where there is room. Head office opens the same plan in a
dialog from the button in the [Sites overview](site-overview.md)'s **Address
space** column.

The plan has a part for each stretch of address space: a **block** - a prefix
at the site that no other prefix of the site holds - or several that touch, in
one VRF, under a from-to heading (`10.20.0.0 - 10.20.79.255`). Blocks
elsewhere come on their own. The heading has the block's description and role,
and how much of it is free.

**The bar** under it draws the split to scale. A prefix with a role is in the
role's colour, one without is grey, free space is the plain track, and a label
further in - a Management `/24` inside IT - takes over its own piece. All bars
of a site share one scale; a very small block or prefix is drawn a little wider
so it can be seen. Point at a piece for its CIDR, role and description, and its
row lights up; point at a row and the bar shows where it is. Click a piece to
go to its row, or free space to add a prefix there.

**The table** lists what is inside, two levels deep:

| Column | Shows |
|---|---|
| **Prefix** | The prefix, indented under what holds it. One at another site carries that site's name, a reserved one its status. |
| **Role** | The role's pill. A free row reads **Free**. |
| **Used** | For a prefix with prefixes inside it, the share they take; else its address utilisation. |
| **Largest free** | The largest free block inside it, as a prefix length. |
| **VLAN**, **Description** | As on the prefix. VLAN shows when a prefix of the plan has one. |

Free space that touches is one row, also when it is not one aligned block.
Where several blocks are joined, each is a row above what is inside it.

Someone who may change the prefixes at the site sets a row's role from its
**Role** cell and edits its description in place, and a single block's in its
heading. **Add child** creates a prefix inside a row: pick a size and the next
free block of that size is filled in; **Add** on a free row places it in the
largest block of that space. Both go through the normal prefix create and edit,
so every rule above applies - a site editor labels and splits only at their own
sites. A [reserved](#reserved-space) block has neither share nor free space,
and no **Add child**.

With several stretches, a line on top adds the whole site up, however many
blocks are listed: its size, the share split, what is free and what is
reserved, IPv4 and IPv6 apart. The share counts every prefix inside the site's
blocks, also another site's; the overview's share counts the site's own.

The plan lists the first 100 blocks, with a link to the rest in the prefix
list, and at most 512 prefixes and 128 free stretches a block; what is left out
is counted under the table and left open on the bar. A `/32` or `/128` takes no
children. In a `/64` used space is counted by
the address; above it, in whole `/64`s, as [free space](#free-space-in-the-list)
is.

Only prefixes you may view are listed. The free space counts every prefix of
the tenant and VRF, so space a prefix you may not view takes is never offered;
the bar shows it grey, as *In use*.

!!! example "One /18 for IT and OT"
    Head office makes two global roles, **IT** and **OT**, and assigns the
    site `10.20.0.0/18`. Local IT opens the site's **Prefixes → Plan**: the
    block reads `/18 free`. **Add child** with size `/19` fills in
    `10.20.0.0/19`; pick role **IT** and create. **Add** on the free
    `10.20.32.0/19` row, role **OT**. The bar is now half IT, half OT, and the
    [Sites overview](site-overview.md) shows the site as
    `10.20.0.0/18 · 100% split · IT /19 · OT /19`.

    Production grows. Head office picks **Add address space**, types
    `10.20.64.0 - 10.20.111.255`, status **Reserved**, description *Hall 5*,
    and creates the two prefixes it becomes. They join the /18 as one stretch
    to `10.20.111.255`, and the site still reads 100 % split. When the hall
    opens, set them **Active**: they turn into free space local IT can split.

`GET /api/prefixes/site-plan/?site=<id>` answers the view: `blocks`, each a
prefix row with its `children` - prefix rows and `gap` rows, `depth` 1 or 2 -
and `children_more` / `gaps_more` when a block has more than the page lists,
and `blocks_more` when the site has. A prefix row also has `reserved` and
`empty` (nothing at all is in it). `groups` are the runs of blocks that touch,
each with its `size` and `free` space; `totals` and `roles` add the whole site
up. It is a 404 when you may view neither the
site nor a prefix at it.

## Edit a prefix

Open the prefix and click **Edit**. The form opens populated with the prefix's
current values, including its tags. Change what you need and save.

## Delete a prefix

Open the prefix and click **Delete**. You'll be asked to confirm.

The addresses recorded inside it are handed to the prefix that still
contains them - the next one up, longest match - and keep their assignments;
the confirmation says how many move and where. Only addresses no other prefix
covers are removed with it, and the confirmation counts those too.

To delete several, tick them in the **Prefixes** list and press **Delete** in
the bar. Their addresses move the same way, onto prefixes that stay. More than
1000 go 1000 at a time (see
[Large selections](table-preferences.md#large-selections)); an address on a
prefix a later batch deletes moves on again, so it ends up where one call
would have put it.

## Renumbering a prefix

When a block you don't control changes - a provider's DHCPv6-PD `/60`, a
re-issued `/29` - everything under it has to move by the same offset. Open the
prefix and pick **More ▸ Renumber…**, type the new network, and press **Preview**.
The new prefix must be the same family and length, written as a network
address; the dialog says so as you type. Renumbering stays in the prefix's VRF.

The preview lists every change, grouped by kind, as old → new; badges count
each kind, and the **linked** badges count records that point at a moved
prefix or address and follow it without an edit. **Left unchanged** lists
everything that carries an address inside the prefix but is not rewritten,
with the reason. When something in the new network is in the way, the dialog
names the first five and counts the rest. **Renumber** asks once more, then
writes it all in one change: if any part is refused, nothing moves.

### Large prefixes {#renumbering-a-large-prefix}

With more than 500 prefixes and addresses, the renumber runs in the
[background](import-export.md). The dialog counts along; close it
and it goes on, open it again to see how far it is, and you get a notification at
the end. 20,000 addresses take about two minutes.

- It is still one change. **Cancel**, a refusal or a server that stops halfway
  leaves every old number in place; **Start again** begins anew. After a stop of the server it starts over by
  itself.
- Your rights are checked again when it starts to work, and so is everything in
  the way.
- Meanwhile, saving anything in the old or the new network answers *This address
  space is being renumbered right now.* Everything can still be read, and the rest
  of the tenant can be edited as always.

What moves, by the difference between the new and old network:

| Kind | What changes |
|---|---|
| Prefixes | The prefix and every prefix inside it in the same VRF; a prefix's gateway. |
| IP addresses | Every address inside it in the VRF. Mask length, interface or VM assignment, role (gateway, anycast, VIP), status and DNS name stay. An address recorded on a prefix above the tree moves onto the tree prefix that holds it. |
| IP ranges | Start and end. |
| DHCP | Local scopes on a moved prefix: scope id, pool, options that hold an address, exclusions and reservations. |
| DNS | A/AAAA records in local zones, linked to a moved address. |
| Routing | Static route destinations and next hops, BGP neighbour addresses and EIGRP summary addresses in the prefix's VRF; prefix-list lines that name a moved prefix. |
| Global table only | Prefix-list lines by text, policy-rule selectors, route-map next hops, the BGP VPN export next hop, the LDP transport address, RPKI cache addresses, SNMP binding targets, BMC (Redfish) hosts and watched endpoints - they have no VRF to match on. |
| Monitoring | Deny subnets in the prefix's VRF. |

FHRP virtual IPs, NAT rules, services, VTEP addresses, BGP local addresses,
device primary IPs and anything else holding a moved address or prefix by
reference follow it: they are counted as linked, not rewritten.

Left unchanged, and listed: scopes, records and reservations on a Windows DHCP
or DNS server (change them there; the next sync follows), reverse (PTR)
records, observed leases, ARP sightings and DNS drift, Oxidized and PRTG
addresses, an Outpost's own connection address, ROAs (issue one for the new
prefix), aggregates, a gateway outside its prefix, and an address or range on
a moved prefix that lies outside it. With the prefix in a VRF, the
global-table-only references above are listed instead of rewritten.

It is refused when a prefix, address or range already sits in the new
network in that VRF, or an IP range crosses the edge of the old one. A prefix
that contains the new network - a covering `/48` - is fine; site-scoped
editors may not move into another site's or the shared space. You need
change on every kind the preview lists, within your sites; the refusal names
what is missing.

The preview shows only what you may view, each row by the rule of its own
page: an ARP entry or BMC address of a device at another site is not listed.
Those rows are counted together under **Not shown**, with nothing else about
them; they stay as they are. When something the renumber would have to
rewrite is one you can't view, it is refused and says how many such objects
there are, so another site's records are never changed on your behalf.

Every changed object gets a change-log entry with the cause *Renumbered X to
Y*, and the prefix's journal records *Renumbered from X to Y.* The API is
`POST /api/prefixes/<id>/renumber/` - see
[REST API](../reference/api.md#renumbering-a-prefix).

## Browse by tree

The left rail of the prefix list shows either **Filters** (the facets) or a
**Tree** - switch at the top of the rail. The choice is remembered per user
for this list and kept in the URL (`?rail=tree`), so a link opens the same
rail. The button above the table - **Filters** or **Tree**, whichever is on -
[hides and shows it](table-preferences.md#hide-filters), and opens it over the
list in a narrow window. With the tree hidden and no prefix selected, the
button counts the tree's VRF as a filter, and its **Clear** goes back to the
whole list.

The tree shows one VRF at a time: pick **Global** or a VRF at the top. Below
it, the VRF's top-level prefixes; a chevron opens a prefix to its direct
children, and the number beside a prefix is how many direct children it has.
Each level loads when you open it, 200 prefixes at a time - a `/16` with
2,000 `/29`s shows the first 200 and **Show 200 more**.

Type in **Filter prefixes** to search the VRF on the server: the start of a
CIDR (`10.1` finds `10.1.0.0/16`, `10.10.0.0/16`, …) or a whole address or
network (`10.1.0.0/16`, `10.1.2.7`), which finds what is inside it, or else
the smallest prefix holding it. The tree then shows only the matches and the
prefixes above them; open a match to see its children.

Click a prefix (or press ++enter++) to select it. The table then lists that
prefix and everything inside it, in its VRF; with nothing selected and the
tree open, the table lists the whole VRF. The selection is `?within=<id>`
and works with the other filters. Switch back to **Filters** and it stays,
as a **Within 10.1.0.0/16** chip over the table; its ✕ (or **clear** in the
tree) goes back to the whole list.

The tree is a keyboard tree: ++arrow-up++ / ++arrow-down++ move, ++home++ /
++end++ jump, ++arrow-right++ opens a prefix or steps into it,
++arrow-left++ closes it or steps out to its parent, ++enter++ or ++space++
selects.

### On a prefix's page

A prefix's **IPs** and **Child prefixes** tabs have the same **Filters** /
**Tree** switch. There the tree is for getting around: it shows the branch
the prefix sits in, from the top prefix above it in its VRF, opened down to
the prefix. Its parent's other children - its siblings - sit around it, the
prefix itself is marked **This prefix** and opens to its own children. A
prefix with nothing above it is the top of its tree. There is no VRF picker
(the prefix's own VRF applies), and **Filter prefixes** searches the whole
branch.

When the prefix is deep in a long list (a `/16` with 2,000 `/29`s), its
level opens at the 200 that hold it, with **Show 200 earlier** above and
**Show 200 more** below.

Click a prefix in the tree (or press ++enter++ on it) to open its page, on
the same tab with the tree still open - where the tree centres on that
prefix. That goes for every prefix shown: one above, a sibling, a sibling's
child, one inside this prefix, or a search match. Clicking this prefix does
nothing. The tabs always list this prefix's own rows: the tree does not
scope them, and a `?within=` in a prefix page's link is ignored.

The mode is `?rail=tree`, beside the tab's `?tab=`, so a link opens the
same view; both tabs share it. Tree or Filters is remembered per user for
prefix pages, apart from the two lists - a tree you browse the lists by
doesn't change how a prefix page opens. The **Filters** / **Tree** button
beside the row count hides and shows the rail.

### On a VRF's page

A VRF's **Prefixes** and **IPs** tabs have the same switch. **Filters**
shows the list pages' facets for the VRF's rows (the prefix list's, less
VRF, and the IP list's). **Tree** is the VRF's own tree: its top-level
prefixes on top, opening and paging as above, with no VRF picker, and
**Filter prefixes** searches the VRF.

Click a prefix to scope the tab to it, on the server: **Prefixes** lists it
and everything inside it, **IPs** the addresses on it or on any prefix
below it. A pick from another VRF scopes nothing (the chip reads **unknown
prefix**). The pick (`?within=`) and the mode (`?rail=tree`) sit beside
`?tab=` and are shared by both tabs, with the **Within …** chip and
**clear** as above. Tree or Filters is remembered per user for VRF pages,
apart from the lists and prefix pages. The button beside the row count hides
and shows the rail.

### Hidden prefixes

The tree holds only prefixes you may view. A prefix whose parent you can't
view hangs from the nearest prefix above it that you can - or sits at the
top of the VRF - so a hidden prefix is never named, shown or counted; on a
prefix's page the branch starts at the top prefix you can view. A
selection naming a prefix you can't view lists nothing.

## Free space in the list

Tick **Show free space** at the top of the prefix list's filter sidebar. Each
container, and each prefix that holds child prefixes, then gets free rows
between its children: the gaps, as the largest aligned blocks. A `/16`
holding `10.20.0.0/24`, `10.20.1.0/24` and `10.20.4.0/22` shows
`10.20.2.0/23`, `10.20.8.0/21`, `10.20.16.0/20` and so on.

A free row shows its block, a dashed **Free** badge and its size
(`512 addresses`; IPv6 counts `/64`s). **Create** opens the prefix form with
the block, the parent's VRF and the parent's site filled in; the form's
**Size** picker carves a smaller block at the same start, so a `/23` gap can
become a `/24`, `/25` and so on. A parent with more than 8 free blocks shows
the first 8 and **+ N more free**, which loads the rest (up to 256; past
that it opens the prefix, whose [Space map](space-map.md) shows them all).

Free rows are never selected, exported or counted: the row count, the VRF
group counts, Download and the bulk bar see only real prefixes. The switch
lives in the URL (`?free=1`), so a link or a saved view keeps it, along
with the size, Next available and scope below.

IPv6 free space is offered in whole `/64`s under a `/64` or shorter: a `/64`
holding a `/127` link is not free, and blocks start on `/64` boundaries.
Under a longer parent (a `/120`), any size is shown.

Only prefixes count as used. Stray addresses and IP ranges don't take space
here, as on the Space map: a new prefix over them adopts them.

### Find a size

With free space on, type a length into **Free size** (`/29`, or pick one of
the sizes that fit). The list then shows only the parents that have a free
block of that size, each followed by its first 16, lowest address first,
and **+ N more free** for the rest.

Tick **Next available** to see just one: the lowest free block of that size
among the listed parents (the first VRF in the list that has one),
highlighted, with **Create**. The sidebar's other filters (VRF, site, tags,
status, search) narrow which parents are looked in.

### Scope

**Scope** limits every search to a block inside the parent: type any CIDR
(`10.20.0.0/19` out of a `/15`) or pick one of the listed parents. Free
rows, Free size, Next available and the planner then offer only space inside
it.

### Who sees what

Free space is worked out on the server against every prefix in the VRF,
including ones you may not view, so a free row is always really free. Space
a prefix you can't see takes is simply not offered - it is never named and
never counted in the totals. Free rows appear only under prefixes you can
view. Create, allocate and the planner check again on the server: they need
add on prefixes, and with site-limited access the new prefix must sit in
your own site's space, as for any new prefix.

With site-limited access, a prefix that is shared (no site) or another
site's - or sits inside one - takes no children from you, so its **Add child
prefix** and **Plan subnets…** buttons, the Space map's **New child prefix
here** and its free rows' **Create** are not shown. Each prefix in the API
says so in `permissions.add_child`.

A manual create takes the same lock as allocate and the planner: a row lock
on every prefix holding the new block, taken before it is checked. So does
every other write that puts a prefix somewhere new: a row of a CSV or JSON
import that creates one or changes its CIDR or VRF, an edit that changes a
prefix's CIDR or VRF, and a bulk edit that moves prefixes to another VRF
(the lock on what holds each of them there). Two such writes running at
once wait for each other, so they never land on the same block. An edit
that leaves the CIDR and VRF alone takes no lock.

## Plan subnets

**Plan subnets…** on a container or parent prefix (and in the list toolbar
when free space is on and one parent is in scope) places a set of subnets at
once. Each row is a count and a size - `2 × /24`, `5 × /29` - with an
optional description pattern (`servers-{n}` numbers them), status, VLAN and
site (the parent's site by default). **Keep together** places a row's
subnets side by side in one block.

The planner places the largest first, each aligned to its size, inside the
parent or the **Scope**:

- **Lowest address first** fills from the bottom of the free space;
- **Best fit** uses the smallest free block that holds each subnet, which
  keeps big blocks whole;
- **Leave room to grow** keeps the next block of the same size free after
  each one (not created, just left alone).

**Preview** shows the proposed prefixes in a table and on a strip of the
parent in the Space map's colours, with the proposed blocks outlined. A row
that doesn't fit says why: *No free /24 left in 10.0.0.0/22; largest free
block is /25.* **Create all** is offered only when everything fits, asks
once more, and creates the lot in one change - all or nothing. If the free
space changed since the preview, it refuses and asks for a new preview.
Every new prefix gets a change-log entry with the cause *Planned in
&lt;parent&gt;*.

Moving existing prefixes to make room is not part of planning; use
[Renumber](#renumbering-a-prefix) for that.

The API: `GET /api/prefixes/?free=1`, `GET /api/prefixes/available/`,
`POST /api/prefixes/<id>/allocate/` and `POST /api/prefixes/<id>/plan/` -
see [REST API](../reference/api.md#free-space-in-prefixes).

## What gets validated

Danbyte checks a few things when you save, so your data stays clean:

| Rule | What it means |
|---|---|
| **Valid CIDR** | The block must be a real network (for example `10.0.0.0/24`). It's stored in its canonical form. |
| **Valid gateway** | If you set a gateway, it must be a valid IP address. |
| **No duplicates in a VRF** | The same block can't exist twice in the same VRF. The same block *can* exist in two different VRFs - that's expected and supported. |

## Carving a subnet re-homes its IPs

Each IP belongs to exactly one prefix. When you create a **child prefix** (from
the detail page's *Add child prefix*, the [space map](space-map.md), or the API),
Danbyte automatically **moves the IP addresses it now most-specifically
contains** onto the new prefix - pulling them down from the broader parent so
they aren't stranded. It never steals IPs that belong to an existing
more-specific child, and only affects the same tenant + VRF.

## Add a pool of addresses

Rather than adding hosts one at a time, the **Add pool** button on a prefix's
**IPs** tab bulk-creates every address across a range in one step. It appears on
enumerable leaf prefixes (not containers or prefixes with child prefixes).

The dialog takes a **start** and **end** address, an optional **status**,
**role**, and **description** applied to every address, and a **Populate from**
shortcut that fills the range from:

- a **DHCP scope pool** on the prefix (see [Windows DHCP & DNS sync](windows-sync.md)), or
- the **whole prefix** (its usable host range) - or, on a prefix that
  [allocates only from its ranges](ipam-objects.md#ip-ranges), each **range**
  instead; a pool straddling a range edge is cut to the range.

Addresses that already exist are skipped, and the prefix's network and broadcast
addresses are never created. A single pool is capped at 1024 addresses - add a
wider span in smaller ranges. Each address is created individually, so it lands
in the change log and history like any other IP.

## Edit or delete many addresses

The **IP addresses** list (and a prefix's **IPs** tab) has a checkbox per row
and a select-all in the header. Once something is ticked a bar appears with the
count and the actions that take a selection: **Edit** opens the bulk editor for
the chosen addresses (status, role, VRF, tags, description and the rest, one
field at a time), **Delete** asks once, naming how many rows go, **Export** writes
just those rows, and **Check now** re-runs their monitoring checks. Select-all
covers the rows on the page in front of you, after the filters you have set.

## Gateway autospawn

If you leave the **gateway** field blank and the prefix's site has a gateway
policy set, Danbyte creates the gateway address for you automatically when you
save. See [Gateway autospawn](gateway-autospawn.md) for how to set that up.

## See also

- [The prefix tree](tree-and-sections.md) - how the list groups and indents prefixes.
- [Space map](space-map.md) - visualise free and used space inside a prefix.
- [VLANs, VRFs & route targets](ipam-objects.md) - the objects a prefix references.
