---
icon: lucide/rotate-3d
---

# Racks: elevation and 3D {#rack-elevations}

The rack's **Overview** draws the front and the rear beside each other. Point at a port to see its cable, and drag a device to move it to another unit.

| Shows | |
|---|---|
| **Names** | Blocks with the name, in the color of the device's role |
| **Images** | The [photos](../device-catalog/panel.md#rack-face-images) of the device types |
| **Render** | The panels with their ports, in true size |

A device with full depth shows its rear on the other side. Where there is no picture of it, its place is striped.

Horizontal [cable managers](cables.md#pathways) are drawn in their units. Give one an accessory type from a [model pack](../model-packs/format.md#rack-accessories) for its picture and its 3D model. Without one it is a plain plate.

Under **Display**:

- **Text** writes the names over the photos.
- **Ports** shows the ports with their state.
- **Pathways** draws [where cables run](cables.md#pathways), and **Fill** how full that is.
- **Show** keeps only what is mounted at the front or at the rear.

## Work on the ports {#live-ports-on-the-elevation}

With **Ports** on, ports have the [same colors](../device-panel.md#the-panels-key) as on the device's page. Click a port with a cable to follow it to the other end.
Right-click a port to connect, disconnect, reserve or edit it, or a module bay to install a module.

A number such as `38 / 48` on a device says how many of its ports are in use.

## The rack in 3D {#the-rack-in-3d}

Choose **3D** in the toolbar. You move around as in [the 3D room](../../features/floor-plans/3d.md#navigate-3d).

![The rack in 3D, with its devices in the color of their role](../../assets/racks/rack-3d.png)

| To | Do this |
|---|---|
| Look straight at it | **Front** or **Rear** |
| Go closer to a device | Double-click it |
| See the cables | **Cables in racks**: **Show**, **Ghost** or **Hide** |
| See patch cables hang | **Cable shape → Natural**, see [Cable shape](cables.md#cable-shape) |
| Hide the transceivers and plugs | **Pluggables** |
| Save a picture | **PNG** |

The rack is drawn without its doors here. They show in the [3D room](../../features/floor-plans/3d.md).

### Look {#look}

The **Look** card on a rack or a rack type says how the rack is drawn: the frame, doors, side panels, top, base and color. A rack uses what its type has, for each field you leave on
**Type's**. Without a type it is a black cabinet with perforated doors.

- **Kit** draws a real model of rack from a [model pack](../model-packs/format.md#rack-kits).
- **Blanking fill** draws blanking panels in the empty units. They aren't devices and don't count as used. **Blank panels** in the toolbar hides them for you.

## Export {#export}

**Export** in the toolbar saves the rack as you see it, always on white.

| Format | Good for |
|---|---|
| **PNG** | A ticket or a wiki page |
| **SVG** | A drawing you can enlarge. The photos are in the file |
| **PDF…** | One sheet of A4, A3, Letter or Tabloid with a title block, for the rack's door |
| **Print** | The same PDF in a new tab. Print it at **Actual size** |

**Render** has no drawing for paper. The PDF and SVG then have the photos.
