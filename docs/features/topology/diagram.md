---
icon: lucide/chart-network
---

# Topology: the diagram {#diagram-view}

The **Diagram** tab draws the map as you would draw it for a change ticket. You choose what each card says, how the lines run
and whether a device is a card or a photo. The choices are under **Display**, and are saved with the
[view](views.md).

## What a card says {#card-lines}

A card has the device's name and up to six lines under it. By default they are the IP address, the loopback and the serial
number, and a badge when the device is down or degraded.

You can set the lines in four places. The first one that has its own list is used, and lists are never added together:

| For | Set it in |
|---|---|
| One device | Right-click its card, **Card lines…**, or **Topology card** on the device's form |
| One map | **Display → Card lines** |
| All devices with one role | **Settings → Devices & maps → Topology → Card lines** |
| All devices | The same card, under **All devices** |

1. Choose **Custom**. The list starts with the lines in use now.
2. Press **Add line** and pick one: addresses, hardware, place, cluster, tags or a custom field.
3. Drag the lines into order, then save.

**Name only** shows nothing but the name. **Inherit** goes back to the next place in the table. A line without a value is
left out.

## How lines run {#line-types}

| **Display → Lines** | |
|---|---|
| **Straight** | Straight from one device to the other |
| **Elbow** | Right angles, going round other cards |
| **Bendy** | A curve. It becomes an elbow where a card is in the way |
| **Cyclical** | An arc over the cards in between. Good for a row of switches where the first is cabled to the last |

A line can have its own type. Click it and use **Line** in its panel. **Flip the arc** puts a cyclical line on the other side.
Right-click a card, or a [band](build.md#bands-and-zones), to set the type for all its cables.

When several are set, the line's own type is used first, then the device's, then the band's, then the map's.

## Text on the lines {#link-labels}

**Display → Labels** turns on **Subnets**, **IPs** and **Ports**.

- A prefix and its addresses show only when both ends are in the same prefix, and it is /24 or smaller for IPv4 or /64 or
  smaller for IPv6.
- A label with no free space is left out. Point at the line or click it to see it. Moving the cards further apart helps.

### Names of ports {#port-names}

**Display → Port names** shows a port by its **Name**, its **Label** or its **Description**. With **Description**, a patch
panel shows what is plugged in, such as *Desk 12*. A port with nothing in that field shows its name.

A device can have its own choice under **Topology card** on its form. It then wins over the map's.

## Photos instead of cards {#photo-nodes}

**Display → Draw as → Photo** shows each device as the front photo of its type, with every cable on the port it is
plugged into. To change one device, right-click it and choose **Show photo** or **Show card**.

You need a front photo on the device type, with its [photo ports](../../dcim/device-catalog/panel.md#photo-ports) marked. Without the
marks, the cables end on the edge of the photo. Without a photo you get the faceplate, or else the card.

| Choice | |
|---|---|
| **Cables to → Ports** or **Edge** | Edge ends the cables at the edge of the photo, for a calmer map |
| **Photo size** on the device, its type or its role | **Rack width** draws every 19-inch device equally wide. **Own size** is for small devices such as a DIN rail switch |

A map with photos runs from top to bottom, like a rack.

## Switch stacks {#virtual-chassis-stacks}

The members of a [virtual chassis](../../dcim/virtual-chassis.md) stand together in a frame with the name of the stack.
Drag the name to move them all, and click it to open the virtual chassis.

**Display → Virtual chassis** puts the members **Top-down** or **Left-right**. **Off** draws them apart. Select one stack for
its own toolbar: turn it, move the name to another side, or **Unstack** it.

Cables between two members of a stack aren't drawn.

## Clusters and PLC stations {#grouped-clusters}

**Display → Group clusters** draws the hosts of a [cluster](../clusters.md) as one card with the number of hosts. A line from it
counts the cables, such as `4x`. Double-click the card to open it into a frame with its hosts. It needs *view* on clusters, and
at least two of its hosts on the map. A switch stack stays a stack even when it is also in a cluster.

A [station](../../dcim/stations.md) is one card with the number of its modules. Turn on **Display → Station modules** to
see each module.
{ #plc-stations }

## Related

- [Bands, zones and layout](build.md)
- [Export](export.md)
