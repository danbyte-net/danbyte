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
| Go back to the first view | The round arrow, **Reset view**, or ++0++ with the pointer over the rack |
| Find the ports | **Ports** outlines every port in the color of its speed and makes the plugs and cables see-through. A port in use is filled |
| Choose what is drawn | **Display** |
| Hide or show the cables | ++k++ with the pointer over the rack |
| Put the lids on the cable managers, or take them off | ++l++ with the pointer over the rack |
| Save a picture | **PNG** |

**Display** has these choices. Your browser keeps them, and the 3D room uses the same ones:

| | |
|---|---|
| **Pluggables** | Shows, ghosts or hides transceivers and plugs |
| **Port labels** | The names on the ports |
| **Blank panels** | Blanking panels in empty units |
| **Cables** | All cables in this view and the plugs on them. Key **K**. They are on again when you open the page |
| **Cables in racks** | Shows, ghosts or hides cables with a [route in the rack](cables.md#cable-ways). **Hide** also takes the plugs out of the ports |
| **Cable shape** | How short patch cables hang, see [Cable shape](cables.md#cable-shape) |
| **Stack cables** | Shows, ghosts or hides stack cables |
| **Lids** | The [lids of the cable managers](cables.md#lid). ++l++ does the same |
| **Cable manager fill** | Colors the cable managers by how full they are |

The rack is drawn without its doors here. They show in the [3D room](../../features/floor-plans/3d.md).

### Connected racks {#connected-racks}

**Connected racks** shows the racks this one has cables to beside it, with those cables. The racks with the most cables stand nearest. It is only a picture: the racks stand in a row, not as on the floor plan, and the way of the cables between them isn't stored.

| To | Do this |
|---|---|
| See more than the first four racks | **Show 4 more** in the toolbar, up to 24 racks |
| See which cables go to a rack | Point at the rack |
| Open a rack | Click it, then **Open rack** |
| Select a device or a port in it | Click the rack, then the device or the port |
| See all of them | **Front**, **Rear** or **Reset view** |

**Connected racks** is greyed out when the rack has no cables to other racks. Cables to a device that isn't in a rack don't count, and a cable to a patch panel counts for the rack the panel is in. You only see cables, devices and racks you have access to.

### Look {#look}

The **Look** card on a rack or a rack type says how the rack is drawn: the frame, doors, side panels, top, base and color. A rack uses what its type has, for each field you leave on
**Type's**. Without a type it is a black cabinet with perforated doors.

- **Kit** draws a real model of rack from a [model pack](../model-packs/format.md#rack-kits).
- **Blanking fill** draws blanking panels in the empty units. They aren't devices and don't count as used. **Display → Blank panels** hides them for you.

#### Move the posts {#move-the-posts}

Many racks have posts that can be moved front to back. Two fields in **Look** say where they stand:

| Field | |
|---|---|
| **Front rail (mm)** | From the front of the rack to the front posts |
| **Rail depth (mm)** | From the front posts to the rear posts |

Set them on the rack type, or on one rack that differs. Devices and the cable managers on the front posts move with them. When you move the front posts and **Rail depth** has a value, the rear posts
move along.

The rack type can have limits under **Movable posts**. Danbyte then refuses a place outside them, and any place where the posts would stand outside the rack. Racks you already have stay as they are
until you change their posts.

## Export {#export}

**Export** in the toolbar saves the rack as you see it, always on white.

| Format | Good for |
|---|---|
| **PNG** | A ticket or a wiki page |
| **SVG** | A drawing you can enlarge. The photos are in the file |
| **PDF…** | One sheet of A4, A3, Letter or Tabloid with a title block, for the rack's door |
| **Print** | The same PDF in a new tab. Print it at **Actual size** |

**Render** has no drawing for paper. The PDF and SVG then have the photos.
