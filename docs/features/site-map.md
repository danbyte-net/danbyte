---
icon: lucide/map
---

# Site map

The site map shows your sites on a map of the world, with the circuits, tunnels and cables between them and whether something is down. Find it under **Maps → Site map**.

![Four sites with the circuits between them, each with its speed](../assets/maps/site-map.png)

An administrator chooses where the map itself comes from. See [Map tiles](site-map/tiles.md).

## Put your sites on the map {#placing-things}

The easiest way is the address: open the site's form, fill in the **Address** and leave the field. Danbyte looks it up at OpenStreetMap and fills in the coordinates. **Find on OSM** shows other matches.
{ #placing-a-site-from-its-address }

On the map:

1. Choose **Layout**.
2. Click a site under **Sites** at the left, then click its place.
3. Drag a site to move it. It is saved at once.

You need *change* on the site.

**Devices** places a device, such as a camera or an access point outdoors. **Markers** places anything else, such as a gate or a generator. A camera shows what it covers: set the direction, angle and reach in its panel.

A site can have its own **Marker color** and **Marker icon** on its form.
{ #site-colors-and-icons }

## Read the map

The ring round a site has the color of the worst check there. The number at the top left counts what is down or degraded. Click it to go there.
{ #chrome-and-memory }

A line between two sites is there when both are on the map and one of these connects them:
{ #what-draws-a-line-between-two-sites }

| Line | Needs |
|---|---|
| [Circuit](circuits.md) | One end at each site |
| [Tunnel](vpn.md) | One end at a device or VM at each site. A hub has a line to each spoke |
| Cable | One end at a device at each site |
| Circuit to a [provider network](circuits.md#provider-networks) | One end at a site. The network gets its own marker between its sites {: #provider-networks } |

Click a line for its speed, provider and ports. Click a site or device for its panel, and **Trace** on a device to follow a cable. A tunnel between more than two equal sites isn't drawn.

### Color and speed {#link-speed-on-the-map}

| **Display → Color by** | |
|---|---|
| **Type** | Circuits blue, tunnels violet, cables amber, unless they have a color of their own |
| **Status** | The color of the status |
| **Speed** | The [speed that Danbyte knows](circuits.md#link-speed-on-the-site-map) |
| **Utilization** | How busy the line is now |

**Utilization** needs devices that are [polled by SNMP](snmp-discovery.md#scheduled-polling) at least twice. Each half of a line shows the traffic that leaves that end. It is grey when the last poll is more than two hours old. The figures are read
every minute.
{ #utilization }

**Display → Labels → Speed** writes the speed on the lines. Zoom in to see it on short ones.
{ #speed-labels }

### Find and hide {#the-layout-the-floor-planner-on-a-map}

- **Find on map…** finds sites, devices, markers and buildings.
- **Objects** lists all of them, with problems first. The eye hides a site with everything that belongs to it, or a whole role or region. ++h++ hides what is selected, and ++shift+h++ shows everything.
- **Display → Layers** turns whole kinds on and off, such as cables or dependencies.
- Markers close to each other become one with a number. Click it to zoom in, or turn off **Stack nearby markers**.
  { #close-markers-cluster }

What you choose here is kept in your browser.

**Display → Layers → Dependencies** draws which device [depends on](../dcim/dependencies.md) which.
{ #dependencies }

## Cables outdoors {#cables-mode-routes-for-the-outside-plant}

A cable is drawn as a curve between its ends. To draw it where it really lies:

1. Choose **Cables** and press **Draw**.
2. Click along the duct or trench, and press ++enter++.
3. Give the route a name and pick the cables in it.

Drag a point to move it, click **＋** to add one, and right-click one to delete it. You need *add* or *change* on cable routes, and *change* on each cable.

To connect a cable from the map, click a device and press **Connect** at a free port.
{ #cabling-on-the-map }

More than ten cables between the same two places are one line with the number. Click it for the list.
{ #cable-bundles }

## Buildings {#building-outlines}

1. Choose **Layout** and press **Outline**.
2. Click the corners of the building, and press ++enter++.
3. Pick the **Site** and the [location](regions-locations.md#add-a-location) that it is.

Click a building to see what is in it and to open its [floor plan](floor-plans.md). With **Opens** you choose another plan to open. **Locked** protects it from being moved. It needs *add* on site-map outlines.

The colored areas behind the markers are [regions](regions-locations.md#map-boundary-from-openstreetmap) with an outline.
{ #region-boundaries }

### Make a floor plan from the map {#new-floor-plan-from-this-view}

1. Choose **Layout** and press **New floor plan**.
2. Drag a box over the area, or press ++enter++ for all you see.
3. Check the **Name**, **Site** and **Cell size**, and press **Create**.

The plan has the map as its background and your buildings on it. It then shows on the map as a dashed box. See [Start a plan from the site map](floor-plans/backgrounds.md#start-a-plan-from-the-site-map). When the map can't be read, choose **Create without
background**.
{ #floor-plan-footprints }

## If it doesn't work

| You see | Do this |
|---|---|
| A line is missing | Check that both sites are on the map, and that the circuit or tunnel has both ends |
| **Restricted** at an end | You may not view that device |
| No map behind the markers | See [Map tiles](site-map/tiles.md#if-the-map-is-empty) |

## Permissions {#permissions}

Each kind of object needs *view* on it: sites, devices, cables, cable routes, circuits, tunnels, provider networks. What you may not view isn't drawn and isn't counted.

A small map is also on the [dashboard](dashboard.md), on sites, locations and devices, and above the list of circuits.
{ #the-map-elsewhere-the-map-widget }

Use the API: [Site map API](../reference/api/site-map.md). How it works inside: [Site map: how it works](../architecture/site-map.md).
