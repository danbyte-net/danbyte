---
icon: lucide/rotate-3d
---

# Panel and 3D model of a device

The **Panel** card on a device's **Overview** draws its front with the ports, so that you can see which are in use and work on them.

| View | What it shows |
|---|---|
| **Photo** | The photo of the device type, with the ports marked on it |
| **Rendered** | A drawing in true size, made from the ports |
| **3D** | The [3D model](#3d-model) |

Set up the photo, the drawing and the model on the [device type](device-catalog.md).

## Work on a port {#right-click-menus}

- Point at a port for its type, speed, VLAN, addresses and the other end of its cable.
- Click it to open it.
- Right-click it to open, connect, trace, disconnect, reserve, mark as connected or edit it.
- Right-click a module bay to install, open, replace or remove a module.

You see what you may do. Connecting needs *add* on cables, for example. The same menus are on photos of racks, stacks and cabinets, and in
3D.

### Status of a part {#part-status}

Disks, power supplies and fans show their status as a color. Click or right-click one to change it. It needs *change* on inventory
items.

## What the colors mean {#the-panels-key}

| Color of a port | Means |
|---|---|
| By speed, on the scale under the panel | It has a cable, or SNMP reports it up. In 3D also a port that is marked as connected |
| Red | SNMP reports it down |
| Amber | It is reserved |
| Only an outline | It is free |
| Dashed or grey | It is turned off |

The dots on the ports come from the last [SNMP poll](../features/snmp-discovery.md#poll-a-device). They never change what is written in
Danbyte.

An administrator chooses the text on the ports and the rows of the pop-up under **Settings → Devices & maps → Devices**. A device's
**Port labels** can differ from that, and the **Labels** switch on the card hides them in your browser.

## 3D model {#3d-model}

A device uses its own model, else that of its type, else one [made by Danbyte](model-packs.md#generated-models). The card says which.

Drag to turn, right-drag to move and scroll to zoom. See
[Moving around in 3D](../features/floor-plans/3d.md#navigate-3d).

| Button | |
|---|---|
| **Front**, **Rear**, **Top** | Straight at that side |
| **3D** | At an angle |
| **Mid bay**, **Lid** and others | Opens that part of the device. Only on models that have [parts that open](#open-parts) |
| **Reset view** | Back to how the side looked at first |
| **Ports** | Outlines every port in the color of its speed and makes the plugs see-through. A port in use is filled |
| **Stack** | Draws the whole [switch stack](virtual-chassis.md#on-the-device-page) with its cables. With **Ports** on, every member shows its port colours |
| **Display** | How [pluggables](model-packs.md) and stack cables are drawn. **Show mounted** draws a device that is [mounted on a floor plan](devices.md#room) with the wall, ceiling or pole it hangs on |
| **Fullscreen** | |

Installed modules show in their bays. Click one to see it, or right-click to change it.

### Parts that open {#open-parts}

Some models can open, for example to show the drives behind the front. Their views are beside **3D**, or under **Views** when there are more than three.

- Press a view to open it. Press it again, or press **Front**, to close it.
- You can click the modules and ports in the opened part, and turn the model as always.
- The address of the page follows the view. Copy it to show somebody the same.
- **Show in 3D** at a module bay, under **Components → Hardware**, opens the view that the bay is in.

It is only how you look at it. Nothing is saved, and in racks and rooms the device is always closed.

To give the device a model of its own, press **Upload** on the **3D model** card. It takes GLB, glTF, STEP, IGES, STL and OBJ.
**Remove** goes back to the type's. **Map ports** places the ports on the model. All three need *change* on the device. See
[3D models](device-catalog/3d.md#3d-models).

## Find the device in the hall {#locate}

**Locate** makes the device's beacon blink on its 3D model, in the 3D room and on photos, for 30 minutes. The menu shows who turned it on, and
renews it or turns it off. It needs *change* on the device and is written to the change log.

It is only in Danbyte. It doesn't light the lamp on the real device.

## Cables from the device {#topology-card}

The **Topology** card shows where the cables go. **Paths** lists each port with the way to the far end, through patch panels.
**Map** draws the devices around it. A dashed line is a neighbour that LLDP reports without a cable in Danbyte. Click it to add the
cable. **Incomplete** marks a way that ends nowhere.
