---
icon: lucide/share-2
---

# Topology: how it works

How the [topology map](../features/topology.md) is built, with the numbers and the reasons. For developers of Danbyte. Names in
parentheses are modules: `api/…` in the backend, the others in `frontend/src/components/topology/`. Sizes are pixels on the canvas at 100 %.

## The graph {#graph}

`api/topology_views.py` makes the graph from cables. It walks through patch panels, so a run through two panels is one edge with the panels in
`via`. Everything is limited to the active tenant and to the devices the user may view. A panel the user may not view isn't walked, because the
far end would show that it exists.

- The number of queries is the same however large the map is. Each extra (`card`, `link_ips`, `photo`) is asked for by name and costs a few
  queries more (`api/topology_enrich.py`). The plain graph stays small for the summary, the traces and the site map.
- The grouped map is counted in the database and never builds the graph of devices. It costs as much as it has groups.
- More than 500 devices (`LARGE_TENANT`) open grouped, because the ungrouped map loads the whole tenant.
- The page asks with `POST` when it has a list of devices. A few hundred ids are longer than the 8 KB a request line may have.
- A trace goes from an outlet to its inlet, but not from an inlet to its outlets. One inlet feeds many, and to guess one would be worse than to
  stop.

### What stands for several devices

A switch stack, a cluster and a PLC station are each drawn as one thing.

| | Grouped where | Id on the map |
|---|---|---|
| Virtual chassis | In the browser, a frame round its members (`diagram/chassis.ts`) | `vc:<id>` |
| Cluster | On the server, a card with counted lines. Open, it uses the frame of a stack | `cl:<id>` |
| Station | On the server, last. The cables of the modules end on the controller | The controller's |

A device can stand in one frame only. A chassis wins over a cluster, because a chassis is one switch with one control plane and a cluster is a group
of separate hosts. Two hosts are the least that make a cluster card.

Members are never stored in a view. The view keeps the chassis, and the server reads its members each time. A member added later is then on the
map without anybody editing the view.

### Addresses on a cable

- Two ends share a prefix when the address with its length gives the same network. The length is the address's own, else its prefix's, so a /31 out of
  an aggregate stays a /31.
- VRFs aren't compared. A cable connects its ends whatever their routing tables are.
- Every member of a LAG reports the LAG's prefix.
- The map draws it only from /24 and /64 and smaller (`diagram/link-labels.ts`). A larger prefix is a LAN and says nothing about one cable.

### Photos

A marker finds its port as on the faceplate: `{position}` becomes the member number, then the marker's stored key is tried, then the port's name, then either
without regard to case and spaces. It is matched against all ports of the device, not only the cabled ones. A marker for a port without a cable is
then left out, and doesn't move to a cabled port that fits less well.

## Drawing the diagram

`diagram/` is almost all pure functions: boxes in, lines out. The same data gives the same drawing on the canvas, in each export and in the tests.

1. The graph is ranked and laid out by its cables (`layout.ts`).
2. Each card is measured (`diagram/card-layout.ts`).
3. Each cable gets a side and a place on both cards (`diagram/anchors.ts`).
4. The lines are routed (`diagram/plan.ts`, with `lanes.ts` for elbows and `arcs.ts` for arcs).
5. Labels are placed on the finished lines (`diagram/label-placement.ts`).

It runs in a web worker, so a large map doesn't freeze the page. The worker loads the app's own Inter font before the first layout. Text measured in
another font would give other card sizes than the page draws. Without workers, it runs on the page.

A drag only routes the elbows again that the moved card is or was in the way of. Changing between Simple and Detailed, the line or the labels
keeps the ranks.

### Ranks

BGP sessions and dependencies never move a card. Two devices of one role with a shared neighbour, such as an HA pair, stand on one tier.

The ranking is dagre's network simplex written again on flat arrays (`network-simplex.ts`). It makes the same choices in the same order, so each card lands
where dagre would put it. Only the time differs: a site with 2,400 devices takes a part of a second instead of seconds.

The gap between two tiers grows with the cables that cross it, 10 for each lane and 44 besides (`LANE_PITCH`, `GAP_HEADROOM`). That is why **Gap above** only
adds room: a gap can't be made too small for its cables.

Devices without a cable say nothing about the wiring, and a layered layout would spread them over far rows. They are packed in a grid under the map, one group
for each role (`diagram/pack.ts`).

### Cards

| | |
|---|---|
| Width | 88 to 240. A name can make it 480, and then it wraps |
| Lines | 8 in the list, of which at most 6 are drawn. The other two are the badges |
| Port marks (nubs) | 16 apart, at most 48 on a side. The rest goes round the corner |
| Group cards | 212, up to 424 for the name |

- A name is never cut, because a cut name can be the wrong device. A card line can be.
- A card keeps room for its badge when it can have one. A device that goes down then doesn't change the size of its card and move the lines.
- The Diagram keeps the middle of a card and not its corner. The same position then works for Simple, Detailed and a photo, which have different sizes.
- With room for bands, a larger mode moves the cards apart in their rows. That is only how it is drawn. It is stored first when you change something there.

### Lines

| Kind | How |
|---|---|
| Elbow | Straight out of the port, through the middle of a free corridor, and in. With no free corridor it goes round |
| Bendy | A curve that keeps to its side of the gap. When no curve is clear it becomes an elbow |
| Cyclical | An arc at least 16 above the cards under it. A longer arc goes 12 outside a shorter one |

- Elbows have lanes 12 apart and keep 8 clear of other cards.
- As the map's line, **Cyclical** is only used where a straight line would cross a card. The rest are bendy.
- Cables that leave one point part after 8, each at its own depth. Otherwise you couldn't see which is which.
- When room is short, labels go first and lanes close up after that.
- A breakout with ports at both ends has two split points. The end of the cable, A or B, says which port belongs to which.
- In a stack, a cable never leaves on the side that faces another member.
- A circuit is never put together with a LAG or with the cables between the same devices. It is a provider's service and not a cable.
- Arcs and curves follow the rule of draw.io for curves, so the exported file has the same line.

### Labels

A port name is written on its own cable, which breaks for it. Beside each other, a name can then not be read as its neighbour's. The order is port names,
addresses, then the prefix or the count in the middle. A label without a free place on its own line is left out, and never moved to another line. When both
addresses don't fit, IPv6 goes and IPv4 stays. An address is never cut.

### Photos

All photos have one scale: a 19-inch device is 480 wide. A cable goes straight up or down from its port to the edge of the photo and is routed from there. It
never runs over another cabled port. Of two ports above each other, the upper goes up and the lower goes down, as on a real switch.

When a photo can't be loaded, the card is drawn. Danbyte never makes up a picture of a device.

### Large maps

| From | |
|---|---|
| 60 devices | The Hierarchy tab suggests the Diagram |
| 200 cards | Only the cards on the screen are drawn (`diagram/presize.ts`) |
| 500 cards | The small overview is one picture |
| 24 photos | A photo is a plain box under 35 % zoom. With fewer photos, under 12 % |

The least zoom is 5 %. A map that needs less opens on a part of it: the device in focus, else the one with the most cables, and up to 24 cards near it
at 30 % or more (`opening-view.ts`). Devices without a cable never fill that part.

## Bands and zones {#bands}

A band owns no list of cards. A card belongs to the band that its middle is in (`diagram/bands.ts`), so dragging a card is all it takes to move it, and the
two can't disagree. A zone owns nothing at all. That makes it safe to draw one over a map that someone else arranged.

A band that **Arrange** made keeps the roles or types it was made from (`rule`). When it runs again, a band is found by the roles it shares most with the old ones.
A name or color that a user gave it then stays, also when a role moves.

A row wraps after 12 cards or 2,400 pixels. Between two rows there are 48, for the lanes. An elbow never runs along a band's title.

++delete++ never deletes a band or a zone, because the cards are what a user usually means.

## Saved views {#views}

What a link can carry is in the address: filters, tab and display. What it can't is in the view's `state`: positions, bands, notes, hidden objects
(`view-document.ts`). The first is undone with the browser's Back button, the second with Undo, 100 steps.

- Each tab has its own positions, because the cards have other sizes.
- Only a tab that was arranged is stored. The others go on laying themselves out as devices are added.
- A save keeps the positions of cards the user may not see. Otherwise saving a shared view would move somebody else's cards.
- Hiding is stored by group. A role hidden today also hides the switch that gets it tomorrow.
- `updated_at` protects against saving over someone else. The server refuses, and nothing is merged.
- The default view is on the tenant's settings and not on the view. Choosing it doesn't count as a change of the view.
- The change log keeps which keys of `state` changed and their size, not the arrangement itself. A state can be 8 MB.
- An address with any other parameter gets `view=none`. Clearing its last filter then doesn't jump to the default view.

Views from the time of the Wiring and Flat tabs open on the Diagram, with their positions brought over once (`retired-box.ts`).

## Routing {#routing}

`GET /api/topology/routing/` gives the whole tab in one call. A line stands for all sessions, adjacencies or routes between two routers in one table and area
or level. Both ends of a BGP session fold into it.

- An OSPF or IS-IS adjacency is worked out from what is documented: both interfaces run the process in the same table, and are cabled together or share a
  prefix. Host routes don't count.
- With one VRF chosen, the VPNv4 and VPNv6 sessions of the global table between routers that run it stay. Without them the PEs would look unconnected.
- An AS box is a zone, laid out with at most 6 routers in a row (`routing/routing-model.ts`).
- When all lines in an AS box would say the same, the legend says it once (`routing/routing-labels.ts`).
- Checks only read what the map returned. They aren't compliance rules.

## Export {#export}

The canvas and all files come from one plan (`diagram/to-document.ts`). The browser makes the SVG, the PNG and the draw.io file. Files are always light, so that they
can be printed.

| Format | Worth knowing |
|---|---|
| SVG | Only shapes and text, no HTML, so that Inkscape and Illustrator can edit it |
| PNG | The SVG at twice the size, with Inter in it. Kept under about 16.7 million pixels, above which Safari draws nothing |
| draw.io | Text is Helvetica, because few computers have Inter |
| PDF | The server lays out the browser's SVG (`api/topology_export.py`, `api/drawing_pdf.py`) |

In draw.io, text can't follow a curve, so labels on a curve are straight. Lines are written before the cards, so they go under them.

A browser can't be made to print at a paper size, so the size is in the PDF. The server rebuilds the SVG from a list of allowed parts
(`api/svg_sanitize.py`), reads nothing from the network, and makes the PDF in a process that is stopped after 30 seconds. The limits count a symbol each time it
is used. Text takes the time.

For a report of several views, each is opened in a hidden frame of the real map page, one at a time, and drawn as **Export** draws it (`report-bridge.tsx`). A
second copy of the loading and layout would drift from the first. A view has 90 seconds.

## Tests

`api/tests_topology*.py`, and beside the modules in the frontend. `diagram/__snapshots__` holds the drawings of a small network in each mode. `*.perf.test.ts`
keeps the time of large maps.

## Not confirmed

The times for a site with 2,400 devices are from the older text and weren't measured again.
