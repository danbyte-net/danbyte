---
icon: lucide/share-2
---

# Topology {#topology-map}

The topology map draws your devices and the cables between them, from what is already in Danbyte. It can also show
VLANs, routing, circuits and dependencies. Find it under **Maps → Topology**.

![The diagram of two switches, a firewall and two servers, with a port name at each end of a cable](../assets/topology/diagram.png)

| To | See |
|---|---|
| Change what cards, lines and photos look like | [The diagram](topology/diagram.md) |
| Pick the devices yourself and draw bands, zones and notes | [Make your own map](topology/build.md) |
| Save a map, share it, or choose the one everyone starts with | [Saved views](topology/views.md) |
| See circuits, unknown neighbours and dependencies on the map | [More on the map](topology/layers.md) |
| See BGP, OSPF, IS-IS and static routes, or VLANs | [Routing and VLANs](topology/routing.md) |
| Export, print or edit in draw.io | [Export](topology/export.md) |
| Use the API | [Topology API](../reference/api/topology.md) |

## Open the map

1. Open **Maps → Topology**. The page lists the [saved views](topology/views.md#topology-views-list).
2. Press **Open map**, or click the name of a view.
3. Press **Filters** and pick a **Site**, **Role**, **Status** or **Tag**.
4. Drag a card to move it.

You see the devices you may view, and nothing about the others. With more than 500 devices, the map opens grouped by site.
Double-click a site to open it, or choose **Display → Group by → None** to see every device.

A site, a location, a cable and a device also have a button that opens the map at that place.

## The four tabs

| Tab | Shows |
|---|---|
| **Diagram** | A card for each device and its cables. This is the one to print and share |
| **Hierarchy** | Tall cards with every cabled port. Good for a small network, up to about 60 devices |
| **Logical** | VLANs as bars, with the devices and VMs that use them. See [VLANs](topology/routing.md#logical) |
| **Routing** | Routers in a box for each AS, with their sessions and routes. See [Routing](topology/routing.md) |

On the Diagram, **Simple** draws one line between two devices and counts the cables, such as `2x`. **Detailed** draws every
cable with its port names.

## Read the map {#reading-the-map}

A card has the color of the device's role. A small badge in its corner says when the device is down or degraded.
**Legend** in the corner of the map explains the colors and lines.

| Line | Means |
|---|---|
| Solid | A cable |
| Thicker, `Po1 ⇄ Po10 · 2x` | A LAG with its cables. Turn it off with **Display → LAG bundles** {: #link-aggregation-bundles } |
| One line that splits | A breakout cable |
| Long dashes, `via panel-a` | Cables through one or more patch panels |
| Long dashes with a circuit ID | A [circuit between two sites](topology/layers.md#circuits-between-sites) |
| Short dashes | A neighbour that SNMP found, with no cable in Danbyte |
| Dotted | A BGP session |

To make a cable of a line with short dashes, click it, pick the **Cable type** and press **Create cable**. If the two devices have
several such links, the dialog also asks for the **Port pair**. It needs *add* on cables.

Point at a line to see its cable, speed and ends. Click a card to fade everything it isn't cabled to, and double-click it
to open the device.

### Panels {#detail-panels}

Click a card or a line for its panel, with the facts and **Open device** or **Open cable**. The panel of a cable lists the
patch panels it goes through, and the port, the addresses and the shared prefix at each end.

![A cable is picked: the others fade, and its panel has the type, the status and both ports](../assets/topology/line-panel.png)

### Patch panels {#patch-panels}

Patch panels are hidden, so a cable from a server to a switch is one line. Turn on **Display → Patch panels** to see each
panel and each cable.
{ #panels-collapsed-or-raw }

A device counts as a patch panel when all its cabled ports are front or rear ports, or when its role has **Patch-panel role** on.

### Color the lines {#edge-coloring}

| **Display → Color by** | Uses |
|---|---|
| **Cable** | The color of the cable itself. This is the default |
| **Type** | A color for each cable type |
| **Status** | The color of the cable's status |
| **Speed** | The speed of the interface, in the colors that ports have on the device's panel |
| **None** | One color |

## Find a device {#filters-focus-search}

- **Find on map…** fades everything that doesn't match a name, an address or a type. ++enter++ goes to the first one.
- **Focus** in a device's menu or panel shows only what is within 1 to 6 hops of it.
- **Objects** lists what is on the map: problems first, then devices by role, site or location, then cables. Click a row to
  go there.
  { #on-this-map-the-objects-sidebar }

### Hide things {#hiding-things-the-eyes}

The eye beside a row in **Objects** hides a device, a cable or a whole role, site or cable type. ++h++ hides what you have
selected. A role you hide also hides devices that get that role later. **Show all** or ++shift+h++ brings everything back.

Hiding leaves the positions alone, is saved with the view, and is left out of exports.

### Group by site or location {#big-graphs}

**Display → Group by** draws one card for each site or location, with its number of devices, and one line between two of
them with the number of cables. Devices without a site are under *Unassigned*.

A very large map opens on a part of it and says **Partial map**. Search for a device, or pan to see the rest.

## Keys {#keyboard}

| Key | |
|---|---|
| ++ctrl+s++ | Save the view |
| ++ctrl+z++, ++ctrl+shift+z++ | Undo, redo. Up to 100 steps |
| ++h++, ++shift+h++ | Hide what is selected, show everything |
| ++delete++ | Remove the selected notes, and the selected devices from a [hand-picked map](topology/build.md) |

Right-click a card, a line, a band or the empty map for what you can do there.
{ #right-click-menus }

## Permissions

| To | You need |
|---|---|
| Open the map | *view* on devices |
| See a layer on it, such as circuits, BGP sessions or dependencies | *view* on those objects too |
| See addresses on lines and cards | *view* on IP addresses |
| Save, change or delete a view | *add*, *change* or *delete* on topology views |
| Choose the default view | *set default* on topology views, or be a tenant administrator |
| Set a device's own card lines | *change* on the device |

How it works inside: [Topology: how it works](../architecture/topology.md).
