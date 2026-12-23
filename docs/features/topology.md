---
icon: lucide/share-2
---

# Topology {#topology-map}

**Maps → Topology** opens the [list of saved views](#topology-views-list);
**Open map** there, or a view's name, opens the map at `/topology/map`.
The map draws your network four ways, switched by the
**Diagram / Hierarchy / Logical / Routing** tabs in the header:

- **Diagram** (default) - a clean, printable network diagram: one solid
  card per device in its role's color, in **Detailed** mode (the default:
  a nub and a named line per cabled interface) or **Simple** (one line per
  device pair), with a choice of line. See [Diagram view](#diagram-view).
- **Hierarchy** - tall cards whose header is the Diagram's card - the
  role's color, the name bold, the [card lines](#card-lines) under it and
  the status pill in the top-left corner, by the same rules - with **port
  chips aligned to their peer's height** on the plain body below, so
  cables run near-straight left-to-right. The layout relaxes ports toward their far
  ends over the rank structure; drag a card and its chips ride along.
  Cables here are routed from the ports, not the cards: one bends only to
  cross a card standing in its way, and only where a clear vertical street
  exists - otherwise it stays straight at its own port level. Each island
  of cabled devices is laid out on its own and the islands are packed
  together, and a card's chips spread at most one card's height per port
  (past that they close up rather than face far peers), so a large,
  multi-homed map stays a readable size. Past 60 devices a **Large map**
  chip in the top-left corner offers **Switch to Diagram**; closed, it
  stays closed in this browser. A layout that would still run off the
  canvas shows *Couldn't lay out this map.* with **Switch to Diagram**
  instead of an empty canvas.
- **Logical** - the L2 picture: **VLANs as rails** (grouped by VLAN group,
  colored by the VLAN's own color or its zone's), with everything attached
  to them - physical devices via their interfaces' untagged/tagged VLANs
  **and virtual machines** via their VM interfaces, on one hybrid diagram.
  Devices and VMs are the Diagram's cards: their role's color, the name
  bold, the status pill in the top-left corner; VMs are dashed. A rail
  wears its VLAN's status as a pill after its name. A pill shows only a
  status other than the one a new device, VM or VLAN gets (its status's
  **Default for**), such as *Planned* or *Offline*, so the exceptions
  stand out rather than every card reading *Active*. A dashed leg is a
  tagged (trunk) attachment. Each card's interface names sit beside its
  legs, one label per rail, each name opening its interface; when they
  don't all fit the label ends in a count (`+2`). The header's
  **Filters** take a site or a VLAN group (*Any site*, *Any VLAN group*;
  the site is the same one the other tabs filter on) and its **Display**
  shows or hides **VMs**; the second bar has **Copy link** and
  [Export](#export).
  A **Legend** in the corner keys the roles, the rails, devices and VMs,
  and tagged and untagged legs. An empty domain says *No VLAN attachments
  yet.* Every rail, card, section title and interface name is a link you
  can reach with Tab; a name cut short shows whole on hover or focus. (The
  same rail diagram draws the
  [Virtual topology](virtual-switches.md#network-topology) and a VM's
  Topology card.)
- **Routing** - how traffic is routed rather than cabled: the routers of
  the same device set in a box per AS, with eBGP and iBGP sessions, and
  circuits and cables as layers you switch on and off. See
  [Routing view](#routing-view).

The **Maps** menu holds the other maps too: the
[Site map](site-map.md), [Floor plans](floor-plans.md), the
[Virtual topology](virtual-switches.md#network-topology) and the
[Application map](application-flows.md#application-map) - the application
tree and its flows, drawn with this Diagram's cards, lines and export.

The view choice is remembered per browser and saved with
[saved views](#saved-views); a map opens on the Diagram, Detailed, until
you choose otherwise.

## Coming from Wiring or Flat

The Wiring and Flat tabs are gone. The Diagram's **Detailed** mode draws
every cabled interface and its name on its own cable, as Wiring did;
**Simple** draws one line per device pair, as Flat did.

- **Links** - an old link that names them (`?tab=wiring`, `?tab=stencil`,
  `?tab=flat`) opens the Diagram in Detailed or Simple instead.
- **Lines** - until a map names a [line type](#line-types) of its own, its
  cables keep the look they had: Wiring's routed cables (its default) are
  **Elbow**, Flat's free curves are **Bendy**, and a map set to curved or
  straight cables is **Bendy** or **Straight**. An old link does the same
  from its `cables` parameter, unless it names a `line`.
- **Saved views** - a view last shown on Wiring or Flat opens on the
  Diagram in Detailed or Simple. The first time it does, while it has no
  Diagram arrangement of its own, it brings that tab's arrangement and
  zones across: each card is centred where its old card stood, and the
  cards that now overlap (Diagram cards are larger than Flat chips) move
  apart just enough. The view then shows **Edited**: **Save** keeps the
  result, ++ctrl+z++ puts the automatic layout back, and nothing is saved
  until you do. The Wiring and Flat arrangements stay in the view for one
  more release.
- **No view** - the map this browser keeps does the same the first time,
  and keeps the result as it goes.

The trace maps, a device's Map tab and a tunnel's Map tab draw the
Diagram's cards too (see [Trace maps and a device's map](#trace-maps)).

## Diagram view

The **Diagram** tab draws the map the way you would sketch it for a wiki
page or a change ticket: plain cards and lines, color only where it means
something.

- **Cards** - each device is a solid rounded card filled with its **role's
  color**, the name bold and centred at the top and a few quieter lines
  under it (by default its IP, loopback and serial - see
  [Card lines](#card-lines)). The text is black or white, whichever reads on
  that color. A device whose role has no color gets a plain grey card.
  Patch panels keep a dashed edge.
- **Names are never cut** - a card grows to fit its whole name, measured in
  the card's own font: from 88 px up to 480 px wide (twice the 240 px the
  card lines stop at). A longer name wraps onto a second row, or more, at
  its spaces and after `-` `_` `.` `/`, and the card grows taller; the card
  lines and the pill keep their places under and beside it. A card line
  wider than the card is still cut with `…`. The same rule sizes the
  Hierarchy's card headers, the site, location and
  [provider network](#provider-networks) cards on a grouped map (212 px,
  growing to 424 px, then wrapping), a photo's caption, and a
  [virtual chassis](#virtual-chassis-stacks) frame's name strip; the
  layout, bands, levels and lines all use the grown size, and every
  export prints the name whole, in the same rows. A saved view keeps each
  card's centre on the Diagram (its top-left corner on the Hierarchy), so a
  card that grows spreads round where it stood.
- **The pill** - at most one, inside the card's top-left corner: the
  monitoring pill (your tenant's name for *down* or *degraded*) while the
  device is down or degraded, else the lifecycle status pill when the card
  lists it. A card keeps room for its pill, so a device going down never
  resizes it or moves its lines. A patch panel has nothing to monitor, so
  it keeps no room for the monitoring pill. On a colored card the pill
  keeps a thin white edge, as in the exports.
- **Simple | Detailed** (beside the tabs; **Detailed** unless a view or
  link says otherwise):
    - **Simple** - compact cards. Every line leaving one side of a card
      starts at that side's midpoint, and the lines part right after it:
      each elbow turns off at its own depth, a lane apart. All the cables
      between two devices draw as one line with a count chip (`2x`, or the
      aggregates' names when they are one bundle). A line that is one
      cable carries its port names (see [Link labels](#link-labels)), on
      its own run once it has parted from the side's other lines.
    - **Detailed** - each cabled interface gets a small grey **nub** on the
      edge facing its far end, and each cable leaves its own nub - a LAG's
      members too, with the bundle's chip on the lines between. The
      interface name sits **on its own cable**, just past the nub (see
      [Link labels](#link-labels)), so names side by side can never be
      read as the neighbour's. Cards grow to fit their nubs; past 48 on
      one side they continue round the corner. The nubs on a side are
      ordered by where their cables turn, so the cables leaving one side
      nest instead of crossing on their way out.
- **Devices** (Display popover) - **Card** or **Photo**: each device drawn
  as its card, or as its type's front photo with every cable on the port it
  is plugged into (or, with **Cables to ▸ Edge**, on the photo's edge); one
  device at a time from its right-click menu. See
  [Photo nodes](#photo-nodes).
- **Lines** (Display popover) - **Straight**, **Elbow**, **Bendy** or
  **Cyclical**, for the whole view or one link at a time; see
  [Line types](#line-types).
- **Breakout cables** - one cable whose one end is a single port and whose
  other end lands on several (a fan-out, as the cable's own page draws it)
  is drawn as **one cable**: a single nub for the shared port, one trunk out
  of it to a small dot where the cable splits, then one leg to each far
  port - its own nub and port name on the far card, legs to one card in
  lanes side by side (the dot sits far enough out for a lane per leg that
  turns off the same way). The trunk carries the cable's label and type
  (`TEST · cat5e`; on a trunk too short for it, the longest leg carries
  it). Hovering or clicking any part lights up and opens the whole cable.
  With Bendy lines, legs converging on one card end in a straight run long
  enough for their port names (with labels on or off), one name to each
  gap between them; a leg
  bends nearer its split point or its port to keep clear of the cards it
  passes, and one no curve gets clear of goes round them as an elbow.
  In Simple the legs to one card fold into one, named by its first port in
  natural order and a count of the rest (`Ethernet1/3 +2`); hovering it
  lists them all, and the cable's panel has every pair. A `2x` count only
  ever counts separate cables between two devices (and a LAG's members) -
  never the legs of one cable. A cable with several ports at **both** ends
  (an MPO trunk broken out at each end) is drawn the same way from both:
  each end's ports meet at a split point of their own, a third of the way
  across the gap from its cards (the layout leaves the room), and one
  trunk joins the two - its ends are told apart by the cable end (A/B) each
  port is on.
  From a server that does not send the ends it stays one line per port
  pair.
- **Middle chips** (a bundle's count, a trunk's name) sit at the middle of
  their line, or the nearest spot along it (or just beside it) clear of the
  cards, the port names and the other lines; a chip with no free spot
  shows while its line is hovered.
- **Link labels** - the subnet on the middle chip, and each end's port name
  and address on the cable itself; see [Link labels](#link-labels).

Simple and Detailed share one arrangement: a card is placed by its centre,
so it stays put when Detailed grows it. The automatic layout follows the
cables only - BGP sessions never move a card - and two devices of one role
that share a neighbour (a leaf pair on the same spines, an HA pair) sit on
one tier with their peer link between them. It leaves the tiers far enough
apart for the labels at both ends of a cable - a port name, then its
address - and a few lanes between; a map with no labels to show keeps
Simple's compact spacing. For clean role rows, set the [Levels](#levels-role-tiers). Drag a
card and its lines follow it straight away; when you drop it they are
routed, laned and labelled again (a breakout's split point moves with its
trunk). Zoomed out, the port names and addresses go first (the lines close
up behind them), then the chips and the card lines; hovering a line still
names it at any zoom.

The cards fetch their lines with the map (`include=card`, on the Hierarchy
tab too), and the monitoring states load whenever a card lists the
monitoring pill - not only with the sidebar open. The legend lists the roles on the map in their card
colors - those the map draws in colour: on a card, or on a photo's
[role badge](#photo-nodes) (a map of photos whose chosen card lines leave
the role out lists none) - and the monitoring pill when a card can show
it.

### Card lines

What a card says under the device name - on the Diagram, and in a
Hierarchy card's header - is a short list of **card lines**,
top to bottom - by default the monitoring pill, **IP**, **Loopback** and
**Serial**. A device drawn as its [photo](#photo-nodes) shows the same
lines after its name in the caption. Admins choose them under
**Settings → Devices & maps → Topology → Card lines**:

- **All devices** - the list every device starts from.
- **A device role** - pick the role on the left (each is drawn as its
  color badge). **Inherit** (the default) shows the All devices list it
  uses, marked **From All devices**; **Custom** gives it lines of its own,
  starting from that list, and the role is then marked **Custom** in the
  list. Going back to **Inherit** drops its list; **Custom** again before
  you save puts it back.
- **All tenants**, or one tenant's **Own settings** - see
  [levels](catalogs-and-settings.md#levels). Own lines start as a copy of
  the common ones.

**Save** stores the card; **Undo changes** drops what you have not saved.

The most specific list wins, and it replaces the ones below it rather
than adding to them - the (i) beside the page title sums it up as
*Device, then view, then role, then All devices*:

1. the device's own list;
2. the saved view's list;
3. the device role's list;
4. All devices - the tenant's, or the deployment's while the tenant
   inherits;
5. the built-in default.

**Name only** is a real choice at every level, not "inherit": switch it on
and the card shows just the name, whatever the levels below say. Turning
it off puts back the list you had.

The picker groups the lines: **Pill**, **Addresses**, **Hardware** (with
**Software version** and **Warranty**), **Placement** (role, region, site,
location, room, rack, cabinet), **Membership** (virtual chassis, cluster),
**Other** (description, tags) and **Custom fields**. A device has no label
field of its own; a device custom field gives one, as a line like any other.

A list holds up to 8 entries. **Monitoring** and **Status** are the card's
pill rather than lines (at most one shows, monitoring first), so a card has
at most six lines, and a line with no value for a device is skipped. Device
custom fields can be lines too; hidden ones are not offered. **Restore
defaults** puts All devices back on the built-in list, which then follows
future releases. What each line prints is under
[Card lines API](#card-lines-api).

The page opens on one role with `?role=<slug>`, and on the lines for
all tenants with `?scope=deployment`.

**For one saved view** - the Diagram's **Display** popover has a **Card
lines** section, open to anyone who can see the map:

- **Inherit** previews the All devices list (and says how many roles have
  their own); each device still gets its role's lines.
- **Custom** gives the view one list for every card on it, over the role
  and All devices lists. **Add line** opens the picker; **Name only** works
  as above.

It is part of the map's document: every change is one undo step
(++ctrl+z++ / ++cmd+z++), marks the view **Edited**, redraws the cards at
once, and is kept by **Save** like the rest of the view. On No view it
stays in this browser.

**For one device** - its own list wins over everything else, on every map:

- On the Diagram, right-click a card for **Card lines…** (shown when you
  can change devices). **Inherit** shows what the device gets without a
  list of its own - this view's lines, else its role's, else All devices -
  and where they come from; **Custom** and **Name only** set its own.
  **Save** stores it on the device.
- The device's edit form has the same control under **Topology card**.
  There the preview shows the role's or All devices lines, since a saved
  view is not known on the form.

Admins also get **Role card lines** in the card's menu, which opens
**Settings → Devices & maps → Topology → Card lines** on that device's role.

### Line types

**Lines** in the Display popover sets the view's line, as icon tabs (hover
one for its name). LLDP ghosts stay straight and dashed; BGP sessions stay
the faint dotted overlay from card centre to card centre, and hovering one
names its peers, the session kind and the VRF. A
[circuit between two of your sites](#circuits-between-sites) is a long-dashed
line in its circuit's colour, named by its circuit id, so it reads as a
provider's service rather than a cable.

- **Straight** - the direct line; a card's side is still chosen so the line
  does not leave it straight into a neighbour.
- **Elbow** - right angles with rounded corners. Each cable runs straight
  out of its port far enough for its end labels before its first bend, and
  keeps clear of the cards it does not connect: a corridor with a card in
  it moves to the middle of the clear gap, and when no corridor between two
  cards is clear the cable steps round through a clear street. Cables
  sharing a corridor each get a **lane** of their own, 12 px apart, in the
  order that keeps them from crossing. In a tight gap the labels give way
  first (a cable keeps its lane and loses the name), and only then do the
  lanes close up.
- **Bendy** - a smooth curve that leaves each card square to its edge and
  sweeps across to the other end: the curve you see while dragging a card
  is the one it keeps when you drop it, unless a card is in its way. Then
  it takes the nearest shape that clears the card (reaching further or
  less far out of either end), and where no curve gets clear it goes round
  the cards as an Elbow - so a line drawn as a curve while you drag can
  turn into an Elbow when you drop, and on a crowded map many Bendy lines
  are Elbows. Between two facing cards it stops short of the middle of the
  gap, so it never overshoots and waves back, until the cards are offset
  sideways by more than twice the gap; further apart it sweeps out past
  the middle in an S. Lines leaving one Simple midpoint each bend within a
  reach of their own, the one heading most steeply out soonest, so they
  part right after it and keep room for their names. The curve is the
  same with labels on or off: its port names and addresses follow it
  (see [Link labels](#link-labels)) instead of it running straight for
  them. Out of a photo port that faces away from the far card it runs out
  far enough to round the photo's corner before it turns.
- **Cyclical** - an arc that loops round the cards between its two ends
  instead of crossing them, both ends leaving through the side it bulges to
  (the top of a row, say). In Detailed each end first runs straight out of
  its nub, square to the card, far enough for its labels, and then turns
  into the arc. It rises until it keeps 16 px clear of every card within its
  span; a longer arc goes round a shorter one it holds, at least 12 px
  outside it, and the arcs leaving one side of a card leave in that nesting
  order. As the view's line it arcs the links whose straight line would
  cross a card - cards of one row with others between, or a link that skips
  over a card on its way, even between cards that are not quite level - and
  draws the rest Bendy, as it does a link no arc gets clear for. It goes
  above (or left of) the cards unless the other side gives the lower arc.
  The arc is a draw.io curve, so every export draws the same one.

**One link's own line** - click a cable (or a bundle) and its panel has a
**Line** row: **Default** follows the view, the four line types pin this
link's own. A link's own Cyclical always arcs; between cards on no one row
or column it goes round whichever way - over their tops or past their sides
- is clear of the cards between. On a link drawn as an arc, **Flip the arc**
turns it over to the other side of the cards. The choice covers every cable
between the two devices, in Simple and Detailed alike, and is part of the
view like its arrangement: each change is one undo step, marks the view
**Edited**, and is kept by **Save** (on No view, in this browser).

**A device's or a band's line** - right-click a card (or open its panel) for
**Line**, or right-click a row for **Line** under **Cards per row** and
**Align**: **Default** or one of the four line types, for every cable at
that device, or at the cards standing in that band. Each change is one undo
step and saves with the view; **Arrange ▸ Bands by role** keeps a band's
line. A cable takes the first of these that is set:

1. the link's own line;
2. its ends' device lines - one end set wins; both set and equal is that
   line; both set and different, the cable's A end wins;
3. its ends' band lines (the row each card's centre stands in), by the same
   rule - so a device line on one end beats a band line on the other;
4. the view's line.

LLDP ghosts and BGP sessions keep their fixed look. A device's or band's
Cyclical arcs the cables it has to and draws the rest Bendy, as the view's
does; only a link's own Cyclical always arcs. On **Default**, a link's panel
says where its line comes from: *Bendy (from leaf-3a)*, *Elbow (from band
Leaf)*. The exports draw each cable as its line resolves.

### Link labels

**Labels** in the Display popover picks what the links carry - **Subnets**,
**IPs** and **Ports**, all on by default. The choice is part of the view,
and of the link (`labels=`).

- **Ports** - each cable's port name sits **on the cable**, which breaks for
  it: out of the nub the line runs a few pixels, stops for a small gap, the
  name, a gap, and runs on. So when many ports sit side by side, each name
  is plainly on its own cable. It reads along the line, turned to stay
  upright (a line within 10° of vertical reads bottom to top). On an Elbow
  or Straight line in Detailed the name sits on the straight run out of
  its nub, and the planner makes that run long enough for it before the
  cable bends; in Simple a line that is one cable carries its names on its
  own run, once it has parted from the other lines leaving that side. On a
  **Bendy** line the names and addresses follow the curve, letter by
  letter, over a gap that bends with it - never upside down, and only
  where the curve bends gently under them - and the curve is drawn exactly
  as with labels off. Names on neighbouring cables out of one row of nubs
  stagger along their curves where they would meet, and a cable crossing a
  curved label steeply passes under it (the gap breaks it there).
- **IPs** - each end's full address in the subnet the two ends share, the
  same way on the same cable, after its port name (a dual-stack end shows
  both, one after the other, IPv4 first). They may sit anywhere along their
  end's half of the cable - all of it when the other end has no labels -
  nearest the port name first. Where the run does not fit anywhere, the
  IPv6 address goes and the IPv4 stays; an address is never cut.
- **Subnets** - the shared subnet as the chip on the middle of the line
  (both, stacked, on a dual-stack link; under a bundle's count).

The gaps are the canvas's own color, in the light and the dark theme, and
the page's white in every export. The gap is cut to the text's exact width,
so it stays even on both sides at every zoom; on a faded line (while another
is hovered) only the text fades, and the break stays. A hovered or selected
link's chip sits over its raised line. Which labels exist:

- Only a subnet both ends of a cable sit in counts, and only a link-sized
  one: /24 or smaller for IPv4, /64 or smaller for IPv6. A larger shared
  subnet is a LAN and gets no labels.
- A LAG's address, on the aggregate, is shown once. A breakout gets a
  subnet per leg (one that every leg shares goes on its trunk, once) and the
  shared port's addresses on its trunk.
- The addresses load with the map only while Subnets or IPs is on
  (`include=link_ips`), and only the ones you may see: without permission to
  view IP addresses - or with none recorded - there are no subnet or address
  labels, and no error. The cable's panel lists every address of each end,
  and the subnets they share.
- Labels are best effort, placed in order: port names, then each end's
  addresses, then the subnet chips - a chip moves along its line (or beside
  it) round the end labels, never the other way. One with no free stretch
  of its line, clear of the cards, the other labels and the other lines, is
  left off (the nub's tooltip and the panel still name the port). With
  Ports off the cables carry no names.

### Port names {#port-names}

**Port names** in the Display popover picks what a port is printed by on
the Diagram and the Hierarchy: its **Name** (the default), its **Label** or
its **Description**. It changes the Hierarchy's port chips, the Diagram's
port names on the cables (Detailed nubs and photo ports), and the same text
in every export (SVG, PDF, PNG, draw.io) and the topology report. A port
whose chosen field is empty prints its name, so a patch panel whose front
ports carry a description ("Desk 12", "Uplink to core") reads by what is
plugged in, and the ports without one keep their names.

- **Per device.** A device can choose for itself: **Port names** on the
  device's edit form (Topology card) or in the map's right-click **Card
  lines…** dialog - **Inherit** (the default) follows the map, **Name**,
  **Label** or **Description** wins over it on every map. The order is
  *device, then the map's choice*; there is no tenant-wide default, so a
  map with no choice prints names. Through the API it is the device's
  `topology_port_name` (`name`, `label`, `description`, or blank to
  inherit); a clone carries it.
- **Long text** is cut with … - at the chip's width on the Hierarchy, and
  at the same width on the Diagram's cables. Hover a port (a chip, a nub or
  a photo port) for its name and the whole text, `Gi1/0/1 · Uplink to
  core`.
- The name stays what the map goes by: cables keep their ports, a hidden
  line stays hidden, and a cable's hover and panel still name both ports.
- The choice is part of the view (`filters.portName`), remembered by this
  browser on *No view*, and part of the link (`portname=`).

### Photo nodes

**Draw as ▸ Photo** in the Display popover draws each device as its device
type's **front photo**, with every cable landing on the port it is plugged
into - the picture you would take of the rack, wired up. **Card** is the
default. Right-click a device for **Show photo** or **Show card** to draw
just that one the other way; the choice is kept with the view (one undo
step, marks the view **Edited**) and the view's own choice is in the link
(`face=photo`). The item is named for how the device is drawn now; for a
device whose type has neither a photo nor a faceplate, *Show photo* is
greyed out (it would change nothing).

- **What it needs:** a front photo on the device type, with its
  [photo ports](../dcim/device-catalog.md#photo-ports) marked. Markers
  match the device's ports the way its faceplate matches them - the stack
  member number, a renamed port's marker key, then its name - and a
  device's own marker layout wins over its type's.
- **To scale:** every photo is drawn at one scale, a 19-inch device 480 px
  wide (a half-width type half that), at the photo's own proportions. The
  device's name is a caption under it, its card lines and the status pill
  after it, with no card fill.
- **Role badge:** a photo has no card fill, so its role is a badge in the
  role's colour right after the name, before the other lines - on screen
  and in the SVG, PNG and PDF; in draw.io a small coloured label in the
  caption. It wraps with the name (the name is never cut). It shows by
  default: on Danbyte's built-in [card lines](#card-lines) a photo always
  carries it. Card lines chosen on purpose - on the device, the saved
  view, the role, the tenant or the deployment - are followed: the badge
  shows only when they list **Role**. A photo without the badge shows no
  role colour, and the legend leaves out the roles only such photos
  carry. A single device drawn as its photo on a card map follows the same
  rule.
- **Own size:** a device that is not rack gear - a DIN-rail switch, a
  desktop firewall - can be drawn at its photo's own size instead: its true
  size against a 19-inch device when the photo is
  [calibrated](../dcim/device-catalog.md#photo-ports), else the size saved in
  the photo editor (*Use this size everywhere*), else the upload size. **Topology photo size** - *Rack width* or *Own size* - is set on the
  device (Photo size, under Topology card), its device type or its role; the
  device's own setting wins, then its type's, then its role's, and with none
  set a photo is drawn at rack width.
- **Cables on their ports:** a cable starts at its port's marker, runs
  straight up or down (its lead, drawn over the photo but under the nubs
  on the image's edge, which stay on top of every line) - towards its far
  device when that lies above or below the photo, else to the nearer
  edge; on a map where that makes more lines cross than every port
  leaving by its nearer edge would, all of them do that instead (a map of
  up to 600 links is planned both ways) - and from there is routed like
  any other line - elbows round
  the photos, the photo it leaves included, in their own lanes. The port a
  line lands on has a thin outline; the port name sits on the cable just
  past the photo's edge. This holds in **Simple** too: the photo is the
  detail, so each cable to a photo keeps its own port rather than meeting
  at the side's midpoint - and, being one cable each, those lines carry no
  `2x` count (a LAG keeps its name). A Straight or Bendy line from a port
  that faces away from its far end (a port on the top edge cabled to
  something below) never runs back across its own photo: it goes out past
  its port name, turns round the side of the photo - on past its other
  edge when the far end lies behind it - and runs straight (or bends) on
  from there. Ports leaving one edge that way nest without crossing.
- **Cables to: Ports or Edge.** With photos on, **Cables to** in the
  Display popover picks where the cables meet a photo. **Ports** (the
  default) is the above. **Edge** leaves the ports alone - none is outlined -
  and treats the photo like a card: in **Simple** every line on a side meets
  at that side's midpoint (a pair's cables fold into one line with its
  `2x` count again); in **Detailed** each cable leaves its own nub, spread
  along the side facing its far end - a lane apart, closer to the corners
  on a short side - with its port name and addresses on the line past the
  nub. The sides are the image's own; a line off the
  bottom runs down past the caption, which steps aside for it. Right-click
  a photo for **Cables to edge** or **Cables to ports** to set just that
  device the other way (kept with the view, one undo step). The view's
  choice is in the link (`anchor=edge`) and saved with the view.
- **Ports in one column:** a lead never runs over another cabled port.
  When two cabled ports sit one above the other, each keeps to its own
  edge - the top one up, the bottom one down - as the cables leave a real
  switch.
- **Breakouts on photos:** a breakout whose shared port faces away from its
  far devices keeps the one-trunk look - the trunk goes round as an elbow
  to a junction just short of the far devices, on the side their ports
  face, and the legs there are short.
- **The caption** is one line under the photo: the name in bold, then the
  device's [card lines](#card-lines) in small muted text, each after a
  `·` (`DK-NRVI-OTA-A3-001:1 · 10.196.227.1 · SN FOC1234`), then the pill.
  The lines and the pill follow the card's rules - the device's own list,
  else the view's, the role's, All devices - so **Name only** there gives
  a caption of just the name. Photo maps made before captions carried card
  lines show them too (the built-in list is IP, Loopback and Serial); give
  the view **Name only** lines for captions of just the name. A line is
  shown whole or not at all - never an address cut in two; only a value
  too long to fit whole beside the name, with no lead in the way, is cut.
  `· …` at the end says some lines were left off; hover a cut caption for
  all of it. The name itself is never cut: one wider than the photo wraps
  onto more rows from the photo's left edge, the lines and pill after its
  last row, and the node is that much taller; one no gap between the leads
  holds starts in the widest gap and runs on over the leads. Lines never
  make the photo taller, so nothing moves when a line changes. The caption
  sits at the left under the photo, or steps
  right past the leads running down through it to the first gap that
  holds:
    1. the name, the pill and every line;
    2. else the name, the pill and the most whole lines any gap holds;
    3. else the name and the most whole lines, the lines using the
       monitoring pill's room - a pill that shows wins it back, and the
       lines it pushes out move to the hover (a status pill always shows,
       so its room is never lent);
    4. else the name and the pill, the lines getting what is left - the
       monitoring pill's room too, until it shows.
- **What stands in** (never artwork made up for the map):
    1. the photo with its port markers;
    2. the photo without a marker for a port - that cable lands on a short
       grey tab on the photo's top or bottom edge, facing its far end;
    3. no photo, but a schematic faceplate for the type - drawn on screen,
       its ports as those tabs (its drawing has no port positions to land
       on); a file draws it as the device's card;
    4. neither - the normal card.
- **Layout:** photos are wide and short, so a photo map opens **Top to
  bottom** (Arrange ▸ Layout), its devices in rows like a rack, unless
  its saved view has a layout of its own or the link names one (`dir=`).
  Photos laid out left to right keep room above and below them for the cables and
  their port names. Switching the view between Card and Photo lays a map
  laid out automatically out again once the photos have arrived, and fits
  it to the screen. Showing one device's photo or card, or photos arriving
  on a map already on screen, moves nothing else: the camera and every
  other device stay where they are, and whatever the photo now covers
  moves out of its way (a saved arrangement does the same).
- **Performance:** photos load with the map only while some device shows
  one (`include=photo`). Far out - below 35% zoom on a map with 24 photos
  or more, 12% on a smaller one - each photo is drawn as a box, edged and
  tinted in its role's color (neutral without a role). On a
  map of 200 devices or more only the photos in view are drawn, as with
  cards.
- **Exports:** a photo that will not load when a file is made (a network
  blip) is asked for once more, then drawn as the device's card - and a
  note says how many were, so the file can be made again.

### Virtual chassis stacks

A switch stack is drawn as one thing. The members of a
[virtual chassis](../dcim/virtual-chassis.md) stand together in a grey
frame, packed a few pixels apart, with a slim strip carrying the chassis'
name along the frame's side - by default down its left side when the
members stand top to bottom, across its top when they stand left to right,
or on whichever side you pick for it. The strip is at least as long as the
chassis' whole name: a frame whose members are shorter grows along the
strip, the members kept in its middle. Click the
name to open the chassis; drag the strip (or any member) to move the stack,
members and all. Hover the strip for its member count and the cables
between members.

- **Which chassis stack:** every chassis with two or more members on the
  map, and every chassis [placed on a hand-picked map](#building-a-diagram)
  even with one. Not on a map grouped by site or location, or a trace map.
  Members stand by their member number, those without one last by name.
- **Display ▸ Virtual chassis:** *Off*, *Top-down* or *Left-right* - how
  the chassis on the map stack unless one has its own setting. Saved with
  the view and in the link (`stack=`). A map not arranged by hand yet
  stacks them top to bottom; a view arranged before stacks existed (on the
  Diagram, or on Wiring or Flat) keeps its arrangement until this is turned
  on. A saved view goes by its own arrangement, so it opens the same in
  every browser.
- **Each chassis on its own:** select a stack for *Top-down*, *Left-right*,
  the name's side (*Name on top*, *at bottom*, *on left*, *on right*),
  *Unstack* and *Open virtual chassis* in the toolbar above it, or
  right-click it (or right-click a member ▸ *Virtual chassis*) for the same
  (the side under **Name**) and *Hide stack*, which hides every member.
  *Unstack* draws that chassis' members apart on this view; picking
  *Top-down* or *Left-right* on a member stacks it again. Move the name to
  the side no cables leave by and they never cross it. Each is one undo
  step, saved with the view, and the exports draw the name where the map
  does.
- **Members follow the chassis:** the map shows the chassis as it is when
  it loads. A member added to the chassis joins the stack, one removed
  leaves it, and a hidden member drops out of it. A chassis placed on a
  hand-picked map brings its members with it.
- **Sizes:** cards in a top-to-bottom stack are as wide as the widest, in
  a left-to-right stack as tall as the tallest. Photos keep their own size,
  lined up on their left edges (or tops), each with its caption.
- **Cables:** a member's cables leave by its outer sides, never by a side
  facing another member: a top-to-bottom stack takes them on its members'
  left and right sides (and the top of the first, the bottom of the last),
  a left-to-right stack on their tops and bottoms. A Cyclical cable to a
  member is drawn Bendy. Photos taking their cables on their ports keep
  their leads running up or down, so a top-to-bottom stack of such photos
  leaves a lead channel between members. The cables between two members of
  one stack - stacking cables, a peer link - are not drawn: the frame stands
  for them.
- **Where it stands:** the arrangement keeps the frame's place; its members
  are packed round it whatever size they are drawn at, so a chassis gaining
  a member grows where it stands and what it now covers moves out of its
  way. A map arranged before it stacked puts the stack where its members
  stood on average. Layer bands sort and carry a stack as one card, by its
  master's role.

### PLC stations {#plc-stations}

A [station](../dcim/stations.md) - a PLC and its modules - is drawn as one
card: its controller's, with a **Station** line (*Line-2-PLC · 6 modules*).
The modules' cables end on that card, their ports named
`<module>/<port>`, and a cable between two of the station's own parts is
inside it. Click the card for its panel: the station and the modules, by
slot, each linking to its device.

**Display ▸ Station modules** draws the modules as cards of their own
again. It is off by default, saved with the view and in the link
(`modules=on`), and offered where the map has a station.

- A station is folded only for a user who may view it, and only the
  modules they may view as devices are on the map or in the count.
- A station whose controller is not on the map, or is drawn in a stack or
  cluster frame, is not folded.
- A focused module keeps its own card, and a hand-picked map shows what was
  placed.

### Grouped clusters {#grouped-clusters}

**Display ▸ Group clusters** draws the hosts of each
[cluster](clusters.md) as one card - the cluster's name and *N hosts* -
the way a switch stack is drawn as one thing. It is off by default, saved
with the view and in the link (`clusters=on`), and offered on the Diagram
(not on a map grouped by site or location, or a trace map) to a user with
view on clusters.

- **Which devices are hosts:** a device whose **Cluster** is set, and a
  device running the cluster's VMs - the same hosts the cluster page's
  **Hosts** tab lists. A device with a cluster of its own counts for that
  one; one hosting VMs of several clusters counts for the one most of its
  VMs run in (then by name). A cluster groups when two or more of its hosts
  are on the map.
- **A virtual chassis wins:** a device that is both a member of a virtual
  chassis and a cluster host stays in its
  [chassis' stack](#virtual-chassis-stacks), never in the cluster's card or
  frame. A device can stand in one frame only, and a chassis is one
  switch - one control plane - where a cluster is a group of separate
  hosts. Its cables to the cluster's other hosts are drawn to the card like
  any other.
- **The card:** its lines are counted - one line from the card to each
  card its hosts are cabled to, labelled with the number of cables (*4x*),
  as a map grouped by site counts the cables between sites. Click a line
  for the count and the cable types. The cables between two of its hosts
  are not drawn; the panel counts them. Lines laid over the cables (LLDP,
  BGP, dependencies, circuits) move onto the card. A card takes its hosts'
  role, site and location when they all share one, so Levels and bands
  place it where they stood. Click the card for its panel - its hosts on
  the map, *Open cluster* and *Expand*.
- **Expand and collapse:** double-click the card (or its panel's *Expand*,
  or right-click ▸ *Top-down* / *Left-right*) to open it into a frame round
  its hosts, drawn exactly as a virtual chassis' stack: the strip carries
  the name and the host count and opens the cluster, the toolbar turns it,
  moves the name and *Collapse*s it back into its card. Each is one undo
  step, saved with the view. The card and the frame share one place on the
  arrangement (`cl:<id>`), so either stands where the other did.
- **Who sees what:** a cluster groups only for a user with view on it, and
  only the hosts they may view as devices count. Without view on clusters
  the toggle is not offered and the hosts are drawn apart.
- **Exports:** an open cluster's frame is in every file the way a chassis
  stack is - a frame with its name on the strip, linked to the cluster, a
  swimlane in draw.io; a collapsed cluster is a card with its counted
  lines.

## Routing view {#routing-view}

The **Routing** tab (`?tab=routing`) draws how the network routes rather
than how it is cabled. It takes the same device set as the Diagram - the
**Filters**, a focus, a hand-picked map, a saved view - so one view can be
exported as "Core - physical" on the Diagram and "Core - routing" here.

**Routers.** A card is a device or a VM that runs a routing process (a BGP,
OSPF, IS-IS, EIGRP or LDP instance, or a static route) that you may view,
or a device at the far end of a BGP session or a static route's next hop
from one; such a far end has a dashed edge. Cards are the Diagram's: the role's color, the name bold and
never cut (see [Names are never cut](#diagram-view)), and under it the
card lines - by default the **router ID** (`RID 10.255.0.1`), the **ASNs**
(the local AS of each BGP instance, each AS once: an AS the global table
runs is just `AS65100` even when its VRFs run it too, an AS only VRFs run
names them, `AS65200 (VRF red)`; the router's panel lists every table,
`AS65100 (global, VRF TENANT-A)`)
and the **loopback** (the global table's address on an interface named
`lo`/`Loopback…`, or one whose IP role is *Loopback*; IPv4 first). The
header's **Simple | Detailed** switches between the name and its AS only,
and every line; **Display ▸ Card lines** picks the lines (Role, Router
ID, ASN, Loopback, Site, Primary IP, Status). There is no photo face: this
is a logical picture. The router ID is the global table's, BGP's first.

**AS boxes.** The cards sit in one box per local AS - the iBGP domain -
titled with the AS number and the first line of the ASN's description
(`AS65001 · Core`). A router with BGP in several tables sits in the box of
its global table's AS (else its lowest); a far end with no BGP of its own
sits in the AS its sessions name. A map never arranged is laid out
**By AS**: each box holds its routers in rows by role (in the
[Levels](#levels-role-tiers) order), the boxes packed left to right, the
routers in no AS after them and the provider networks in a row below.
Boxes are zones: move one by its title bar and the cards inside it go with
it; resize it from its corners; rename, recolor or delete it from its
toolbar or right-click menu. **Add ▸ Zone** draws a zone of your own.
**Arrange ▸ By AS** lays everything out by AS again, keeping each box's
name and color and the zones you drew; **Arrange ▸ Reset layout** drops
the arrangement and lays the map out By AS on the fly. Dragging a card or
a box keeps the whole arrangement - every card and box - as one undo step.

**Lines (layers).**

| Layer | Drawn as | Label |
|---|---|---|
| **eBGP** | solid and thick, one color per AS pair | `AS65001 ⇄ AS65050`, then the address families (`v4`, `v6`, `vpnv4`, `evpn`…) and the VRF |
| **iBGP** | thin; from a route reflector to its client, an arrow at the client | the families, `RR client` and the cluster ID - only when there is more to say than IPv4 unicast |
| **OSPF** | dashed, teal | `area 0` (`area 0 ⇄ 1` when the ends differ), `v3` for OSPFv3, `2x` for several links, the VRF; under it `cost 10 ⇄ 20` when the costs each way differ |
| **IS-IS** | dotted, purple | the level (`L1`, `L2`, `L1-2`; `L1 ⇄ L2` when the ends share none), the metric (`metric 10`, or each way when they differ), the VRF |
| **Static** | thin, an arrow from the route's router to its next hop's | `12 routes`, the VRF |
| **Circuits** | dash-dot in the circuit type's color, to the [provider network](#provider-networks) the router is cabled to | the circuit ID |
| **Cables** | faint, one line per pair of routers cabled together (through patch panels) | `2x` for several cables |

A BGP line stands for every session between two routers in one table:
both ends' sessions fold into it, and a session defined on one end only is
marked *One side only* in its panel.

An **OSPF** or **IS-IS** line is an adjacency: an interface of the
process on each router, joined by a cable - walked through patch panels as
the Cables layer does, an aggregate's members counting for the aggregate -
or, where the interface is not cabled to one of the process, sharing a
subnet with it (their addresses in one network; host routes don't count).
Both ends run in the same table (and, for OSPF, the same version). One
line stands for every adjacency between two routers in one table and area
(OSPF) or level (IS-IS). A **Static** line runs from a route's router to
the router (or any device or VM of the map's set) its next hop is an
address of - looked up in the route's next-hop table when it leaks, else
its own; one line per pair and table. Several lines between the same two
cards run side by side.

**Line labels.** A label never sits on a card or on another label. Lines
inside one AS box that would all say the same thing - every leaf's
session to the route reflectors `evpn · RR client · cluster 10.255.0.0`,
every IS-IS adjacency `L2` - lose their own label and the **Legend** says
it once for the box, with the line's look (`AS65100 · iBGP · RR clients
of spine1, spine2 · evpn · cluster 10.255.0.0`, `AS65100 · IS-IS · L2`);
a line that says something different keeps its label. Each label left
sits on its own line at the first free spot - the middle, then a little
either side, then nearer the ends - clear of the other lines if it can,
else with them passing under it; of two lines side by side (a session
and an adjacency between the same two cards) each takes its label on its
own side. A label with no free spot is left off the line. Hovering or
selecting a line shows its whole label, and its panel has the same
facts. The exports place every label where the canvas does.

Cables are off until you switch them on; each
layer's eye in the **Objects** sidebar (and **Display ▸ Layers**) switches
it, saved with the view, and a line's own eye hides that one line. A layer
you may not see is not offered.

**VRF.** **Display ▸ VRF** picks the table the routing lines are drawn
for: **All tables** (the default when none is picked, so a view saved
before the picker shows what it always did), **Global**, or one of the
VRFs the map's processes and routes run in (each in its color). Global or
a VRF narrows every routing layer - eBGP, iBGP, OSPF, IS-IS, static - to that table; a VRF
also keeps the global table's VPNv4/VPNv6 BGP lines between two routers
that run it (the PEs' transport), so an L3VPN shows its PE-CE eBGP and
the VPN iBGP between its PEs. Circuits and cables belong to no table and
always show. The pick is in the URL (`?vrf=global` or `?vrf=<id>`) and saved
with the view (`filters.routing.vrf`).

**Checks.** **Display ▸ Checks** (off by default, saved with the view as
`filters.routing.checks`) puts a **Checks** chip over the map, its count
on a badge, and draws the lines it names over a red halo. Its list:

| Check | When |
|---|---|
| One-sided session | a BGP session only one of its two routers defines |
| AS mismatch | a session's remote AS is not the peer's own AS (its local AS on the line, else the AS its BGP instance in that table runs) |
| Area mismatch | the two ends of a cabled OSPF adjacency are in different areas |
| Hello/dead mismatch | the two ends of an OSPF adjacency set different hello or dead intervals (both set) |
| MTU mismatch | the two interfaces of an OSPF adjacency have different MTUs (both set) and neither ignores MTU |
| Level mismatch | the two ends of a cabled IS-IS adjacency share no level |

An item clicks to its line and opens its panel. Checks only read; they
change nothing and are not compliance rules.

**Panels.** A router's panel lists its role, status, site, router ID, ASNs,
loopback and every routing process (`BGP AS65001`, `OSPF · VRF red`,
`Static · 12`), with **Open device** (or **Open VM**) and **Focus**. A BGP
line's panel names its kind, the two ASes, the families, the VRF and the
route reflector (with its cluster ID), then one section per session:
the session (a link), its status, **Peer group**, **Policy in** and
**Policy out** (each a link to the [routing policy](routing.md)), a
family's own policies and maximum where they differ, **Max prefixes**
(with its threshold and restart or warning only, `1000 · 75% · restart 5 min`),
**BFD** (its profile, linked), **Keepalive / hold** and the instance's
**RPKI** caches - each as the session ends up with it (session, then peer
group, then instance). A catalog row you may not view is left out. A
circuit's and a provider network's panels are the Diagram's; a cable
line's lists its cables. An **OSPF** or **IS-IS** line's panel names the
area (or level) and VRF, then one section per adjacency: how the two
interfaces meet (the cable, linked, or the shared subnet), the **Cost** or
**Metric** (each way when they differ), OSPF's **Hello / dead** and
**MTU**, and per end its interface (with *passive* and the network type
where set), **BFD** (its profile, linked) and **Auth** - the
authentication kind and the keychain's name, linked; the key itself never
shows. A **Static** line's panel lists its routes (each a link, with its
next hop and distance) - the first 25, then *and N more*. A line the
Checks name shows its items as badges. Monitoring has no link to BGP
sessions, so a session's panel shows no monitoring state.

**Objects sidebar and legend.** The sidebar lists the **Layers** first
(each with its eye, its line swatch and its lines), then the **AS boxes
and zones** (click to frame one), then the **Routers** by AS, each with an
eye; *Show all* brings back what was hidden. **H** hides the selected card
or line, **Shift+H** shows everything. The **Legend** keys the layers drawn
and each AS pair's color, then what the lines of each AS box share
(see *Line labels*).

**Saved views.** A view keeps the Routing tab's arrangement apart from the
other tabs' (`positions_by_style.routing`, `zones_by_style.routing`) and
its display (`filters.routing`: card mode, layers, card lines, VRF,
Checks), with the same Save, Undo, Redo and leave guard. The URL
parameters are the Diagram's (`site`, `role`, `status`, `tag`, `device`,
`depth`, `devices`, `view`, `q`) plus `vrf`. A focus (`device`, `depth`)
follows every routing line drawn - BGP, OSPF, IS-IS and static.

**Export.** The second bar's [Export](#export) draws the tab as **SVG**,
**PNG**, **PDF**, **Print** and **draw.io**, titled *Routing topology*
(the view's or site's name joins the filters line and the file name): the
cards, the AS boxes, each line in its layer's look with its label where the canvas puts it, the
route reflector's and static routes' arrowheads, and the legend. In
draw.io each routing layer is a layer of its own - *eBGP*, *iBGP*,
*OSPF*, *IS-IS*, *Static*, *Circuits*, *Cables* - to switch on and off
there too.

**Who sees what.** A card needs view on the device (on the VM for a VM)
and shows only the processes you may view; a line needs both ends on the
map and, per layer, view on BGP sessions (eBGP, iBGP), on OSPF
instances and OSPF interfaces (OSPF), on IS-IS instances and IS-IS
interfaces (IS-IS), on static routes (Static) or on circuits, provider
networks and sites (Circuits). A missing grant hides that layer, never the
map. A keychain, BFD profile or OSPF area is named only with view on it. See [Routing topology API](#routing-topology-api).

## Big graphs

These keep a large map legible:

- **Zoom declutter** - zoomed out, edge labels hide; further out, port text
  hides too, so the map reads as clean boxes and lines. Zoom in and the
  detail returns; **hovering any line always shows its full name** - cable,
  media, speed, and endpoints - at any zoom, in every view. Hierarchy on a
  graph over ~60 devices offers the Diagram, which scales better.
- **Per-cable lanes** - the gap between two tiers sizes itself to the number
  of cables crossing it, and each cable rides its own lane, ordered to
  minimize crossings - no more overlapping combs.
- **Cards slide off cable runs** - a card the layout happened to drop on
  another pair's straight cable nudges sideways just far enough to clear it,
  when a small move does clear it without overlapping anything;
  hand-placed (pinned) cards are never moved.
- **Group by site / location** (Display popover) - the graph aggregates to
  **one card per site** (or location): its device count, its biggest
  roles as their badges with the number of each (hover one for its full
  name), and one edge per group pair labelled with its cable count (click it
  for the cable types). **Double-click a group** (or its panel's *Open group*) to
  drill into that group's device view; the header chip pops back out.
  Levels and focus pause while grouped. Devices without a site collect
  under *Unassigned*. A grouped map costs about as much as its number of
  groups, however large the tenant.
- **Large tenants open grouped** - with more than 500 devices you may see,
  *No view* opened bare (no view, focus, device set, site, location or
  grouping in the address) opens **grouped by site** instead of loading
  every device; the map waits for the count first. Pick *None* under
  **Group by** to open ungrouped from then on: a grouping chosen there is
  remembered per browser, and a saved view keeps its own.
- **The Diagram is built in the background** - its layout and line
  planning run in a web worker, so a big site never freezes the page: the
  map shows the loading spinner while the first build runs, and keeps the
  last layout on screen (with the spinner at the top) while a new one is
  built after a change of mode, line or labels, or re-routed after a drag.
  Search dimming and the focused card are applied on the page and need no
  rebuild. The worker loads the app's own Inter font and measures text on
  an offscreen canvas, so its cards and labels are sized exactly as the
  page would size them; it waits for the font before the first layout, so
  a map opens as *Reset layout* would draw it once fonts are loaded. A
  browser without workers (or one that fails to start it) builds on the
  page as before.
- **Diagram work is reused** - the Diagram ranks a map's devices once:
  switching Simple / Detailed, the line type or the labels lays the same
  cards out again without ranking them anew. A drag re-routes only the
  elbow lines whose way the moved card was, or now is, in, and a port name
  crowded off the start of a straight line jumps past whatever surely
  blocks it instead of trying every step. The picture is the same as a
  full re-plan; it just arrives sooner.
- **Layouts rank fast** - every view sorts its cards into ranks with the
  layout library's own network-simplex method, run on flat arrays: it makes
  the same choices, so every card lands exactly where it did, but a
  2,400-device site ranks in a fraction of a second instead of seconds.
- **A big minimap is one picture** - above 500 cards the minimap paints its
  cards on a single canvas instead of drawing each one as a shape; it pans
  and zooms the same. A card too small to see there is still drawn a
  screen pixel across (a selected one two), so a big site's minimap shows
  where everything is.
- **Devices with no cable are packed apart** - in the Diagram's automatic
  layout, devices with no cable at all (spare stock, servers not cabled
  yet) are laid out in a compact grid under the wired map instead of
  spreading it over far rows: one group per role, alphabetical with *no
  role* last, each group's devices by name, the block at least as wide as
  the map. A device placed by hand stays where it was put; with Levels on
  each keeps its role's tier. On the 2,400-device test site (1,600 not
  cabled) the Simple map went from about 71,000 x 119,000 px to 27,000 x
  33,000 px, and its layout from 1.8 s to 1.2 s.
- **A map too big to fit opens on part of it** - a site whose whole map
  would need less than 5% zoom (the least there is) opens on the focused
  device, else the one with the most cables, with the devices cabled to it
  and the nearest other cabled devices that fit on screen with it (at 30%
  zoom or closer, so the card names read, and on a photo map so the photos
  are pictures) - never the devices nothing is cabled to, packed under the
  rest - and a **Partial map** chip at the top left (its ⓘ says to search
  or focus a device for the rest). The fit button does the same; the chip goes as soon as you
  move the map.
- **Only the cards in view are drawn** - above 200 cards the Diagram hands
  each card (or photo) over with its size, so the page draws the cards in
  view and the rest as you pan to them, instead of drawing every card once
  just to measure it.

A collapsible **Legend** in the map's corner explains the line styles for
whichever view is active (the Logical view keys its own roles, rails and
legs); its open/closed state is remembered per browser. On the Diagram
and the Hierarchy it lists the roles on the map as their badges, and the
monitoring pill when a card can show it. With **Color by** on *Type*
or *Speed* it keys the cable types on the map, or the speed tiers of the
cables on the map, as short lines in their colors; on *Cable* or *Status*,
or when no cable has a type or a speed, it says so in one line
(*Color by cable*). Its **Hide legend** button folds it to a small
**Legend** chip, which opens it again. The legend is solid, so nothing on
the map shows through it, and a fit (opening the map, **Fit view**, a new
layout) keeps the map clear of it: above it on a wide map, beside it on a
tall one. Clicking a cable draws it emphasized in the accent color while
its panel is open. In dark mode the maps' accent - a selected line, a
trace's run, the card a map is about - is a lighter blue than the app's
buttons, and the plain lines a lighter grey, so both stand out on the dark
canvas.

### Trace maps and a device's map {#trace-maps}

A cable's or interface's **Trace** tab shows the run two ways: the flat
end-to-end path strip on top, and the trace map below, headed **Trace**.
The trace map is drawn as the Diagram draws this page, Detailed with
**Elbow** lines: each traced device a card in its role's color with its
[card lines](#card-lines), every cabled interface a nub with its port name
and addresses on its own cable, and the subnet a cable carries on its
chip. The cards stand in the order the run reaches them, from the traced
port (a cable's trace: from one end of its run), so a patch panel is a
dashed card between the two ends of the run, with a nub on each front and
rear port the run uses: the run comes in on one side and leaves on the
other. Its other cables are left out. The traced cables are drawn thick
and animated in the accent color, a
breakout as one trunk splitting into legs, and on an interface's trace
its own device is outlined. **Left to right** or **Top to bottom** turns
the map, and **Export** saves it as PNG, SVG, PDF or draw.io, or prints
it (see [Export](#export)). A run that dead-ends before it reaches a far
port carries an **Incomplete** badge, here, in the trace dialogs and on a
device's runs; an uncabled port says *Not cabled.* The interface
**Overview** also carries the end-to-end path on the right.

These maps, a device's Map tab and a
[tunnel's map](vpn.md#tunnel-map) leave out the overview in the corner,
which would cover a small map's cards. They open no closer than a little
over life size, so two cards stay cards, and keep the foot of the map
clear of the chips there. Their **Legend** waits on its chip in the
corner: it keys the roles on the map, the monitoring pill when a card
shows it, and only the lines the map draws - the traced run, the dashed
patch panel and a tunnel's dash-dot line among them. Whether it is open
is remembered apart from this page's legend.

Port names in a path strip that resolve to a real interface are **clickable** (pointer cursor) - jump straight to the interface. The device card lists its first five runs with a **Show all** toggle.

**Viewing a patch panel** shows the *whole* run drawn **through** it - the panel
sits mid-path (highlighted as "you are here", with its front/rear ports) and the
real endpoints appear on either side - rather than a fragment that starts at the
panel. Each physical run appears once (the front- and rear-port views collapse
to a single strip).

Every **device page** carries the same language: its Topology card defaults
to **Paths** - one flat end-to-end strip per cabled port (linked chips,
panels crossed `front ⇄ rear`, segments in the cable's color) - with a
**Map** tab for the 1-hop neighbourhood, drawn as the trace maps are with
this device outlined and its LLDP links seen with no cable dashed, and
**Open in Topology** jumping here focused. That choice is on the address (`?sub=map`), so a link can open
the device straight on its map. The **cable page** hero draws its own run the
same way. Site and location pages have a **Topology** button that opens this
map scoped to them.

## Reading the map

The Diagram's cards and lines are described under
[Diagram view](#diagram-view); the trace maps and a device's Map tab draw
the same cards and lines. A Hierarchy card's header is the same card:
its role's color, the name bold, its card lines, and the monitoring or
status pill only when the card lines list it; a selected card is outlined.
On every map:

- **Cards** - clicking a card **spotlights** it - everything not directly
  cabled to it fades until you click empty canvas. **Double-clicking** a
  card opens its device page. Patch panels get a dashed border. A
  Hierarchy card's port chips show the full port name.
- **Edges** - solid lines are cables; a **long-dashed** line is a collapsed
  end-to-end run (labelled `via <panel>…`); a short-dashed *italic* line is an
  **LLDP ghost** - SNMP saw the adjacency but no cable exists (click it to
  materialise one). On a Hierarchy card `Nx` marks a breakout/trunk
  carrying N pairs; the Diagram draws a breakout as one trunk splitting
  into legs (see [Diagram view](#diagram-view)).
- **Hover** an edge and it thickens while every other edge fades - the only
  way crossings stay readable in a dense mesh.
- **Click** a card or an edge for a detail panel (see below).

### Detail panels

Clicking something on the map opens its panel in the top-right corner. Every
panel has the same layout: the name and a close button, the details as rows,
the longer parts under small headings, and the actions at the foot - *Open
device* or *Open cable* first (it leaves the map for that page), then what
stays on the map.

| Click | Panel |
|---|---|
| A device | **Role** and **Status** as their badges, **Monitoring** (the device's worst check state, when it has checks), **Type**, **Site** (with the location), **IP**, and **Cabled** (cabled ports out of all its ports). *Open device*, *Focus*. |
| A cable | **Type** (as the cable list names it), **Status**, **Length**, **Speed**, **Via** (the patch panels it runs through), then **Line** (Diagram) and **Ports**: each end's port and addresses, and the subnet they share. *Open cable*. |
| A bundle | Titled by its aggregates (`Po1 ⇄ Po10 · 2 cables`) or by its two devices. **Line** (Diagram), then **Cables**: each member with its type, speed and ports, and its own *Open*. |
| A site or location card | **Grouped by**, **Devices**, and **Roles** with the number of each. *Open group* drills in on the same map. |
| The line between two cards | The number of cables and their **Cable types**. |
| A provider network | **Provider**, **Service ID**, and **Circuits**: each circuit id with its site and status. *Open provider network*. |
| A line to a provider network | The circuit id as the title, **Provider**, **Type**, **Status**, **Commit rate**, **Network**, **Site**, **Port** (the device port the site end is cabled to, or *Not cabled*), **Via**. *Open circuit*. |
| A circuit between two sites | The same circuit panel: **Provider**, **Type**, **Status**, **Commit rate**, then **Side A** and **Side Z**, each with its **Site**, **Port** (device and port) and **Via**. *Open circuit*. |

A status left unset has no row, rather than a dash.

## Pass-through tracing

A cable **trace** (on a cable or interface page, and the device Paths strips)
walks *through* a device's internal pass-throughs to find the true far end:

- **Patch panels** - front ↔ rear strand (1:1 by position), both directions.
- **PDUs** - a **power outlet → its inlet** (the outlet names the one inlet
  that feeds it), so tracing a server's PSU cable continues upstream to the
  UPS through the PDU. The reverse (**inlet → outlets**) is *not* walked: one
  inlet feeds many outlets with no way to pick "the" one, so guessing a path
  would be worse than stopping. Console, console-server and aux ports are
  leaves - the trace ends there.

On the **map**, PDUs stay visible as their own nodes (they're only a partial
pass-through); only patch panels collapse away.

A trace map's axis is on the page's own address (`?dir=tb`), so a link opens
it read the way you left it. The same trace inside a dialog keeps its axis to
itself - a dialog doesn't rewrite the page behind it.

## Patch panels

Passive panels are hidden by default - their runs collapse so cables read
end-to-end. **Patch panels** in the Display popover reveals them as nodes between the
cables. A device counts as a panel when its cabled ports are all patch-panel
front/rear ports **or** its device role is flagged **Patch-panel role** (on the
role's edit page) - so you can designate any role (e.g. a fibre-tray role) as
passive. Panel roles are also kept out of the **Levels**, since a panel
isn't a device level.

## Panels: collapsed or raw

**Collapse panels** (on by default) walks front→rear pass-throughs so a
server-to-switch run through two patch panels is **one edge**, annotated
`via panel-a, panel-b`. Untick it to see the raw physical hops with the
panels as nodes - the truth on the wall vs the truth in the racks.

## Provider networks

A circuit that runs from one of your sites to a
[provider network](circuits.md#provider-networks) - an MPLS cloud, a
carrier's fabric - is drawn to a card of its own for that network: a card
with a cloud, its name, how many circuits meet there and its provider.

- **Its color** is the network's own, else its provider's (see
  [Provider colors](circuits.md#provider-colors)): the card is filled with
  it, the text black or white to read on it, like a role-colored device
  card. With no color on either it is the neutral card. The legend keys each
  color - by the provider's name, or the network's when it has its own - and
  the SVG, PDF, PNG and draw.io exports, the topology report and the Routing
  tab's Circuits layer draw the same fill.
Every circuit to the same network meets at the one card, so several sites on
one MPLS service read as hub and spoke, the network in the middle.

- **The line** runs from the device the circuit's site end is cabled to -
  through patch panels, like any collapsed run, with **Collapse panels** off
  from the device the cable lands on - to the network's card. It wears the
  circuit's colour (its type's, else its status's) whatever the colour mode,
  and is named by its circuit id.
- **Grouped by site or location**, the line runs from the cabled device's
  site or location card. An end that is **not cabled** still draws when the
  map is grouped by site: from its own site's card. On the device map, and
  grouped by location (a termination names a site, never a location), an
  uncabled end draws nothing - there is no card to start it from.
- A device left off the map by a filter, the focus or a hand-picked set
  takes its circuits with it; a network with no circuit left is not drawn.
- **Click** the card for the network's panel, the line for the circuit's
  (see [Detail panels](#detail-panels)).
- **Hide** them in the Objects sidebar: the **Provider networks** group's eye
  takes every network card and its lines off the map, a row's eye one
  network. Both save with the view like the other eyes.

You see a network and its circuits only with view on circuits and on
provider networks, and only the circuits whose site end is at a site you may
view - a reader scoped to some sites never sees a card built from circuits
at the others.

## Circuits between sites

A circuit with **both** ends on your own sites - an MPLS or point-to-point
service between NSP1-PE2 and NSP2-PE2, side A cabled to one router's port
and side Z to the other's - is drawn as one line between the two devices.
There is no hub card: the circuit is the link.

- **The line** runs from the device side A is cabled to, to the device side
  Z is cabled to - through patch panels, like any collapsed run, or with
  **Collapse panels** off from the device each cable lands on. It is
  **dashed** (long dashes, apart from a patch-panel run's), wears the
  circuit's colour (its type's, else its status's) whatever the colour
  mode, and is named by its circuit id on the Diagram. It is never folded
  into a LAG or a bundle with the cables between the same two devices.
- **Both ends must be cabled** to devices on the map. An end not cabled,
  or cabled to a device a filter, the focus or a hand-picked set leaves
  off, draws nothing - on a hand-picked map, put both routers on it.
- **Grouped by site or location**, it is a line between the two cards when
  its devices are in different groups, and stays inside the card when both
  are in one, like cables.
- **Click** it for the circuit's panel (see [Detail panels](#detail-panels)).
- **Hide** them in the Objects sidebar: its **Circuits** section lists each
  by circuit id with its two devices; the group's eye takes every such line
  off the map, a row's eye one. Both save with the view.

You see the line only with view on circuits and on **both** devices: when
one end's device is outside your `device.view` scope the line is left out,
so the far device is never named.

## Unknown neighbours {#unknown-neighbours}

**Display ▸ Unknown neighbours** draws what your switches report over LLDP and
CDP and nobody documented (`?unknown=on` in the URL; a saved view keeps the
setting). Off by default: phones and access points can make hundreds.

- Each is a dashed grey card with its name and type, joined to its switch by
  the dashed LLDP line. A box two switches report is one card with two lines.
- A switch with more than four gets one card that counts them, such as
  *14 phones · 3 access points*. Its panel lists them by port.
- Click a card for its address, MAC and ports, and **Add this device**:
  the device form opens filled in, and saving adds the ports and the cable
  too. See [Neighbours](neighbours.md#add).
- What [following neighbours](neighbours.md#follow) found hangs on the unknown
  card that reported it.
- They come and go with **LLDP** in the Objects sidebar, and leave the map when
  you ignore them. A grouped map has none. Neighbours that are devices you
  can't view are not drawn.

## Dependencies {#dependencies}

**Display ▸ Dependencies** draws the
[device dependencies](../dcim/dependencies.md) between the cards on the
map (`?deps=on` in the URL; a saved view keeps the setting). Off by
default, and offered only with view on device dependencies.

- **The line** runs straight from card centre to card centre, over the
  wiring, with an **arrow at the downstream card**: the arrow points the way
  an outage travels. It wears its [medium's](../dcim/dependencies.md#media)
  colour and line style (solid, dashed or dotted); a dependency without a
  medium is a plain grey line. A **peer** link has no arrow.
- **Redundancy groups** ride on the line as a small label, so the upstreams
  that back each other read as a set.
- **Hover** names it: `acc-7 depends on dist-2 · Fibre · group uplinks`.
- Dependency lines never move a card: the layout follows the cables.
- **Hide** them in the Objects sidebar: **Dependencies** is a link family of
  its own under Cables, with a row per dependency and an eye on each.
- Only the dependencies between two cards on the map are drawn, and only
  those you may view between devices you may view. A grouped map has no
  dependency lines, and the exports (PDF, SVG, PNG, draw.io) leave them out.

### What if this fails? {#what-if}

Right-click a device card → **What if this fails?** rings the cards it
affects:

| Ring | Means |
|---|---|
| thick red | the device you asked about |
| red | goes down with it - every upstream of one of its redundancy groups is down |
| dashed amber | loses redundancy - part of a group is down |

Every other card fades. A panel lists the devices that go down and those
that lose redundancy, each a link to its device, with **Plan maintenance**
(a new [maintenance event](maintenance.md#from-a-devices-dependents) with
these impacts). Affected devices that are not on this map are counted in an
*n affected off the map* chip; **Clear** there, or **Close** on the panel,
ends it. The answer is the device page's
[What if this fails?](../dcim/dependencies.md#the-dependencies-tab) - worked
out over every dependency, listing only the devices you may view - and the
item is offered only with view on device dependencies. The Dependencies
layer does not have to be on.

## Hand-picked maps {#building-a-diagram}

A map normally shows whatever its filters match - a **filtered map**. A
**hand-picked map** shows exactly the devices you put on it, where you put
them - "core row", "customer X hand-off" - and keeps them there as the
network grows around it.

**Start from a blank view.** The **New view** button (the page icon beside
the **Views** select) asks for a name and where to start:

- **Blank** - a view with no devices at all.
- **This map** - the devices the map shows now become the view's fixed set,
  arranged as they stand on the Diagram. Not offered for a map grouped by
  site or location, nor for more than 10,000 devices.

The new view opens on the Diagram tab with the device list open. It needs the
add permission on topology views.

**The device list.** **Devices** at the left of the second bar opens it, on
the Diagram and the Hierarchy tab alike (so does **Add ▸ Devices…**): every
device you may see, grouped by role under the role's own badge (fold a group
by its header). Type to search names, models, sites and racks; the filter
button narrows by site, role, type, status, tag and rack. **All** and **Not
placed** switch between every device and the ones not on the map yet. A
device already on the map is dimmed and ticked - click it to find its card.
The list loads once (about 100 KB compressed for 2,500 devices) and is
reused for five minutes; filtering and search happen in the browser.

On the Diagram, **Devices** and **Virtual chassis** at the top of the list
switch it between devices and the
[virtual chassis](../dcim/virtual-chassis.md) you may see (**Add ▸ Virtual
chassis…** and right-click on the canvas → *Add virtual chassis…* open it
there). Each chassis shows its members you may see and their count; type
to search chassis and member names. A chassis already placed on the map is
dimmed and ticked. The kind needs view on virtual chassis.

**Placing devices.** Drag a device from the list onto the canvas and its card
lands where you let go. To place several, click one, ++ctrl++-click
(++cmd++-click on a Mac) more or ++shift++-click a range, then drag any of
them: they land in a small grid from that point, clear of the cards already
there. Double-click a device, press ++enter++ on it, or use **Add** at the
bottom of the list to place the selection in the middle of the screen (after
right-clicking the canvas → *Add devices…*, where you clicked). Cables between
the devices on the map draw themselves - there is nothing to connect. A card
shows muted until the map has fetched it; the camera stays where it is. On
the Hierarchy the card is pinned where it lands, its port chips facing its
peers once it is fetched.

**Placing virtual chassis.** Drag a chassis onto the Diagram, double-click
it or press ++enter++ on it, and it lands as a
[stack](#virtual-chassis-stacks) - its frame clear of the cards there, in
the band row it was dropped in. The map keeps the chassis, not its members:
they come with it as they are whenever the map loads, so a member added to
the chassis later joins the stack and one removed leaves it. A member
already on the map as a device moves into the stack. One undo step, saved
with the view (an unsaved map keeps up to 200 in its link, `chassis=`).

Patch panels cannot be placed while **Patch panels** (Display) is off: their
cables are walked through, so the panel would never appear. The device
list says *Patch panels are hidden* on them.

**Add connected devices.** Right-click a card → *Add connected devices*, or
select it and use **Add ▸ Connected devices**, to bring in everything cabled
to it. On the Diagram each newcomer goes to the free spot nearest the cards
it is cabled to, below them where there is room; if any lands off screen,
the camera widens to show them. On the Hierarchy the newcomers are ranked
by their cabling like the rest of the tab. Members of a placed virtual
chassis are left to their chassis. When everything cabled to it is already on the map,
it says *No new connected devices*.

**Removing devices.** Right-click a card → *Remove from map*, or select
cards and press ++delete++ (or ++backspace++), on the Diagram and the
Hierarchy tab alike. That takes the device out of the view's set, with its
position and overrides; ++ctrl+z++ puts it back. A placed chassis leaves
the same way - its stack's toolbar or right-click → *Remove from map*, or
++delete++ with the stack selected - with its members, frame and look. A
member of a placed chassis stays as long as the chassis does, with its
position and overrides: removing it alone says which chassis it is part of.
*Hide*, next to it, is different - it hides a card and keeps it in the set
(see [Hiding things](#hiding-things-the-eyes)).

**Arranging.** Drag cards where you want them. **Arrange ▸ Reset layout** lays
the map out automatically again. Devices placed on a map that was laid
out automatically - on the Diagram or the Hierarchy - pin the cards already
there, so nothing moves under you.
**Arrange ▸ Bands by role** (or *by device type*) stacks the diagram into
labelled layers - see [Bands and zones](#bands-and-zones). A device
dropped into a band lands in that band's row, beside the cards there.
**Add ▸ Text**, *Cloud*, *Globe* and *Building* put [notes](#notes) on the
diagram.

**Saving.** Adding, placing and removing devices are edits to the view: undo
steps like any other, and **Save** (++ctrl+s++) writes them - see
[Saved views](#saved-views). The Hierarchy tab's **Add** menu has
*Devices…*, *Connected devices* and *Zone*, and its **Arrange** menu
*Reset layout*.

**A filtered map** takes no drops: the device list says *Filtered map* (only
a hand-picked map takes new devices) and offers **New view…**. Right-click a
device → *Start hand-picked map* still turns any map into an unsaved one of
just that device, grown with *Add connected devices* and the device list.
An unsaved map keeps its devices in its address (`devices=`), which holds
up to 200 of them; past that, save it as a view to keep adding. A header chip (*Hand-picked · n*) shows the set's size; its ×
(or right-click empty canvas → *Back to filtered map*) leaves it. A view
saved as a device set has no such chip: its name is in the **Views** select,
and the count beside the title is its devices. Right-click also offers
*Open device* and *Focus* in any mode - see
[Right-click menus](#right-click-menus).

### Hiding things - the eyes

The map has the same eyes as the [site map](site-map.md) and the
[floor plans](floor-plans.md). In the **Objects** sidebar, every group
header has one - a **role**, a **site** or a **location** (whichever the
Devices list is grouped by), a **link family** (a cable type, **No type**
for cables without one, **LLDP** for discovered links, **BGP sessions**,
or **Dependencies**, and **Provider networks**, and **Circuits** for the
circuits between your sites) - and so does every device row, every cable row, every provider
network row and every circuit row. Right-click a card →
**Hide** is the same thing for one card, from the canvas, and right-click a
line → **Hide** for one line: a cable, a bundle or LAG (its cables), a
breakout (the whole cable), an LLDP neighbour or a BGP session.

Hiding is not a filter: a filter says what kind of thing belongs on the map,
this says "not that one" - the last mile of a diagram you are shaping for
someone else to read. What is hidden is kept by *group*, so a role hidden
today hides the switch that gets that role tomorrow. A hidden card takes its
cables with it (a cable to a card that is not drawn has nowhere to land); a
hidden link family goes without touching the cards. Positions are kept -
hiding never re-runs the layout, and *Reset layout* ignores hidden cards so they
do not hold empty space. Hidden objects stay in the sidebar, dimmed, with the
eye lit, so "where did my core switch go" answers itself; **Show all** at the
top of the sidebar - or the **"n hidden · Show all"** chip in the map's
top-left corner when the sidebar is closed - puts everything back.

The hidden set saves with the view, and No view remembers it per
browser. Views saved before the eyes existed hold their removed cards under
the same model.

Keyboard: ++h++ hides the selected card or line (or, on a grouped map, the
selected site or location); ++shift+h++ shows everything again. The same two
keys work on the site map and the floor plans.

(On a hand-picked map, *Remove from map* is the different thing next
to *Hide*: it takes the device out of the hand-picked set the map is built
from.)

### Bands and zones

Two kinds of labelled box sit behind the cards. **Bands** (Diagram tab only)
stack a diagram into layers, the way a hand-drawn network diagram does:
"NSP", "CE", "Spine", "Leaf", "Compute" top to bottom, each a light grey row
with its title centred across the top, and side bands down the right such as
"WAN" or "Data Center fabric" spanning the rows they name. **Zones** frame a
few cards anywhere: "WAN circuits", "comms closet rack".

**Bands from the map.** **Arrange ▸ Bands by role** makes one band per device
role and stacks them: in the [Levels](#levels-role-tiers) order when you have
set one (roles bonded to one level share a band, "Spine + Border"), otherwise
in the order the layout ranked them, core on top. Devices with no role get a
band of their own at the bottom. Each band's cards stand side by side in the
order they stood, wrapping onto another line past 12 cards (or a line too
wide) unless the band's [Cards per row](#cards-per-row) says otherwise;
every band is as wide as the widest. In **Detailed**, rows keep room for the port names (and
addresses) on the cables: a clear run above and below a row's cards where
its cables leave that way, lanes between rows for the cables to turn in, and
cabled cards side by side far enough apart for a name at each end - the
bands come out taller, and no port name is left off for want of room.
Sub-rows, and the other band edits below, keep the same room. In Simple the
rows stay compact. **Bands by device type** does the same per device type.
Both move the cards and write the bands in one step - ++ctrl+z++ undoes the
lot. Run it again after adding devices and the bands are rebuilt around
them: each band is found again by the roles (or types) it shares most with
what it was made from, so a band you renamed or tinted keeps its name and
tint even when a role joins or leaves its level, and a side band stays on
the rows it spanned. A band still carrying the name Arrange gave it follows
the roles now in it ("Leaf" becomes "Leaf + Border"); a level's band is
named after the roles in it that are on the map. Bands you drew by hand
are replaced, after a question.

**Reset layout** with bands on the map arranges the bands again by what they
were made from (as the menu entry above) instead of throwing the cards into
a fresh layout across them - rows hold their cards. With only bands drawn
by hand, Reset layout is off: clear the bands first.

**Several layers in one band.** A band can hold more than one role (or
device type): "Data Center fabric" holding Access and Server, under one
title. Select a band and pick its layers with **Layers** in the toolbar
above it: the roles on the map, each as its badge, or - on the
*Types* tab - the device types. A tick takes effect at once and is one undo
step:

- **A layer lives in one band.** Tick a role another band holds and it
  moves here with its cards (the list names that band beside the role,
  unless the band is named after it). Cards of that role outside every band
  come in too. A band left
  holding nothing is a band drawn by hand, its cards where they were.
- **Sub-rows or one row.** A band that holds several layers for the first
  time is stacked: each layer's cards on a **sub-row** of their own, in the
  [Levels](#levels-role-tiers) order (else the order you ticked them), the
  layer's badge at the left of its sub-row and a faint dashed rule between
  sub-rows. **One row** mixes every layer's cards in one row instead;
  **Sub-rows** stacks them again. Both buttons sit above the band once it
  holds two layers. Either way the band is laid out again where it stands,
  and the bands under it move up or down with their cards.
- **Arrange keeps it.** A band whose layers you chose keeps them, with its
  name, tint and layout, when **Arrange ▸ Bands by role** (or *by type*)
  runs again - its layers' cards go back into it, stacked or mixed as you
  left it. Roles in no such band get bands of their own as before. A band a
  Levels bond made ("Spine + Border") is still the Levels' to change.
- **A name made of its layers follows them** ("Access" becomes "Access +
  Server"); a name you gave it stays.
- **Merge with band below** (above a selected band, when another band is
  under it) makes the two one band: the upper one's place and tint, both
  names ("Access + Server"), both bands' layers and cards, stacked on
  sub-rows. The bands under them move up.
- **Split into layers** (above a band of several layers) gives each layer
  its own band again, named after it and in the band's tint, stacked where
  the band stood; the bands under them move down. A layer with no device on
  the map is left out. Both are one undo step.
- **New devices find their sub-row.** A device added next to what it is
  cabled to, dropped outside every band, or dropped into its own band goes
  onto its layer's sub-row, beside the cards there; a layer with no card in
  the band yet goes between the sub-rows either side of it.

The sidebar shows a band's layer count beside its name.

**Bands by hand.** **Add ▸ Band** puts a new band under the stack, as wide
as it (or across the cards, on a diagram with none). **Add ▸ Side band** puts
a tall one to the right of the rows and of any side bands already there,
spanning every row; resize it to the rows you mean - its ends snap to the
rows' edges. Side bands can stand side by side.

- **Move** a band by its title strip (a side band by anywhere on it). A band
  carries the cards whose centre is inside it; a click anywhere else inside
  it still reaches the canvas and the cards on it. A side band carries
  nothing.
- **Rename** it by double-clicking the title, with the pencil above a
  selected band, or by right-clicking it → *Rename*.
- **Reorder** the rows with the arrows above a selected band, or by dragging
  them in the [Objects sidebar](#on-this-map-the-objects-sidebar). The rows
  swap places and their cards go with them.
- **Resize** a selected band from its bottom or right edge (a side band from
  any edge). A taller band pushes the rows under it down, cards and all; a
  wider one widens the rows stacked with it. A band never gets smaller than
  the cards in it.
- **Tint** it with one of the quick swatches (each named on hover: Slate,
  Sky, Emerald, Amber, Pink, Violet), any of Danbyte's preset colors under
  the palette button (**More colors** in the right-click menu) - the same
  grid tags and roles pick from - or back to neutral grey, from the toolbar
  above it or its right-click menu. Rows start neutral, side bands on a
  pastel swatch. Color means nothing on its own: it is there to set one
  part of a picture apart.
- **Delete** it from the toolbar or by right-clicking it (**Delete**); its cards stay
  where they are. **Arrange ▸ Clear bands** removes every band (after a
  question when some were drawn by hand).

<span id="cards-per-row"></span>**Cards per row.** Right-click a row → **Cards per row** sets how many cards
stand on one line before the band wraps onto another:

- **Auto** (the default) wraps past 12 cards, or sooner when the line gets
  too wide.
- **All on one line** never wraps - a leaf band of 20 switches stays one
  line, however wide.
- **A number** (2 to 24 in the menu) wraps past exactly that many cards,
  however wide they are.

The band is laid out again where it stands, the rows under it moving up or
down with their cards, as one undo step. **Arrange ▸ Bands by role** (or
*by type*) and **Reset layout** keep a band's setting when they rebuild it,
and it saves with the view.

**Align.** Right-click a row → **Align** (under **Cards per row**) lines its
cards up across the band's width: **Left**, **Center** or **Right**, each line
on its own when the band wraps - a short last line sits under the left end,
the middle or the right end of the full ones. **Auto** (the default) is what
bands always did: every line centred, so Center looks the same. The band is
laid out again where it stands, as one undo step; Arrange and Reset layout
keep it, it saves with the view, and the exports draw the cards where it put
them.

A card belongs to the band its centre is in - nothing else is stored - so
you can drag a card into another band, and the draw.io file nests it
there too. Bands draw behind the cables as well as the cards.

**Titles never hide a cable.** Cables cross a row's title strip to reach
its cards, but an elbow never runs along it: the lanes between two rows
keep to the gap between them. A row's title sits in the middle of its
strip, and where a cable, a port name or an address crosses there, it moves
along the strip to the nearest clear spot. The exports put it in the same
place.

**Cables to other bands.** A row can say which sides of its cards take
the cables that run to other bands. Select it and pick one of the three
buttons above it, or right-click it → *Cables to other bands*:

- **Auto** (the default): each cable leaves by the side facing its far end.
- **Up and down**: the top or bottom, whichever faces the far end - a
  distribution layer whose cables drop down to the access layer.
- **Left and right**: the left or right side - access switches that take
  their uplinks at the side.

A cable goes to another band when its far card's centre is in another row,
or in none; cables between two cards of one row still choose freely. The
choice is kept with the view, is one undo step, and moves nothing: the
lines are re-anchored where the cards stand. It applies to cards and to
photos that take their cables at their edge (**Cables to: Edge**). Cables
on a photo's ports keep their leads running up or down from the port: a
sideways lead would run over the other cabled ports in its row. A Cyclical
arc still leaves by the side it bulges to. With Elbow lines, a
distribution row on *Up and down* above an access row on *Left and right*
draws each uplink out of the bottom of the distribution switch and into
the side of the access switch - the way such a diagram is drawn by hand.
A [virtual chassis stack](#virtual-chassis-stacks) in a row is in the row
its frame is in; where the row leaves a member no side, the stack's own
rule wins.

**One arrangement, every size.** Simple cards, Detailed cards and photos
are different sizes, and the arrangement is shared. Drawn in a mode or face
bigger than the one it was arranged in, the bands are re-fitted round their
cards: cards that would overlap in a row move apart along it, a row grows
to hold them, and the rows under it move down with their cards - every
card stays in its band. Nothing is saved by switching: back in the mode you
arranged in, the map is exactly as it was. The first change you make there
(a drag, a band edit, a device added) saves the bands and cards as drawn.

**New devices find their band.** A device added next to what it is cabled
to (**Add connected devices**) goes into the band made for its role (or
type) when there is one, and so does one dropped outside every band. One
dropped into a band stays in that band.

**Zones** (**Add ▸ Zone**, or right-click empty canvas → *Add zone*) work
the same way on every tab:

- **Move** a zone by its label bar - the bar is the grip, so a click
  anywhere else inside the box still reaches the canvas and the cards under
  it.
- **Rename** it by double-clicking the label, with the pencil above a
  selected zone, or by right-clicking it → *Rename*.
- **Resize** it by selecting it and dragging a corner.
- **Color** it with a swatch (each named on hover: Slate, Sky, Emerald,
  Amber, Pink, Violet) or a preset from the palette button (**More colors**
  in the right-click menu), or **Delete** it, from the small toolbar above a
  selected zone or by right-clicking it.

A zone is an **annotation, not a container** - it owns nothing inside it, so
dragging one moves the box and leaves every card exactly where it was. That
is what makes it safe to draw one across a map somebody else arranged.

The Delete and Backspace keys never remove a band or a zone - that always
takes one of the explicit actions above - and remove cards only from a
[hand-picked map](#building-a-diagram); ++ctrl+z++ puts either back.
Like the arrangement, bands and zones are kept **per view style**: a box
that frames four Diagram cards would frame part of one of Hierarchy's.

### Notes

Notes (Diagram tab only) are the words and markers a hand-drawn diagram
carries beside its devices: "NSP1" over a column, "MPLS L3VPN" across a
band, "PNI" next to a line, a cloud captioned "Internet · DC02".

- **Add ▸ Text** puts a text note in the middle of the screen, open for
  typing (right-click empty canvas → *Add text* puts it where you clicked).
  **Add ▸ Cloud**, **Globe** or **Building** puts a Lucide icon there, with
  a caption to type under it. Added from the **Add** menu, a note lands on
  the spot nearest the middle of the screen clear of the cards, the rows'
  titles and the side bands.
- **Edit** by double-clicking, or with the pencil above a selected note.
  ++enter++ keeps the text, ++shift+enter++ starts a new line, ++esc++
  leaves it as it was. Up to 200 characters. A text note left empty is
  deleted; an icon without a caption stays.
- **Size:** **S**, **M** or **L** from the toolbar above a selected note.
- **Outline** (text notes): puts the text on a small chip with a hairline
  edge, so it reads on top of a line.
- **Icon** (icon notes): switch between cloud, globe and building.
- **Move** a note by dragging it. It sits on top of the cards and the lines
  and nothing attaches to it: a cable never ends on a note, and a band does
  not carry one.
- **Delete** it from the toolbar, or select it and press ++delete++ (or
  ++backspace++).

Notes are in muted ink and never colored. Every change is one undo step,
and they save with the view (No view keeps its own in this
browser). The SVG, PNG and draw.io exports draw them where they stand.

The arrangement, zones and hidden objects belong to the map you made them
on. A saved view carries its own, No view keeps its own in this browser,
and an unsaved **hand-picked map is a scratch map** - what you arrange and
draw there stays there until you save it as a view, and going **Back to
filtered map** neither carries it back to No view nor disturbs No view's
own arrangement.

## Filters, focus, search

Filter by **site / role / status / tag** - the filter fields are searchable
comboboxes (*Any site*, *Any role*…), so a long site list is a keystroke
away. Roles and statuses are listed as their colored badges, the same as in
every table. Click a device → **Focus** (or right-click it → *Focus*) to
re-query just its neighbourhood, with a **1–6 hop** radius selector in place
of Filters (from an unsaved hand-picked map, both leave the set); the focus
chip in the header names the device, and its × clears the focus. The **Find
on map** box dims everything that doesn't match (name, IP, type) - press
++enter++ to zoom to the first hit. What you type there is not an edit of a
saved view.

### Objects sidebar {#on-this-map-the-objects-sidebar}

**Objects** in the toolbar opens the same sidebar the site map and the floor
plans have: one **Search…** box, the monitoring state tabs, and every object
on the map in foldable groups. It is the answer to "where is that switch" on
a 70-card map.

- **Problems** first: every card whose monitoring roll-up is down or
  degraded, worst first. The state tabs (**All**, then down, degraded and
  up under your own status names, each with its count) narrow the whole
  list to one state.
- **Devices** grouped by **Role**, **Site** or **Location** - the tabs at
  the group header, remembered per browser - with the monitoring badge on
  each row. A role group is headed by its role's badge, and a row grouped
  by site or location carries its role's badge. When the map is grouped by
  site or location, the groups are listed instead; double-click one to open
  it.
- **Cables** by cable type (**No type** for cables without one), each family
  headed by a badge in its line color, with **LLDP** (discovered links) and
  **BGP sessions**
  (a dotted line per peering device pair and table, labelled with the two
  AS numbers, iBGP or eBGP and the VRF; click it to open the session) as
  their own families;
  each row names its two ends and the cable label, and has its own eye - the
  way back for a line hidden from its right-click menu.
- **Bands and zones** on this view style: the layer bands top to bottom,
  then side bands, then zones. Click one to fit it, double-click to rename;
  drag a layer band by its grip to reorder the stack, cards and all.

On a big map the long lists draw only the rows near where you have
scrolled, so a 2,400-device sidebar stays light. The browser's find-in-page
sees only those rows; the sidebar's own search sees them all.

A click on any row flies to the object and selects it, so its inspector
opens as if you had clicked the card. The eyes on the headers and rows are
[hiding](#hiding-things-the-eyes). The sidebar is a per-browser preference,
like the site map's.

## Layout: left to right or top to bottom {#layout-side-to-side-or-tree}

On the Diagram, the **Layout** group of the **Arrange** menu picks the axis
(the Hierarchy always runs left to right, ranked by its cabling):

- **Left to right** (default) - cards flow left→right, ports on the left and
  right edges. A Diagram showing photos opens Top to bottom instead (see
  [Photo nodes](#photo-nodes)).
- **Top to bottom** - cards flow top→bottom: a device's ports run across the
  **top** and **bottom** of the card with its identity in the middle, so a
  hierarchy (core at the top, access below, servers at the bottom) reads like
  a real network diagram.

Either way, a cable **auto-snaps** to whichever side (or top/bottom) of a card
faces its neighbour, so dragging a node never leaves an edge wrapped backwards
around it. Saved views remember the layout direction.

**Port order** keeps the cards readable without manual cleanup: the
Diagram's Detailed nubs on a given side are ordered by where each cable's
other end sits, so two cables leaving the same side don't cross each
other (one going up, one going down, in the right order), and a Hierarchy
card's port chips line up with their peers. The Diagram routes its own
lines - see [Line types](#line-types).

The toolbar groups its controls to stay uncluttered: a **Filters** popover
(site / role / status / tag, with a badge counting active filters) and a
**Display** popover (grouping, the Diagram's *Draw as*, lines, labels and
card lines, *Color by*, *LAG bundles* and *Patch panels*); **Find on map**
stays on the bar. How the map is placed lives in the second bar's
**Arrange** menu:

| Arrange | Items |
|---|---|
| Diagram | **Reset layout** · **Bands by role**, **Bands by device type**, **Clear bands** · **Layout**: **Left to right** / **Top to bottom**, **Levels…** |
| Hierarchy | **Reset layout** |

**Levels…** opens the [Levels](#levels-role-tiers) list under the Arrange
button; it is left out while the map is grouped by site or location. The
direction and the levels keep their URL parameters (`dir`, `levels`) and
their place in a saved view. Both bars are built from the same buttons,
toggles and menu triggers as the [site map](site-map.md) and the
[floor plans](floor-plans.md) bars. The device count beside the title keeps
one width as the number changes, so the tabs after it stay put.

The second bar reads **Devices** · **Views** and their buttons ·
**Objects** · **Undo** · **Redo** · **Add** · **Arrange** · **Copy link** ·
**Export**. Both bars fit a 1280 px screen with the sidebar open. Where the
room runs out, the header's **Simple / Detailed** moves into a **More** (⋯)
menu at the end of the header, and the second bar's **Copy link**, then
**Objects**, then **Undo** and **Redo** move into one at the end of the bar,
which lists exactly what left it. The second bar goes by what it holds at
the time: a view with no edits keeps the room its **Edited** badge would
take, so it gives up less than one being edited. While a scope chip (hand-picked, focus or
a group drilled into) is showing, **Simple / Detailed** gives way to it
sooner. A long device or group name in a chip is shortened, with the full
name on hover. Narrower still, a bar scrolls sideways, its scrollbar
showing.

## Link aggregation bundles

Member cables of one bundle - both ends in an aggregate, the same pair of
aggregates - draw as **one thicker edge** labelled `Po1 ⇄ Po10 · 2x`, the
logical link rather than its physical legs. A port-channel that fans out to a
vPC / MLAG pair is two bundles, one per far-end aggregate. Hover names the
aggregates, the member cables and the speed; click opens the bundle panel,
titled by the aggregates, listing every member cable. **Display ▸ LAG
bundles** turns the fold off (`?lag=off` in the URL; a saved view keeps
the setting) to see every cable. The Diagram's Simple mode draws every
cable between two devices as one line anyway, and names the aggregates on
its chip when all of them share one.

## Edge coloring

**Color by** in the Display popover paints the lines by:

| Color by | Meaning |
|---|---|
| **Cable** | the literal color recorded on each cable (default) |
| **Type** | a stable hue per cable type (cat6, OM4, DAC…) |
| **Status** | each cable's status color from your [status catalog](catalogs-and-settings.md) |
| **Speed** | link speed from the endpoint interface's **speed** field, in the speed tiers the device faceplates and the 3D room use - dark amber below 100M, amber 100M, green 1G, teal 2.5G, sky 10G, blue 25G, indigo 40G, violet 100G, purple 200G, fuchsia 400G+ - with the speed as the edge label. A speed that doesn't read as one stays grey |
| **None** | monochrome |

!!! note "Changed in 0.17"
    *Speed* uses the one speed scale the faceplates use, so a 100G link is
    the violet of a 100G port. Until 0.17 the map had five colours of its own:
    25G was violet (now blue), 40G amber (now indigo), and everything from
    100G up red (now violet, purple or fuchsia). Links below 1G were grey and
    now wear the two amber tiers. A speed stored as a bare number is read as
    kbps, as the server reads it: `1000000` is 1G.

## Levels {#levels-role-tiers}

The panel-lane and distance behaviour below is part of **Levels**, so it needs
the level order set (at least one role dragged into the list). A saved view
restores the arrangement it was saved with, levels or not; the level order
still places anything you never dragged, and changing the order, a link or a
gap re-runs the layout. **Arrange ▸ Reset layout** lays the view you're on
out from its levels again whenever you want it back. With **Patch panels**
on and levels set, each panel gets its
**own lane between the two device levels it joins** - so panels never land on a
device row and the fabric spaces out by a layer. Each level's **Gap above**
dots control the gap directly **above** its own row, so a role's dots move
that row up or down.

**Arrange ▸ Levels…** opens a list of the device roles on the map, each as
its badge - drag them into the order you want (top of the list = first
level). Nodes then stack strictly by role: firewalls, then distribution, then
access, then servers, so the map reads as a hierarchy instead of following
raw cable structure. Roles left off, and devices with no role, fall to the
last level. The link between two rows puts the lower role on the **Same
level** as the one above (its tooltip says which: *Same level as Core*, or
*Own level* to split it off again). **Reset levels** returns to the
structural layout; *No roles on this map* when there are none. Each level
(except the first) has **Gap above** - five dots adding room above it. The
gap's **minimum is computed, not chosen**: every cable crossing a gap gets
its own 14px lane, so a level fed by eighty cables opens up automatically
and the dots only ever add space on top - a gap can no longer be "too
small" for the cabling. Levels are centred on a common axis, so they even
out from the middle into a symmetric tree. The level order and gaps are
saved with the view.

Ports **auto-snap**: each cabled port renders once, on whichever side of its
card faces its neighbour - so an HA link between two side-by-side firewalls
connects on their touching edges, uplinks sit on top and downlinks on the
bottom, and cables never wrap around a card. Port strips size to their own
counts.

## Topology views list {#topology-views-list}

**Maps → Topology** (`/topology`) lists the tenant's saved views:

| Column | |
|---|---|
| View | The name, which opens the view on the map, and a **Default** badge on the [default view](#default-view) |
| Created by, Updated by | From the change log: who saved it first and who saved it last (blank for a view the log has no entry for) |
| Updated | When it was last saved |

**Open map** opens the map with the default view. The search box matches
the name and the people. Tick views for the bulk bar:

- **PDF report…** - a [topology report](reports.md#topology-report) of the
  selected views: one PDF with a chapter per view, or a ZIP of one PDF a
  view. Each view is drawn as it is saved, one after another, in a hidden
  copy of the map page in this tab (*Drawing 2 of 5…*), then the server
  makes the report. Up to 20 views.
- **Delete** - asks first, like every bulk delete; needs the delete
  permission on topology views. Deleting the default view clears it.

## Saved views

Drag cards where you want them, then **Save as…** - a saved view stores,
per tenant, the **filter set** (or a hand-picked map's device set), the **display
settings** (Color by, [port names](#port-names), layout direction, Levels,
grouping, LAG bundling, and the Diagram's Simple/Detailed mode, line type and its own
[card lines](#card-lines)),
**every node position** per view style, the **zones**
and the **hidden objects**. Load it from the **Views** select (*No view* is
this browser's own map; the tenant can pick a [default view](#default-view)) - the map, its
LLDP links and its BGP sessions are fetched once the view's settings are in,
never for the whole tenant first; **Save** (or
++ctrl+s++, ++cmd+s++ on a Mac) updates it in place after you rearrange;
**Arrange ▸ Reset layout** discards hand positions and re-runs the automatic
layout. **Save** needs the change permission on topology
views, **Save as…** the add permission (++ctrl+s++ on a map that is not a
saved view opens **Save as…**), and deleting a view the delete permission.
The delete button (the bin after **Save as…**) asks first - *Delete
"name"?*, since a view's layout, bands, zones and text go with it - and
reports *Deleted "name"*.
Views are plain API objects
(`/api/topology-views/`), change-logged like everything else - except that
the change log keeps a summary of a view's `state`, not the arrangement
itself: which top-level keys changed and the size before and after. In a
change-log entry, `changes.state` holds `changed_keys` plus `old` and `new`,
each `{"keys": [...], "bytes": n}` listing the changed keys that side holds.
The pre- and post-change snapshots carry `state` in the same form over all
its keys. `bytes` is measured the way the 8 MB cap is.

A view can hold up to 50,000 positioned or hidden cards per list and 8 MB in
all. A map that outgrows that is refused with its size; **Reset layout** on a style
you do not use to drop its arrangement and save again. What a view's `state`
holds, and how a save from an outdated copy is refused, is in
[Saved views API](#saved-views-api).

Arrangements are kept **per view** - the Diagram and Hierarchy each
remember their own (the Diagram's one arrangement serves Simple and
Detailed). The cards are different sizes in each, so one shared set of
coordinates would hand Hierarchy the spacing you tuned for the Diagram.
Arrange a view, switch away, come back: it's as you left it. A view
arranged on the retired Wiring or Flat tab brings that arrangement into
the Diagram the first time it opens there - see
[Coming from Wiring or Flat](#coming-from-wiring-or-flat).

**Save** stores the arrangements you actually made - a view you dragged is
pinned exactly, a view you left (or returned, with **Reset layout**) to the
automatic layout stays automatic, so it keeps laying itself out as the map's
devices change. **Reset layout** only re-runs the view you're looking at. A
drag stores the whole arrangement of that view as it stands; the only
positions it keeps from before are those of cards your permissions do not
let you see, so saving a shared view never scrambles somebody else's. The
saved arrangements come back however the view is opened - picked from the
select, or as a `?view=` link in a fresh tab. Views saved before the per-view
split keep their arrangement under the style they were saved in; if one opens
scrambled, **Reset layout** and **Save** once.

A view is addressable: `?view=<id>` opens it, and `?view=none` is *No
view*. A link to a view that is gone - deleted since, or another tenant's -
says *View not found* and opens No view in its place. Change anything afterwards -
a setting, a drag, a zone, a hidden card - and the toolbar says **Edited**:
what you're looking at is no longer what the view describes. **Save** writes
it back and the address collapses to the plain `?view=<id>` again. Typing in
**Find on map** is not an edit: it only dims cards, and Save never stores it.

Edits to a map are **undoable**: every drag, zone change, hide and
**Reset layout** is one step, up to 100 steps back, and a save can be undone
too. Settings that live in the URL (filters, tab, Color by…) are not on
the undo list - the browser's Back button takes those back.

**Unsaved changes.** Leaving a saved view or a hand-picked map with unsaved
edits - another view from the select, No view, a sidebar link, the
browser's Back button, closing the tab - asks first, in the same dialog as
the [floor plans](floor-plans.md): *Discard unsaved changes?* with **Keep
editing** or **Discard and leave**. No view never asks; it is kept in this
browser as you go. A view deleted by someone else while you edit it asks
too, once the page finds it gone: **Keep editing** leaves the map on screen
for **Save as…**.

**Changed by someone else.** Save only writes over the version you opened. If
somebody saved the view in the meantime, Save is refused and offers
**Save as…** (keep your version as a new view, named "<view> (copy)") or
**Reload** (take theirs and drop your changes); nothing is overwritten
silently.

### Default view

The star after the **Views** select picks the view **Topology** opens with
for everyone in the tenant: **Set as default** on a view, **Clear default**
on the one that is. The select marks it with a **Default** pill; setting it
reports *Default: "name"*, clearing it *Default cleared*.

- **Open map** on the [Topology page](#topology-views-list) - a bare
  `/topology/map` - opens the default view as last saved, with its own tab
  and Diagram mode. The address becomes `?view=<id>` in place, so Back
  leaves the page. The list marks the default view with a **Default** badge.
- Links keep what they show. A link naming a view opens that view, and a
  link from a site, location, cable or device page - any address with other
  parameters - opens No view with them. Such an address gains `view=none`
  in place, so clearing its last filter doesn't jump to the default.
- **No view** stays one pick away in the select, and `?view=none` bookmarks
  it. It is this browser's own map, as before.
- Deleting the default view clears it; the delete dialog says *It's the
  default view.* Someone who can't see the default view (row limits, or no
  view permission on topology views) gets No view.
- Setting it takes tenant admin rights, or the **set default** capability
  on topology views (see [Permissions](permissions.md)), whose row limits say
  which views. It is not an edit of the view: no **Edited**, no new save,
  and the change log records it on the tenant's settings.

There is one default per tenant and no per-user one.

### Right-click menus

Right-click a card, a band, a zone or empty canvas for what applies to it
there. The menus are the app's own menus: the arrow keys move through them,
++enter++ picks, ++esc++ or a click anywhere else closes them, and a
right-click outside only closes the menu - the browser's own menu stays
shut. An item that the toolbar also has keeps the toolbar's icon; a key that
does the same thing is shown at the item's right, and pressed while the menu
is open it acts on what you right-clicked, not on what is selected.

| Right-click | Items, in order |
|---|---|
| A device card | *Open device*, *Focus*; on a hand-picked map *Add connected devices* and *Remove from map* (++delete++), otherwise *Start hand-picked map*; *Hide* (++h++). On the Diagram, then *Show photo* or *Show card* (disabled, with the reason on hover, for a type with no photo or faceplate), *Cables to ports* / *Cables to edge* on a photo, *Line* ▸ *Default* and the four line types (the device's own line, one undo step), *Card lines…*, *Role card lines* for admins, and on a member of a virtual chassis *Virtual chassis* ▸ its stack's items |
| A virtual chassis' stack | *Open virtual chassis*; *Top-down*, *Left-right*, *Unstacked*; *Hide stack*; on a hand-picked map where it was placed, *Remove from map* |
| A cluster's card or frame | *Open cluster*; *Top-down*, *Left-right* (open it into its frame), *Collapsed* (its card); on a frame *Hide stack* - see [Grouped clusters](#grouped-clusters) |
| A site or location card (grouped map) | *Open group*, *Hide* (++h++) |
| A line | A cable: *Open cable*; on the Diagram, *Line* ▸ *Default*, *Straight*, *Elbow*, *Bendy*, *Cyclical* (the link's own line, as its panel's Line row sets it, one undo step); *Hide* (++h++). A bundle or LAG: *Line* and *Hide*. An LLDP neighbour or a BGP session: *Hide*. A grouped map's line has no menu: hide one of its sites or locations instead |
| A band or a zone | *Rename*, the color swatches (a band adds *Neutral*; each is named on hover), on a row *Cables to other bands* ▸ *Auto*, *Up and down*, *Left and right*, and on a Diagram row *Cards per row*, *Align* and *Line* ▸ *Default* and the four line types; *Delete* |
| Empty canvas | Diagram: *Add devices…*, *Add virtual chassis…* (with view on virtual chassis), *Add band*, *Add zone*, *Add text*. Hierarchy: *Add devices…*, *Add zone*. On a hand-picked map, *Back to filtered map* |

### Keyboard

| Keys | Action |
|---|---|
| ++ctrl+s++ / ++cmd+s++ | Save (Save as… on a map that is not a saved view); the **Save** button's tooltip shows the key |
| ++ctrl+z++ / ++cmd+z++ | Undo the last edit to the map (the second bar's **Undo** button) |
| ++ctrl+shift+z++ / ++cmd+shift+z++ (or ++ctrl+y++) | Redo (the **Redo** button) |
| ++delete++ / ++backspace++ | Remove the selected notes, and the selected cards and placed virtual chassis from a hand-picked map |
| ++h++ | Hide the selected card or line (or the selected site or location on a grouped map) |
| ++shift+h++ | Show everything hidden |
| ++enter++ (Find on map) | Zoom to the first card that matches |
| ++enter++ (device list) | Place the selected devices (or the virtual chassis) in the middle of the screen |
| ++ctrl++ / ++cmd++ / ++shift++ + click (device list) | Select several devices to drag at once |

Undo and redo leave a text field's own undo alone while you type in it.
The second bar's **Undo** and **Redo** buttons do the same, their keys in
their tooltips, and are greyed out with nothing to step to. ++h++ and
++shift+h++ hide and show cards and lines - see
[Hiding things](#hiding-things-the-eyes).

The map's zoom buttons sit in its bottom-left corner: **Zoom in**, **Zoom
out** and **Fit view** (the whole map, or the part a very large one opens
on), drawn like the toolbars' icon buttons.

## Linking and sharing

The map is its address. Every control writes to the URL, so **Copy link** in the
toolbar copies exactly what you're looking at (*Link copied*) - and a browser bookmark, the
back button and a reload all keep it.

| Parameter | Values |
|---|---|
| `tab` | `diagram` (default), `hierarchy`, `logical`, `routing`. The retired `wiring` (or `stencil`) and `flat` open `diagram` with `mode=detailed` and `mode=simple` |
| `mode` | Diagram: `detailed` (default), `simple` |
| `face` | Diagram: devices as `card` (default) or `photo` - see [Photo nodes](#photo-nodes) |
| `anchor` | Diagram: cables meet a photo at its `ports` (default) or its `edge` |
| `stack` | Diagram: virtual chassis `off`, stacked top to bottom (`v`) or left to right (`h`) - see [Virtual chassis stacks](#virtual-chassis-stacks) |
| `line` | Diagram: `straight` (default), `elbow`, `bendy`, `cyclical` |
| `labels` | Diagram: the link labels, comma-separated `subnet`, `ip`, `port` (all by default); empty for none |
| `view` | a saved view's id, or `none` for No view |
| `site` `location` `role` `status` | an id, or `all` |
| `tag` | a tag slug, or `all` |
| `panels` | `1` shows patch panels |
| `group` | `site`, `location`, `none` |
| `dir` | `lr` (default; `tb` on a Diagram showing photos), `tb` |
| `color` | `cable` (default), `type`, `status`, `speed`, `none` |
| `lag` | `on` (default) bundles aggregate members, `off` |
| `portname` | Diagram and Hierarchy: what a port prints by - `name` (default), `label`, `description`; see [Port names](#port-names) |
| `deps` | `on` draws the [dependencies](#dependencies), `off` (default) |
| `unknown` | `on` draws the [unknown neighbours](#unknown-neighbours), `off` (default) |
| `clusters` | Diagram: `on` draws each cluster's hosts as one card - see [Grouped clusters](#grouped-clusters) - `off` (default) |
| `levels` | the level order - see below |
| `device` `depth` | focus on one device, 1-6 hops |
| `devices` | a comma-separated device set - an unsaved hand-picked map, up to 200 |
| `chassis` | with `devices`: the virtual chassis placed on that map, comma-separated, up to 200 |
| `q` | the **Find on map** box (never an edit of a saved view) |
| `vlangroup` `vms` | Logical view: VLAN group, `vms=0` hides VMs |
| `vrf` | Routing view: the table drawn - `global` or a VRF id (the view's, else every table, by default) |

These are parameters of the map's address, `/topology/map`. A setting on
its default is left out, so a link stays short. A bare `/topology/map`
opens the tenant's [default view](#default-view), or No view when there is
none. A link from before the map moved - `/topology?view=…`,
`/topology?site=…`, any `/topology` address with a map parameter - still
works: it goes on to `/topology/map` with every parameter it had. A value the page doesn't recognise reads as the
setting's default rather than breaking the page.
Grouping by site while scoped to one site *is* that site's device view, so
`?group=site&site=<id>` is the drill-in - the same link the breadcrumb gives
you.

**Levels** ride in one parameter: the roles in level order, `+` for a role
on the same level as the one above it and `:n` for extra gap, e.g.
`levels=Firewall|Core%20switch+|Distribution:2|Access`. `levels=none` turns a
saved view's levels off.

Node positions are **not** in the URL - a hand-dragged arrangement lives in the
saved view (or your browser). A link reproduces the map's settings and lets the
layout run.

## Export

**Export** in the second bar downloads the map as a file. It is drawn from
the map's data, not captured from the screen, so every card is in the file
however far off screen it sits. A [trace map](#trace-maps) has the same
menu beside its axis, and its files are titled after the cable or port.
On the [Routing tab](#routing-view) the files are the routing picture,
titled *Routing topology*.

| Format | What you get | Good for |
|---|---|---|
| **PNG** | An image at twice screen resolution | A wiki page, a change ticket, a chat message |
| **SVG** | A vector drawing: cards, lines and text, each card and cable a link back to Danbyte | Inkscape or Illustrator, documentation |
| **PDF** | The map on one sheet of paper, fitted to the page, with a title block | Printing, a change record, a handover pack |
| **draw.io** | An editable `.drawio` file (see [draw.io](#drawio) below) | A diagram you keep editing in draw.io |

**PDF report…** opens the [topology report](reports.md#topology-report)
for the map as drawn: the same diagram as **PDF**, with a cover, a contents
page and tables of the devices on the map, their IP addresses and the
cables between them.

**Print** makes the same PDF and opens it in a new tab, where the browser's
PDF viewer prints it. The page is already the paper's size, so print it at
**Actual size** (100%), not "Fit". If the browser blocks the new tab, the
PDF is downloaded instead. A file that can't be made says so: *Couldn't
export map*, or *Couldn't make PDF* with the server's reason.

The menu's choices are remembered per browser:

- **Area** - **Whole map**, or **Visible area**: only the cards on screen
  and the lines between them.
- **draw.io** (Diagram tab) - **As shown** (the default: the mode the map is
  in on screen), or always **Simple** or **Detailed**, and **Photos**: off by default,
  so a photo is drawn as the device's card - the shape you edit in draw.io;
  on, it is the photo (see [draw.io](#drawio)).
- **Paper** - for PDF and Print: A4, A3, Letter or Tabloid, landscape or
  portrait. A3 landscape until you choose.
- **Title and legend** - a strip under a PNG or SVG: the view name, the
  tenant, the filters, the date and a link back to this map, beside the
  legend (role colors, the monitoring pill, line styles). On a PDF the
  legend runs under the drawing, and the title block sits in the sheet's
  bottom-right corner: the view name; the tenant and filters; the date, the
  Danbyte version and the page. A draw.io file has neither: it is a
  drawing to edit, not a sheet.

A file is named after the saved view (else the site, else `topology`) and
the day: `arhus-dc-2026-09-26.drawio`. Every format, the PDF too, takes
the same name; a letter such as ø or æ reads as `o` or `ae`
(`kobenhavn-hq-…`), and anything else that is not a letter or digit as a
hyphen. The PDF's day and the time in its title block are the server's
clock in your timezone (your date and time preferences), named after
the time - `2026-11-07 00:01 EET` - as on every Danbyte PDF.

**Hierarchy** exports its PNG, SVG, PDF and draw.io in the Diagram's
Simple look, so the four files match: its card headers as compact
role-colored cards with their card lines and pill, centred where each card
sits on the tab, and one straight line per device pair with a count chip
(`2x`) when it stands for several cables. Its port chips are how that tab
draws rather than what the map says. The PNG is the SVG drawn at twice its
size, light-themed like the other files, not a picture of the canvas.

**Logical** exports its rail diagram as drawn: the rails in their VLANs'
colors, the cards in their roles' colors, each with its status pill where
it has one, each leg in its rail's color (dashed when tagged) with the
interface names beside it, and the section titles. Its legend keys the
roles, the rails and the legs. **Visible area** keeps what is on screen,
the rails cut to it. In draw.io the rails are bars and the devices and VMs
cards; a rail's name sits in its middle there, with its pill beside it. VMs
are not dashed in a file. The file is named `logical-topology` and the day;
the [Virtual topology](virtual-switches.md#network-topology) exports the
same way.

### How Diagram exports are drawn

Every export is light-themed whatever theme the app is in: white paper,
zinc greys, and color only where it means something - role fills, status
pills, cable colors.

Names print whole: each card, header, caption and site card is laid out
by the same sizing rule as the canvas (see **Names are never cut** under
[Diagram view](#diagram-view)), so a long name is in the file in the rows
the screen wraps it into - separate text rows in the SVG, PNG and PDF,
`<br>`-joined in the draw.io label - and never ends in `…`. The PDF is the
browser's SVG laid out by the server, which draws the text as given and
measures nothing itself.

A [provider network](#provider-networks) is drawn as a neutral card like a
site card - its name, then its provider - linking back to the network, and
each circuit to it is its own line in its circuit's colour, linking back to
the circuit; a Simple export never folds two circuits into one line. A
[circuit between two sites](#circuits-between-sites) prints as its dashed
line between the two cards, its circuit id at the middle, linking back to
the circuit - in the SVG, PNG, PDF and draw.io exports of the Diagram and
of the Hierarchy alike.

- **SVG** is plain vector drawing: shapes, lines and text, no embedded HTML.
  It opens in a browser, Inkscape or Illustrator and stays editable. Text is
  set in Inter, falling back to the usual sans-serif fonts where Inter is not
  installed.
- **PNG** is that SVG rasterised (2x), with Inter embedded so names never
  reflow in another font. A very large map is scaled down to stay under
  about 16.7 million pixels - Safari draws nothing above that.
- **PDF** is that SVG laid out on the paper by the server: vector, so it
  stays sharp at any zoom, with Inter embedded and the names selectable and
  searchable. The drawing is scaled to fit inside 10 mm margins, keeping its
  shape; a small map is enlarged to at most 1.5 times its size on screen.
  When the smallest labels would print under 4 pt, the page says so - try a
  larger paper or **Visible area**. A map too large for one sheet (over
  8 MB of drawing, or over 80,000 characters of text) is refused with the
  reason; export the visible area or a smaller view. See
  [PDF export API](#pdf-export-api) for the limits.
- **Photos** ([photo nodes](#photo-nodes)) are embedded in the SVG, PNG
  and PDF, scaled down in your browser to twice the size they are drawn at, so
  the file stands alone. Each cable's lead is drawn over its photo into the
  port, and the ports it lands on are outlined; a photo taking its cables
  at its edge has its nubs on the image's edge instead. The caption is
  drawn as on screen, the card lines after the name. A photo that will
  not load is drawn as the device's card; a faceplate, which has no image,
  is too - with the card lines its height has room for.

Both show what the canvas shows, from the same plan: role-colored cards
with the name, card lines and pill; in Detailed, the interface nubs; the
port names and addresses on their cables where the map put them, each over
a box in the color under it - the page, or its band - that breaks the
line (a label the map left off is left off);
every elbow in its lane; the same line types, Cyclical arcs and each link's
own line (curves follow draw.io's curved rule, so the draw.io file
matches); a breakout's split points; the subnet and count chips where the
map shows them (a chip the map only shows on hover is left out); bands,
titled as on the canvas - a band of several layers with its sub-row badges
and the rules between them - and zones; each
[virtual chassis stack](#virtual-chassis-stacks) as its frame with the
name on its strip, linked to the chassis (in a file of the other mode its
members are packed again at that mode's sizes), and an open
[cluster's frame](#grouped-clusters) the same way, linked to the cluster;
and the [notes](#notes),
over everything. The monitoring pill is
the one on screen when the file is made. Selection, hover, search dimming
and hidden devices or link families never reach a file.

#### draw.io

**draw.io** (`.drawio`) is the same diagram as a file you keep editing, in
draw.io (diagrams.net) desktop, on the web or in the VS Code extension.

- **Cards** are rounded boxes in the role color, with the name in bold and
  the card lines under it; the pill is a small box in the top-left corner.
  Each card links back: click it in draw.io to open the device in Danbyte,
  and its Danbyte id is under *Edit Data* (Ctrl+M). A name cut to fit its
  card keeps the full name as the hover text.
- **Simple is the default**: every line meets its card at the midpoint of
  that side, and a pair's cables are one line with a count - the shape a
  hand-drawn diagram has, even when the map is in Detailed. **Detailed**
  adds the interface nubs; each line leaves its own nub.
- **Labels:** the chip (subnet, count) is the line's own label. Each port
  name and address is a label cell on its line, turned along it, on a
  background of the color under it (white, or its band's) with a space
  either side, so the line breaks for it
  with a small gap round the text - move the line and they follow. draw.io
  cannot bend text along a line: a label that follows a Bendy curve on the
  map is a straight label here, turned along the curve where it sits. The
  SVG, PNG and PDF bend it as the map does (glyph by glyph, plain SVG
  text the PDF renderer draws as well).
- **Lines keep their route.** Elbows go through draw.io's orthogonal router
  with each corner as a waypoint, so they stay square when you move a card.
  Bendy lines and Cyclical arcs are draw.io curves through the same points
  the map uses. A
  single cable links back to it in Danbyte. Lines are written before the
  cards, so they pass under a card as they do on the screen.
- **Breakouts:** the split point is a small ellipse (two, for a cable
  broken out at both ends); the trunk ends on it and each leg leaves from
  it, so dragging it in draw.io moves the split.
  The trunk, the legs and the ellipse carry the cable's id
  (`danbyte_cable`, under *Edit Data*) and link back to the cable.
- **Bands:** a row band becomes a swimlane with its title across the top -
  where the canvas put it, clear of the lines - that holds its cards (the
  ones whose centre is inside it) and carries them when you drag it. A band
  of several layers, stacked, is still one swimlane: its sub-row badges are
  text cells in it and the rules between sub-rows dashed line cells, so the
  whole band moves as one. Zones
  hold their cards the same way. A side band is a shape behind the rows
  with its label turned to read upwards, as a card can sit in only one
  container. A virtual chassis' stack is a swimlane of its own holding its
  members - its name down the side of a top-to-bottom stack
  (`horizontal=0`), across the top of a left-to-right one - linked to the
  chassis, inside the band its frame is in. An open cluster's frame is the
  same swimlane, linked to the cluster. A card in a swimlane is drawn with it, before the lines, so a
  Straight or Cyclical line that crosses such a card passes over it, while
  one crossing a card outside every band passes under it (Elbow and Bendy
  lines go round the cards they do not connect).
- **Notes** are draw.io's own shapes, to restyle there like anything else:
  a text note is a text cell (on a rounded box when it is outlined); a
  cloud is draw.io's cloud, a building the network library's *Business
  Center* and a globe a circle, each with its caption underneath.
- **Layers:** LLDP neighbours and BGP sessions are on their own layers,
  *LLDP* and *BGP sessions*, so you can hide them in one click
  (*View ▸ Layers*, Ctrl+Shift+L).
- Text is Helvetica, as few machines have Inter installed.
- **Photos:** by default a photo node is drawn as the device's card, at the
  photo's size - with the card lines that height has room for - its
  cables meeting the card's edge where their ports are.
  With **Photos** ticked it is the photo itself, embedded (scaled down to
  600 px wide), with the caption as its label underneath - the name in
  bold, the card lines after it - and the whole caption as its tooltip
  when it was cut: each cable is attached at its port, each marked port
  is a connection point, and the photo sits behind the lines so their
  leads show over it.

## API

`GET /api/topology/` - parameters: `site`, `location`, `role`, `status`,
`tag`, `collapse_panels=0|1`, `device=<id>&depth=1..6` for a focused
neighbourhood, `devices=<id,id,…>` for the induced subgraph on an explicit
device set (the custom-map builder), and `group_by=site|location` for the
aggregated group graph
(one node per group with device count + role breakdown, cable-count edges),
counted in the database without building the device graph: a fixed number
of queries whatever the tenant's size, and the same counts the device graph
gives.
Nodes carry the cabled ports, role and IP the cards are drawn from; edges
carry the cable id/type/label/length, every port pair, and the `via` panel
list when collapsed. Each port is `{name, kind, pair?, label?,
description?, pair_label?, pair_description?}`: `label` and `description`
only when set, `pair` the rear port sharing a pass-through row with its own
`pair_label`/`pair_description` - read off the ports the graph already
loads, no extra query. A device with its own [port names](#port-names)
choice carries `port_name` (`name`, `label` or `description`); without one
the key is absent.

`POST /api/topology/` takes the same query as a JSON body and returns the same
graph: `devices` (a list), `chassis` (a list), `device`, `depth`, `site`,
`location`, `role`, `status`, `tag`, `collapse_panels` (a boolean),
`group_by`, `include` (a list) and `card_fields` (a list). The map posts whenever it has a device set - a few
hundred ids overflow the server's 8 KB request line - and scripts can keep
using GET. It is a read: the same `device.view` scope applies. A read-only API
token can't POST, so use GET with one. A body that isn't a JSON object is a
400; `"devices": null` means no device set.

Enrichment is opt-in with `include` (comma-separated on GET): `card`,
`link_ips` and `photo`, the data behind the Diagram tab's cards, link labels
and photo fronts. Unknown tokens are ignored, and `include` is ignored with
`group_by`. When anything is included the response gains a `meta` object;
without `include` the payload and its cost are unchanged. `card_fields`
passes a saved view's own card lines for `include=card` (keys as in
[Card lines API](#card-lines-api); an empty value means name only).

Always present, at no extra query cost:

| Where | Field | Shape |
|---|---|---|
| Node | `role` | `{id, name, slug, color, icon, is_patch_panel}`, or `null` |
| Node | `status_mini` | `{id, name, slug, color, text_color, is_default}`, or `null` |
| Node | `device_type_id` | id, or `null` |
| Cable edge | `status_mini` | as on a node, for the cable's status |
| Each pair | `a_id`, `a_kind`, `b_id`, `b_kind` | the component at each end |
| Each pair | `a_end`, `b_end` | `"A"` or `"B"`: the cable end each component sits on |

`is_default` is true when the status is the one new devices (on a node) or
new cables (on an edge) get by default - its `default_for` list.
`a_kind`/`b_kind` name the termination type: `interface`, `front_port`,
`rear_port`, `console_port`, `console_server_port`, `power_port`,
`power_outlet`, `aux_port` or `circuit_termination`. Pair ends follow the same
orientation as `a_port`/`b_port` (the edge's source, then its target); on a
collapsed edge they are the run's two real endpoints, not the panels between.
`a_end`/`b_end` say which end of the edge's cable each component is
terminated on, whatever the orientation - so the pairs of a breakout cable
with several ports at both ends split into its A side and its B side. A
collapsed run's far end, beyond the panels, sits on another cable: it takes
the end the run leaves the edge's cable by, the opposite of the near end.

**Virtual chassis.** A device node that is a member of a virtual chassis the
caller may view (`virtualchassis.view`) carries `vc: {id, name, position,
master}` - `position` its member number or `null`, `master` whether it is
the chassis' master; other nodes have no `vc`. It costs one query, whatever
the map's size. With `devices`, `chassis=<id,id,…>`
(at most 1,000) adds the members of those virtual chassis to the device
set - read each time the map loads, so a member added to the chassis since
the map was saved is on it and one removed is not. Only chassis the caller
may view count (others, another tenant's and unknown ids are ignored), and
the members still follow the caller's `device.view` scope. Without `devices`
the parameter changes nothing. A malformed id is a 400.

**Clusters.** `group_clusters=1` (a JSON `true` in the POST body; off by
default, ignored with `group_by`) puts `cluster: {id, name}` on every
device node that hosts a cluster the caller may view (`cluster.view`) - a
device whose cluster it is, or one running the cluster's VMs; its own
cluster wins, then the cluster most of its VMs run in, then by name. A
node with `vc` never carries `cluster`: the chassis groups it. The graph
gains `clusters`, by name: per cluster `{id, name, frame, members,
member_count, inner, links}` - `frame` the node id the Diagram gives its
card or frame (`cl:<id>`), `members` its host node ids by name, `inner`
the cables between its hosts, and `links` one row per other node its hosts
are cabled to, `{node, cable_count, edges}` (the far node as it is on the
map; two clusters list each other's hosts). Only cable edges count; the
provider network lines are added after. It costs two queries, whatever the
map's size. Without view on clusters `clusters` is empty.

**Stations.** Every device node in a PLC station the caller may view
(`station.view`) carries `station: {id, name, slot, is_controller}`. By
default (`collapse_stations=0` to turn it off; ignored with `devices`) each
such station is folded into its controller's node, last, after the provider
networks: the modules' nodes go, their cable and circuit edges end on the
controller (pairs' `a_port`/`b_port` become `<module>/<port>`, as the merged
`ports` are named), an edge between two parts of the station is dropped,
and the controller's `station` gains `module_count`, `modules`
(`{device_id, name, slot}`, by slot) and `inner` (the edges dropped). Only
the modules on the map - those the caller may view as devices - are folded
or counted. Not folded: a station whose controller is not on the map or
carries `vc` or `cluster`, a module that does, and the focus device. One
query, whatever the map's size.

**Provider networks.** A circuit with one end on a site and the other on a
[provider network](circuits.md#provider-networks) adds a node of its own and
a line to it (see [Provider networks](#provider-networks)) - on the device
graph, the grouped graph and a hand-picked map alike:

```json
{"id": "pn:<uuid>", "type": "provider_network", "data": {
  "kind": "provider_network", "provider_network_id": "<uuid>",
  "name": "MPLS", "service_id": "", "color": "#ff8800",
  "provider": {"id": "…", "name": "Telco", "color": "#112233"},
  "circuit_count": 2,
  "circuits": [{"id": "…", "cid": "C-1", "provider": {…}, "type": {…},
                "status": {…}, "commit_rate_kbps": 100000,
                "site": {"id": "…", "name": "Aarhus"}}]}}

{"id": "ce:<circuit uuid>", "source": "dev:<uuid>", "target": "pn:<uuid>",
 "type": "circuit", "data": {
  "circuit": {"id", "cid", "provider", "type", "status", "commit_rate_kbps"},
  "provider_network": {"id", "name", "service_id", "color", "provider"},
  "termination": {"id", "side", "port_speed_kbps", "upstream_speed_kbps"},
  "site": {"id", "name"}, "device": {"id", "name"},
  "port": {"id", "name", "kind"}, "via": ["pp-1"],
  "color": "aa00ff", "status": "active", "status_mini": {…},
  "pairs": [{"a": "sw1:Gi0/48", "b": "MPLS:C-1", "a_port": "Gi0/48",
             "b_port": "C-1", "a_kind": "interface",
             "b_kind": "circuit_termination", …}]}}
```

`circuit.type` and `status` are `null` when unset; a circuit edge's `color`
is the circuit type's colour, else its status's. A network's `color` is its
own, else its provider's, else blank (#540); `provider.color` is the
provider's own. On the grouped graph the `source` is the
group (`grp:<id>`), and an edge drawn from an uncabled end's site has no
`device`, `port` or `pairs`. One node per network, listing only the circuits
that drew; a network none of whose circuits drew is left out. The node and
its lines need `circuit.view` and `providernetwork.view`, and the circuit's
site end must be at a site the caller may view (`site.view`); on the device
graph the device follows `device.view`, and a patch panel outside it is not
walked. Every map costs the same few queries whatever the number of
circuits. `include` enrichment never touches these nodes and lines.

**Circuits between sites.** A circuit with both ends on sites, each cabled
to a device port (through patch panels with `collapse_panels=1`), is one
edge between the two devices (see
[Circuits between sites](#circuits-between-sites)), side A the `source`:

```json
{"id": "cc:<circuit uuid>", "source": "dev:<A uuid>", "target": "dev:<Z uuid>",
 "type": "circuit", "data": {
  "circuit": {"id", "cid", "provider", "type", "status", "commit_rate_kbps"},
  "color": "aa00ff", "status": "active", "status_mini": {…},
  "ends": [
    {"side": "A",
     "termination": {"id", "side", "port_speed_kbps", "upstream_speed_kbps"},
     "site": {"id", "name"}, "device": {"id", "name"},
     "port": {"id", "name", "kind"}, "via": []},
    {"side": "Z", …, "via": ["pp-1"]}],
  "via": ["pp-1"],
  "pairs": [{"a": "NSP1-PE2:xe-0/0/0", "b": "NSP2-PE2:xe-0/0/0",
             "a_port": "xe-0/0/0", "b_port": "xe-0/0/0",
             "a_id": "…", "a_kind": "interface",
             "b_id": "…", "b_kind": "interface"}]}}
```

It has no `provider_network`, and carries no `lag`, so it is never folded
into a bundle. `via` is both ends' panels, A's first. On the grouped graph
the `source` and `target` are the two groups (`grp:<id>`), with no `pairs`;
when both devices are in one group there is no edge. Both ends must be
cabled to devices on the map - an uncabled end, or one cabled to a device
the map leaves out, draws nothing. It needs `circuit.view`, and both devices
must be in the caller's `device.view` scope (a panel outside it is not
walked); otherwise the edge is left out. A device's card carries the port
the edge anchors to in its `ports`. The same fixed number of queries covers
these and the provider-network circuits.

`GET /api/topology/chassis/` lists the virtual chassis the Diagram's device
list offers: `{results: [{id, name, master_id, members: [{id, name,
vc_position}]}]}`, in natural name order, `?q=` narrowing by name. It needs
view on devices and on virtual chassis (403 otherwise). The chassis follow
the caller's `virtualchassis.view` scope and the members their `device.view`
scope - by member number, members without one last by name. A chassis with
no member the caller can see is left out, and `master_id` is `null` when the
master is not one they can see. The query count does not grow with the
number of chassis.

`GET /api/monitoring/topology/ghosts/?device=<id>` - the device page's LLDP
mini-graph - returns its nodes in a reduced shape: name, site, `status` and
`status_mini`, with no role or ports. The device nodes of a trace
(`GET /api/interfaces/<id>/trace/`, `GET /api/cables/<id>/trace/`) carry
`status_mini` as well.

A device's map (`GET /api/devices/<id>/map/`) and a trace's `device_graph`
take `include` too, with `card` and `link_ips` (any other token is
ignored): the device page and the trace maps ask with both, so their cards
show their card lines and their cables their addresses. The same scopes
apply as on the map, and without `include` their payload is unchanged.

**`include=card`** adds `card` to every device node and `card` to `meta`:

```json
"card": {
  "fields": ["monitor", "primary_ip", "loopback", "serial"],
  "source": "default",
  "values": {
    "primary_ip": {"id": "…", "address": "10.0.0.1", "cidr": "10.0.0.1/24"},
    "loopback": [{"id": "…", "address": "10.255.0.1", "cidr": "10.255.0.1/32"}],
    "serial": "SN-1"
  }
}
```

- `fields` are the device's resolved [card lines](#card-lines-api) and `source`
  the level that chose them: `device`, `view` (the query's `card_fields`),
  `role`, `tenant`, `deployment` or `default`.
- `values` holds only that node's own keys. `status`, `monitor`,
  `device_type`, `role`, `site` and `location` have no value: the node
  already carries them, and the monitoring pill comes from
  `/api/monitoring/status/`.
- `primary_ip`, `secondary_ip` and `oob_ip` are `{id, address, cidr}` or
  `null`. They are device attributes, shown wherever the device is, as on the
  device API. `cidr` uses the address's own mask length, else its prefix's.
- `loopback` lists the addresses with the IP role `loopback` assigned to the
  device, limited to the caller's `ipaddress.view` scope.
- `serial` and `asset_tag` are strings; `platform` (the device's own, else
  its type's) and `manufacturer` are `{id, name}` or `null`; `rack` is
  `{id, name, position}` or `null`; `tags` is `[{name, slug, color}]`.
- `description` and `software_version` are strings; `room`, `region` (the
  site's) and `cluster` are `{id, name}` or `null`; `cabinet` is
  `{id, name, rail}` (`rail` the DIN rail's label, or `null`);
  `virtual_chassis` is `{id, name, position}`; `warranty_end` is
  `{date, text}` - the ISO date and the same day in the caller's date
  format - or `null`. Like the rack they are device attributes, shown to
  anyone who can see the device. `cluster` is `null` while the cluster
  device field is hidden.
- `cf_<key>` is the custom field's raw value. A key for a hidden custom field,
  or one that isn't a device custom field, is dropped from `fields`.
  A card that lists one also carries `labels`, `{cf_<key>: label}`: the
  field's label, which the line prints (`Owner: netops`).
- `meta.card` is `{fields, source, uses_monitor}`: the effective global list
  (before role, view and device lists) and whether any node shows the
  monitoring pill, which is when the page fetches check states.

The cost doesn't grow with the map: a fixed number of queries, one per
setting or relation some card's lines need, each run only then.

**`include=link_ips`** adds each cable pair's addresses and the subnets its
two ends share, and `subnets` to every cable edge:

```json
"pairs": [{
  "a_port": "eth0", "b_port": "eth1", "…": "…",
  "a_ips": ["10.1.0.0/31", "2001:db8:1::1/64"],
  "b_ips": ["10.1.0.1/31", "2001:db8:1::2/64"],
  "subnets": [
    {"cidr": "10.1.0.0/31", "family": 4, "a": "10.1.0.0", "b": "10.1.0.1",
     "a_via": null, "b_via": null},
    {"cidr": "2001:db8:1::/64", "family": 6, "a": "2001:db8:1::1",
     "b": "2001:db8:1::2", "a_via": null, "b_via": null}
  ],
  "subnets_truncated": false
}],
"subnets": ["10.1.0.0/31", "2001:db8:1::/64"]
```

- An end's addresses are those on its interface, then on the interface's
  LAG, then on its sub-interfaces, then on the LAG's sub-interfaces.
  `a_via`/`b_via` name the interface an address sits on when it isn't the
  cabled port (`ae1`, `Gi0/0.100`), so every member of a bundle reports the
  bundle's subnet.
- Two ends share a subnet when `address/length` gives the same network on
  both. The length is the address's own mask length, else its prefix's, so
  a /31 carved from an aggregate stays a /31. VRFs aren't compared: a cable
  joins its ends whatever their routing tables. The same address on both
  ends shares nothing.
- Host routes (/32, /128) and virtual addresses (an IP role marked virtual,
  such as an HSRP/VRRP VIP) are left out.
- `a_ips`/`b_ips` are `address/length` strings, at most 8 per end.
  `subnets` lists IPv4 first, then follows the A end's order, at most 8;
  `subnets_truncated` says there were more. The edge's `subnets` is the
  union of its pairs' subnets. Ends follow the pair's orientation, and a
  collapsed run's ends are the real ports beyond the panels. Only interface
  ends have addresses; other ends get empty lists.
- Addresses pass the caller's `ipaddress.view` scope, so an end whose
  address is hidden shares no subnet. Without `ipaddress.view` none of these
  fields are added.

It costs at most two queries (the sub-interfaces, then the addresses),
whatever the size of the map, and none without `ipaddress.view`.

**`include=photo`** adds `photo` to every device node:

```json
"photo": {
  "front": {
    "url": "/media/device-type-images/c9300-48p.png",
    "aspect": 0.0833,
    "width": 1440,
    "scale": null,
    "markers": [
      {"port": "Gi2/0/1", "port_id": "…", "kind": "interface",
       "x": 0.12, "y": 0.4, "w": 0.02, "h": 0.2}
    ]
  },
  "size": "rack",
  "type_faceplate": true,
  "u_height": 1,
  "rack_width": "full",
  "vc_position": 2
}
```

- `front` is `null` when the device type has no front photo or its file is
  missing. `url` is the same-origin media path the device type API returns.
  `aspect` is height / width as the photo is shown, or `null` when the file
  isn't an image the server can read; `width` is the photo's own pixel width
  as shown, `null` with it. `scale` is the front display size saved with the
  photo ports (`view.front.scale`), else `null`.
- `size` is `rack` or `own`: the device's `topology_photo_size`, else its
  type's, else its role's, else `rack`. An `own` photo is drawn `width ×
  scale` wide (`width` without a saved scale).
- `markers` are the [photo ports](../dcim/device-catalog.md#photo-ports) of
  the effective layout (the device's own, else its type's) that land on one
  of the node's cabled ports, in layout order. `port` and `port_id` are the
  port as it is called now; `kind` is the marker's kind and `x y w h` its box
  as fractions of the image, `x`/`y` being the centre.
- A marker matches the way the device's faceplate matches it: `{position}`
  becomes the stack member number, then the port's frozen marker key is
  tried, then its name, then either ignoring case and surrounding spaces. A
  renamed port keeps its marker. The match runs over all of the device's
  ports of that kind, so a marker that lands on an uncabled port is left out
  rather than moved to a cabled port that only matches more loosely. Module
  bays and inventory items get none, and a port two markers name keeps the
  first.
- `type_faceplate` is true when the type can draw a schematic faceplate
  instead: a saved faceplate layout with a front, else interface templates.
- `u_height` and `rack_width` (`full` or `half`) are the type's; the Diagram
  draws a half-width type's photo half as wide.
- Only the front is sent.

It costs one query, plus one per port kind the markers of cabled ports use,
whatever the size of the map, and never asks SNMP. Each photo's size is read
from the file header once and cached.

A malformed id in `device`, `devices`, `site`, `location`, `role` or `status`
returns `400 {"detail": "<param>: not a valid id"}`, even in a mode that
ignores the parameter. `devices` takes at most 10,000 ids; more is a 400. An
empty `devices=` is still the device-set mode: an empty map.

In the **Logical** view, a leg's interface name clicks through to that
interface's page (device interfaces; VM interfaces have no page). Cable
detail pages have a **Topology** button opening a hand-picked map of the cable's
whole end-to-end run - every device it passes through, with patch panels
shown when the run threads one.

`GET /api/topology/logical/` - the Logical view's payload: `rails` (VLANs -
id, `vlan_id`, name, effective color, group, `status`) and `nodes` (devices
and VMs with `status_mini`, `role` (`{id, name, color}`) and
`attachments: [{rail, iface, tagged, iface_id}]`). A status is the usual
`{id, name, slug, color, text_color}`; a node's `status` stays its name.
Parameters: `site`, `role`, `vlan_group`, `include_vms=0`.

`GET /api/topology/summary/` - the topology as **plain facts** sized for an
LLM context or scripted analysis: `device_count`, `cable_count`, per-site
device rollups, `inter_site_links` (cable counts between sites), and
`adjacency` - one row per device with its role, site, and neighbors
(`{device, cables, types, via_panels}`), no port-level noise. Same filters
(and the same 400 on a malformed id) and `collapse_panels` semantics as the
graph endpoint. This is the endpoint
to point an AI assistant at when it needs to answer "what connects to
what" questions.

All three are RBAC-scoped to the caller's `device.view` grant.

### Routing topology API

`GET /api/topology/routing/` (or `POST` with the query as a JSON body, as
the page sends it) - the [Routing tab](#routing-view)'s payload, one call.
The query is the graph endpoint's: `site`, `location`, `role`, `status`,
`tag`, `devices` (with `chassis`), `device` with `depth` (here: that many
routing hops around the router, over the lines drawn), plus `layers` - a
comma-separated (or JSON) list of `ebgp`, `ibgp`, `ospf`, `isis`,
`static`, `circuits`, `cables`, default all but `cables` - and `vrf`, the
table the routing lines are drawn for: `all` (every table, the default),
`global` or a VRF id. An unknown layer, a `vrf` that is none of those or a malformed id
is a 400, no `device.view` a 403. A VM has
no location: a `location` filter or a hand-picked set leaves VMs out.

```json
{
  "nodes": [
    {"id": "dev:<id>", "type": "router", "data": {
      "kind": "device", "device_id": "<id>", "vm_id": null, "name": "r1",
      "role": {"id": "…", "name": "Router", "slug": "router", "color": "0ea5e9"},
      "status_mini": {…}, "site": "AMS", "site_id": "…", "primary_ip": null,
      "router": true, "router_id": "10.255.0.1",
      "asns": [{"asn": 65001, "vrf": null}], "as_group": 65001,
      "loopback": "10.255.0.1",
      "instances": [{"kind": "bgp", "id": "…", "vrf": null,
                     "router_id": "10.255.0.1", "asn": 65001,
                     "asn_id": "…", "cluster_id": null},
                    {"kind": "static", "id": null, "count": 12, …}]}},
    {"id": "pn:<id>", "type": "provider_network", "data": {…}}
  ],
  "as_groups": [{"id": "as:65001", "asn": 65001, "asn_id": "…",
                 "name": "Core", "nodes": ["dev:<id>", …]}],
  "edges": [
    {"id": "ibgp:dev:<rr>|dev:<client>|", "source": "dev:<rr>",
     "target": "dev:<client>", "type": "ibgp", "data": {
       "kind": "ibgp", "vrf": null, "address_families": ["vpnv4-unicast"],
       "a_asn": 65001, "b_asn": 65001, "pairs": [{"a": "AS65001", "b": "AS65001"}],
       "rr": {"reflector": "dev:<rr>", "client": "dev:<client>", "cluster_id": "1.1.1.1"},
       "one_sided": false,
       "sessions": [{"id": "…", "numid": 7, "name": null, "node": "dev:<rr>",
         "vrf": null, "local_asn": 65001, "remote_asn": 65001,
         "local_address": "…", "remote_address": "…", "interface": null,
         "status_mini": null, "peer_group": {"id": "…", "name": "CLIENTS"},
         "import_policy": {"id": "…", "name": "IN"}, "export_policy": null,
         "address_families": [{"afi_safi": "vpnv4-unicast", "activate": true,
           "import_policy": …, "export_policy": …, "maximum_prefix": null,
           "maximum_prefix_threshold": null, "maximum_prefix_restart": null,
           "maximum_prefix_warning_only": false, "route_reflector_client": true}],
         "maximum_prefix": null, "maximum_prefix_threshold": null,
         "maximum_prefix_restart": null, "maximum_prefix_warning_only": false,
         "bfd": true, "bfd_profile": {"id": "…", "name": "fast"},
         "keepalive": 10, "hold_time": 30, "route_reflector_client": true,
         "cluster_id": "1.1.1.1", "rpki_caches": [{"id": "…", "name": "rpki1"}]}]}},
    {"id": "ce:<circuit id>", "type": "circuit", "source": "dev:<id>",
     "target": "pn:<id>", "data": {…}},
    {"id": "ospf:dev:<a>|dev:<b>||0|v2", "type": "ospf", "source": "dev:<a>",
     "target": "dev:<b>", "data": {
       "vrf": null, "vrf_id": null, "version": 2, "area": "0",
       "areas": ["0", "0"], "cost": [10, 20], "problems": [],
       "links": [{"via": "cable", "cable_id": "…", "subnet": null,
         "a": {"node": "dev:<a>", "id": "…", "instance_id": "…", "process": "1",
               "interface": "et-0/0/1", "interface_id": "…", "vm_interface_id": null,
               "network_type": "point-to-point", "passive": false,
               "bfd": true, "bfd_profile": {"id": "…", "name": "fast"},
               "authentication": "md5", "keychain": {"id": "…", "name": "OSPF-KEYS"},
               "area": "0", "area_ref": {"id": "…", "name": "backbone"},
               "cost": 10, "priority": null, "hello": 10, "dead": 40,
               "mtu": 9000, "mtu_ignore": false},
         "b": {…}}]}},
    {"id": "isis:dev:<a>|dev:<b>||2", "type": "isis", "source": "dev:<a>",
     "target": "dev:<b>", "data": {
       "vrf": null, "vrf_id": null, "level": "2", "levels": ["2", "1-2"],
       "metric": [10, 10], "problems": [],
       "links": [{"via": "subnet", "cable_id": null, "subnet": "10.0.0.0/31",
         "a": {…, "level": "2", "metric": 10, "metric_l2": null,
               "hello_interval": null, "hello_multiplier": null},
         "b": {…}}]}},
    {"id": "static:dev:<a>|dev:<b>|", "type": "static", "source": "dev:<a>",
     "target": "dev:<b>", "data": {"vrf": null, "vrf_id": null, "count": 12,
       "problems": [],
       "routes": [{"id": "…", "numid": 3, "prefix": "10.8.0.0/16",
                   "next_hop": "10.0.0.2", "distance": null}, …]}},
    {"id": "cable:dev:<a>|dev:<b>", "type": "cable", "source": "dev:<a>",
     "target": "dev:<b>", "data": {"cables": [{"id": "…", "numid": 12,
       "label": null, "a": "r1:et-0/0/1", "b": "r2:et-0/0/1"}]}}
  ],
  "checks": [{"id": "ospf:…#0", "kind": "ospf_timers", "edge": "ospf:…",
              "layer": "ospf", "title": "r1 ⇄ r2",
              "text": "Hello 10 ⇄ 5 s on r1 et-0/0/1 ⇄ r2 et-0/0/1"}],
  "meta": {"layers": {"ebgp": true, "ibgp": true, "ospf": true, "isis": true,
                      "static": true, "circuits": false, "cables": true},
           "requested": ["circuits", "ebgp", "ibgp", "isis", "ospf", "static"],
           "vrf": "all",
           "vrfs": [{"id": "…", "name": "red", "color": "#ef4444"}]}
}
```

- **Nodes.** `router: false` marks a far end with no process of its own;
  `as_group` is the AS box it sits in. `instances` lists only the processes
  the caller may view (`bgpinstance`, `ospfinstance`, `isisinstance`,
  `eigrpinstance`, `ldpinstance`, `staticroute`); a box with none of those
  is not a router. The loopback needs view on IP addresses.
- **BGP lines** are `ebgp` or `ibgp` (from the AS numbers, or the remote
  AS mode): one per node pair and table, both ends' sessions folded in
  (`one_sided` when only one end defines it); the far end is the session's
  peer device, else the device or VM its remote address is on. A line with
  a route reflector at one end runs from it (`rr`); `a_asn` is the
  source's AS. Each session's values are its effective ones (session, then
  peer group, then instance); a peer group, policy, BFD profile or RPKI
  cache the caller may not view is `null` or left out.
- **OSPF and IS-IS lines** are adjacencies: an interface row of the
  process on each end, joined by a cable through patch panels (`via:
  "cable"`, an aggregate's members counting for the aggregate) or, when the
  interface is not cabled to one of the process, sharing a subnet (`via:
  "subnet"`, `subnet` the network). Both ends are in the same table and,
  for OSPF, version. One line per router pair, table and area (OSPF; the
  sorted pair of areas when the ends differ) or adjacency level (IS-IS,
  `null` when they share none); `links` lists each adjacency, `a` on the
  source. `areas`, `cost`, `levels` and `metric` are the first link's, the
  source first. An end's `passive` is its own, else its OSPF instance's
  default; its BFD profile its own, else its instance's; `keychain` is a
  name and id only - never the key.
- **Static lines** run from a route's owner to the one box of the map's
  set its next hop is an address of (in the route's next-hop table, else
  its own), one per pair and the route's table; that box is a card even
  with no routing process. `routes` holds the first 25 (by prefix),
  `count` all.
- **VRF.** `vrf_id` (and `vrf`, its name) is a routing line's table. With
  `vrf=global` only the global table's lines come; with a VRF id that
  VRF's, plus the global table's BGP lines with VPNv4/VPNv6 between two
  routers that run that VRF; with `all` - or no `vrf` at all - every
  table's. `meta.vrfs` lists the VRFs the map's processes and static
  routes run in (whatever is drawn), `meta.vrf` the table drawn (`all`
  when none was asked for). Circuits and cables are never
  narrowed.
- **Checks** (`checks`) are worked out over the routing lines returned:
  `bgp_one_sided`, `bgp_as_mismatch`, `ospf_area` (cabled only),
  `ospf_timers` (hello or dead, both set), `ospf_mtu` (both set, neither
  `mtu_ignore`), `isis_level` (cabled only). Each names its line (`edge`),
  and the line's `data.problems` lists the kinds. Monitoring has no link to
  BGP sessions, so no monitoring state is returned.
- **Circuits** are the [provider network](#provider-networks) lines of the
  graph endpoint, from the routers on the map.
- **`meta.layers`** says which layers the caller may see: the BGP layers
  need `bgpsession.view`, OSPF `ospfinstance.view` and
  `ospfinterface.view`, IS-IS `isisinstance.view` and `isisinterface.view`,
  static `staticroute.view`, circuits `circuit`, `providernetwork` and
  `site` view. A missing grant leaves that layer's lines out, never a
  card. A keychain, BFD profile or OSPF area the caller may not view is
  `null`.

Everything is inside the active tenant, and the endpoint costs the same
handful of queries whatever the size of the map.

### Device palette API

`GET /api/devices/?picker=palette` is the light device list the diagram
builder's palette loads: every device in one response, grouped by role name
and then natural name, with role-less devices last. Each row is `{id, numid,
name, role, device_type, site, location, rack, status, has_photo}`:

- `role` - `{id, name, slug, color, icon, is_patch_panel}`
- `device_type` - `{id, name, model, manufacturer: {id, name} | null}`
- `site`, `location`, `rack` - `{id, name}`
- `status` - `{id, name, slug, color, text_color}`
- `has_photo` - the device type has a front image

Each of those is `null` when the device has none. The device list's filters
all apply: `search`, `site`, `role`, `device_type`, `status`, `tag`
(repeatable, all must match), `rack`, `location`, `region` (and its
sub-regions) and `manufacturer`. The response is paginated like any list, so
`count` is the total and `page_size` caps a page. Rows follow the caller's
`device.view` scope, so a user limited to some sites sees only those devices,
and the query count doesn't grow with the number of devices.

### Saved views API

`/api/topology-views/` is a CRUD endpoint, gated by the `topologyview`
view, add, change and delete permissions. `GET /api/topology-views/?picker=1`
lists `{id, numid, name, updated_at}` only, without `state`, for the views
select; one view's state can run to megabytes. `GET /api/topology-views/?summary=1`
is the [views list](#topology-views-list)'s shape: also without `state`,
with `created_at`, `created_by` and `updated_by` (user names from the change
log, `""` when it has none) and `is_default`. `POST
/api/topology-views/bulk-delete/` with `{"ids": [...]}` deletes several, with
the usual dry run. `GET` of a view that is gone, or another tenant's, is a
404.

**Default view.** `GET /api/topology-views/default/` returns `{"id": ...}`,
the view a bare `/topology/map` opens for the tenant, or `null` for No view. It
needs view on topology views, as does `PUT`, and a default the caller can't
see (row limits) reads as `null`. `PUT` with `{"id": "<view id>"}` sets it and `{"id": null}`
clears it. It is allowed for superusers and tenant admins, and for anyone with
the `set_default` capability on topology views, whose row limits decide which
views they may choose (a 400 `{"id": ...}` otherwise, as for another tenant's
view or an id that is not a UUID). The default is kept on the tenant's
settings (`TenantSettings.default_topology_view`) rather than on the view, so
setting it never changes the view's `updated_at` or its stale-save check;
deleting the view clears it. The change log records it as a tenant-settings
update.

**Stale saves.** A `PATCH` or `PUT` may carry `base_updated_at`: the
`updated_at` of the copy the edits started from. If the view has been saved
since, the write is refused with
`409 {"detail": "This view was saved by someone else since you opened it."}`
and nothing changes. Without it (or with `null`) a save goes through as
before. The field is write-only.

**State.** `state` is a JSON object of at most 8 MB, and keys the server does
not know are kept as sent. The keys the Diagram tab adds are checked; the
older ones (`filters`, `positions`, `positions_by_style` and `zones_by_style`
for the older styles, `hidden`) keep their lenient checks, so views saved by
earlier versions load and save unchanged.

| Key | Shape |
|---|---|
| `positions_by_style.diagram` | the Diagram tab's arrangement, like the other styles'; a stacked virtual chassis is kept as `vc:<id>`, the centre of its frame, and a grouped cluster as `cl:<id>`, the centre of its card or frame |
| `zones_by_style.diagram[i]` | a zone, plus optional `kind` (`zone` or `band`), `orient` (`h` for a row, `v` for a side band), `rule` `{by: role\|device_type, ids}` (the band's layers: at most 100 ids, each kept once, in the order its sub-rows stack) and `layout` (`stack` or `row`: set once a band's layers were chosen by hand; absent on a band Arrange made), and on a row `exits` (`v`: its cables to other bands leave its cards' top or bottom, `h`: their left or right; absent is Auto), `per_row` (its [cards per row](#cards-per-row): a whole number from 1 to 200, 200 being *All on one line*; absent is Auto - anything else is a 400) and `align` (`left`, `center` or `right`: where its cards line up across its width; absent is Auto, centred - anything else is a 400) and `line` (`straight`, `elbow`, `bendy` or `cyclical`: the [line](#line-types) its cards' cables take; absent is Default - anything else is a 400). `color` is a `#rrggbb` color (the six swatches and Danbyte's presets are what the map offers), or `null` or `""` for a neutral band; any other color string saves as `null`. |
| `filters.portName` | `name`, `label` or `description`: what the Diagram and the Hierarchy print a port by ([Port names](#port-names)); absent is `name`, anything else is a 400 |
| `filters.diagram` | `{mode: simple\|detailed, face: card\|photo, photo_anchor: ports\|edge, line: straight\|elbow\|bendy\|cyclical, labels: [subnet, ip, port], fields, chassis: off\|v\|h}`, each optional. `fields` is the view's own card lines: absent or `null` inherits, `[]` is name only, keys as in [Card lines API](#card-lines-api). `chassis` is how virtual chassis are drawn: apart (`off`), or stacked top to bottom (`v`) or left to right (`h`). |
| `positions_by_style.routing` | the [Routing tab](#routing-view)'s arrangement: each card's centre by node id (`dev:<id>`, `vm:<id>`, `pn:<id>`) |
| `zones_by_style.routing[i]` | an AS box or zone of the Routing tab: `{id, label, x, y, w, h, color, asn}`. `kind` is absent or `zone` (no bands here); `x`, `y`, `w`, `h` are numbers (`w`, `h` not negative); `label` at most 200 characters; `asn` (an AS box) a number from 1 to 4294967295; `color` as on the Diagram. |
| `filters.routing` | the Routing tab's display: `{mode: simple\|detailed, layers: {ebgp, ibgp, ospf, isis, static, circuits, cables: bool}, fields: [role, router_id, asn, loopback, site, primary_ip, status], vrf: global\|all\|<VRF id>, checks: bool}`, each optional; any other key is a 400. Absent layers are their defaults (all on but `cables`); absent `fields` is `router_id, asn, loopback`; absent `vrf` every table (`all`); absent `checks` off. |
| `filters.chassis` | the virtual chassis placed on a hand-picked map: at most 1,000 ids, each kept once. Their members are on the map as they are when it loads. |
| `chassis` | per virtual chassis or cluster id, at most 10,000: `{orient: v\|h, off: bool, side: T\|B\|L\|R, open: bool}`, each optional - that chassis stacked top to bottom or left to right, or drawn apart (`off: true`), the side its name strip runs along (absent: left of a top-to-bottom stack, top of a left-to-right one), and for a cluster `open: true` to draw its hosts in a frame instead of one card ([Grouped clusters](#grouped-clusters)) |
| `filters.clusters` | `on` or `off`: Display ▸ Group clusters |
| `filters.modules` | `on` or `off`: Display ▸ Station modules ([PLC stations](#plc-stations)) |
| `links` | per-link overrides keyed by the sorted device pair `"<id>\|<id>"` (lower-case ids): `{line, flip: 1\|-1}`, at most 20,000. `flip` is the side a Cyclical arc bulges to: `-1` above (or left of) the cards, `1` below (or right). |
| `nodes` | per-card overrides keyed by device id: `{face: card\|photo, anchor: ports\|edge, line: straight\|elbow\|bendy\|cyclical}`, each optional, at most 10,000. `line` is the [line](#line-types) the device's cables take; absent is Default. |
| `notes` | at most 500 `{id, kind: text\|icon, x, y, text, icon: cloud\|globe\|building, size: s\|m\|l, outline: bool}`; `x, y` is the note's centre, `id` is unique, `text` at most 200 characters, `size` absent = `m` |
| `hidden` | what the eyes switched off: `{sites, locations, roles, kinds, devices, edges}`, each a list of names (or ids); `edges` holds single lines hidden from their right-click menu, by the map's edge id, and is written only when there is one. Any other group is a 400; the flat list older views saved still loads as `devices`. |

A value outside those shapes is a 400 naming the key. Keys are device ids, so
a shared view's `links`, `nodes` and positions can name devices a viewer may
not see; the map shows only the ones they can.

### Card lines API

What a Diagram card shows under the device name is configured at four
levels, most specific first: the device, the saved view, the device role,
then the tenant or deployment global list, else the built-in default
(monitoring pill, IP, Loopback, Serial). An empty list means name only.
The global and per-role lists are edited in
[Settings → Devices & maps → Topology → Card lines](#card-lines).

- `GET /api/topology-card/` - the effective config for the active tenant,
  readable by any member: `{fields, role_overrides, source, available, pills,
  defaults, max_fields}`. `role_overrides` is keyed `role:<slug>`.
- `GET/PUT /api/deployment/topology-card/` (deployment admins) and
  `GET/PUT /api/tenant-settings/topology-card/` (tenant admins, with
  `override` and `deployment_defaults`) edit `card_fields` and
  `role_overrides`.
- `PATCH /api/devices/<id>/` with `{"topology_card": [...]}` sets one
  device's lines (`device.change`); `null` inherits again.

Keys come from `status`, `monitor`, `primary_ip`, `secondary_ip`, `oob_ip`,
`loopback`, `serial`, `asset_tag`, `device_type`, `manufacturer`, `platform`,
`software_version`, `warranty_end`, `role`, `description`, `cluster`,
`virtual_chassis`, `region`, `site`, `location`, `room`, `rack`, `cabinet`,
`tags` and `cf_<key>`, at most 8 per list; an unknown key is a 400. See
[Tenant settings](../architecture/tenant-settings.md) for the resolution
rules.

On the card the name is bold and centred, and each line under it shows its
value - alone where that is unambiguous, with a short prefix where a bare
value could be taken for another line:

| Key | The card shows |
|---|---|
| `primary_ip`, `secondary_ip` | the address: `10.0.0.11` |
| `loopback` | the address, `+N` when the device has more: `10.255.0.11 +1` |
| `oob_ip` | `OOB 10.9.0.11` |
| `serial` | `SN FDO2231X0AB` |
| `asset_tag` | `Asset A-00123` |
| `rack` | `Rack R12 · U20` |
| `cabinet` | the DIN cabinet and its rail: `Cabinet C1 · A` |
| `virtual_chassis` | the stack and the member's position: `Stack core-1 · 2` |
| `cluster` | `Cluster prod-esx` |
| `warranty_end` | the last covered day, in your date format: `Warranty to 2027-03-01` |
| `description` | the description on one line: `Core switch, hall B` |
| `software_version` | the version as stored: `IOS-XE 17.9.4` |
| `device_type`, `manufacturer`, `platform`, `role`, `region`, `site`, `location`, `room` | the name; `region` is the site's |
| `tags` | the tag names, comma separated |
| `cf_<key>` | `Label: value` |

Lines without a value are skipped, and at most six show. `cluster` has no
value while the device's cluster field is hidden ([Settings → Devices & maps → Devices → Device fields](../reference/app-settings.md#devices-fields)),
and the picker does not offer it then. `status` and
`monitor` are pills, not lines, and at most one shows, inside the card's
top-left corner: `monitor` shows the monitoring pill while the device is
down or degraded and wins over `status`, which shows the lifecycle status
pill whenever it is listed. A card keeps room for the pill whenever its
list can show one, so a device going down never resizes it.

A photo's caption shows the same values on one line after the name,
joined by ` · ` (a rack line reads `Rack R12 U20` there, a stack
`Stack core-1 2`), with the pill
after them - see [Photo nodes](#photo-nodes).

### PDF export API

`POST /api/topology/export/pdf/` lays a drawing out on one sheet of paper and
returns the PDF as a download (`Content-Disposition: attachment`). It is
`POST /api/diagram/export/pdf/` for the topology: that endpoint draws other
diagrams too, by `kind` - an application's
[flows](application-flows.md#application-map) are
`"kind": "application-flows"`, which needs `applicationflow.view` where the
topology needs `device.view`; their print links are
`/api/diagram/export/pdf/<token>/?kind=application-flows`. The body:

| Field | Shape |
|---|---|
| `kind` | `topology` (the default) or `application-flows` |
| `svg` | the drawing, as the Diagram's SVG export draws it (required) |
| `title` | the sheet's title, usually the view name; else `meta.view`, else `Topology` |
| `paper` | `{size: a4\|a3\|letter\|tabloid, orientation: landscape\|portrait}`; A3 landscape when absent |
| `meta` | `{view, filters}` for the title block. `tenant` and `generated_at` are accepted and ignored: the block names the session's tenant and is dated by the server's clock, as is the file name. |
| `title_block` | `false` leaves the title block off; `true` by default |

The drawing is scaled to fit inside 10 mm margins, keeping its shape, and
placed at the top of the page, centred across it, above a 14 mm title block: the title, then the tenant and filters,
then the date, the Danbyte version and `Page 1 / 1`. A small drawing is
enlarged to at most 1.5 times its size on screen. Text is Inter, embedded
from the server's own copy (`api/pdf_fonts/`, SIL Open Font License).

Anyone signed in with an active tenant and `device.view` (at any scope) may
call it; otherwise it is a 403. One PDF is made at a time per user, and two
at a time across the whole server - a rack's or a cabinet's
([racks](../dcim/racks.md#api-the-elevation-as-a-pdf),
[cabinets](../dcim/cabinets.md#api)) counts too; a request past either is a
429 (try again in a minute). A render is stopped after 30 seconds - well inside the
web worker's own timeout - and answered with a 413.

The SVG is rebuilt from an allowlist before it is drawn: shapes, paths,
text, clip paths, `<symbol>`/`<use>` and `<image>`, with each attribute
value checked. A DOCTYPE or entity declaration, markup that is not an SVG,
or an embedded image that is not what it claims is a 400. Scripts,
`foreignObject`, event handlers, `style` and `class` attributes, CSS
`@import` and `url()` values, and external references are dropped; a
`<use>` must point at a `<symbol>` in the same drawing. The renderer reads
nothing from the network: only the posted drawing, `data:` images, the
vendored fonts and device-type photos under `/media/device-type-images/`.

| Limit | |
|---|---|
| Request body | 10 MB (413) |
| SVG | 8 MB, 60,000 elements, 80,000 characters of text (413) |
| Each embedded image | PNG, JPEG or WebP as a `data:` URI; 3 MB and 36 million pixels (413) |
| Render | 30 seconds (413) |

The element, text and size limits count the drawing as it is drawn: a
`<symbol>` costs what it holds each time a `<use>` draws it, and a clip path
each time it clips something (path data counts against the 8 MB). All text
inside a `<text>` counts, whatever element it follows.

Rendering time grows with the text on the map: 600 cards with 1,500
labelled links take about 7 seconds.

`?print=1` answers `{"url": "/api/topology/export/pdf/<token>/"}` instead of
the file. The PDF is kept for five minutes, and only the same user in the
same tenant can open the link; anyone else gets a 404. A user keeps one
such PDF per tenant: a newer one replaces it, and the older link is a 404.
`GET` it to open the PDF in the browser, whose viewer prints it at the paper
size, or add `?download=1` to save it. When the server's cache cannot keep
the PDF (or read it back), the answer is a 503; try again in a minute, or
ask for the PDF without `?print=1`.
