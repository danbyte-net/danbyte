---
icon: lucide/square-plus
---

# Floor plans: placing equipment

Put racks, cabinets and devices on the plan and arrange them. Press **Edit** first. It needs
*change* on floor plans.

## Place a rack, cabinet or device {#the-place-picker}

1. Press **Place…** (++p++) and search by name.
2. Click a row to place it in the middle of the view, or drag it onto the plan. Tick several
   rows and press **Place N** to place them side by side.
3. Press **Save**.

![The Place list, open over the plan. The badge on each row is the floor it is on already](../../assets/floor-plans/place.png)

The list starts with what belongs to the room near the pointer, then the plan's location, then the
rest of the site. Devices mounted in a rack or cabinet aren't listed, because they are placed with
it. An object can stand once on each floor.

**Objects** opens with **Not placed**: what is at this location and on no floor plan yet.

On a plan [made from a map](backgrounds.md#from-site-map), devices with a GPS position on the plan
come first, with **Place at GPS position**.

### Rooms are never set by placing {#rooms-are-never-set-by-placing}

When you drop a device in another room's area, a card offers **Set room**. It needs *change* on
the device. To do it for the whole floor, choose **Place… → Set rooms from areas…**.

## Show on floor plan {#show-on-floor-plan}

On the page of a rack, cabinet, device or room, press **Show on floor plan**. The plan opens close up
on the object, with a ring around it and its panel open. For a device in a rack or cabinet, the
ring is around the rack or cabinet and the panel shows the device.

The arrow beside the button has **Floor plan 3D**. It goes right up to the device. In a rack, the door in front of it opens.
When the object is on several plans, pick one in the list.

## Other tiles {#open-a-tile-type}

Aisles, cooling units, cameras and other things on a floor are tiles with a *tile type*. Add the
types you need under **Customize → Floor tiles**, with a name, a color, an icon and a size in cells.
Each device role also works as a type.

Pick **Tiles** (++g++), click a type, then click a cell or drag a rectangle. You can link the tile
afterwards to a rack, cabinet, device, power panel, power feed, cooling source or another floor plan.
A tile linked to a floor plan opens it.

| Tick on a tile type | What it does |
|---|---|
| **Background zone** | Lies under other tiles, for example a hot or cold aisle |
| **Camera field of view** | Draws what a camera sees |
| **Perforated floor (3D)** | Draws grate tiles in 3D |

A type's page lists every tile that uses it. A type in use can't be deleted.

## Move, turn and size

| To | Do this |
|---|---|
| Move | Drag, or use the arrow keys |
| Turn 90° | ++r++. The thin bar in a tile is its front |
| Resize | Drag a corner |
| Select several | ++shift++ + click, or ++shift++ + drag on empty floor |
| Turn, retype or mount several | Use the bar that appears: **Front faces**, **Set type…**, **Mounting** |
| Undo, redo | ++ctrl+z++, ++ctrl+shift+z++, up to 100 steps |

On a grid, tiles take whole cells and can't stand on each other. Only zones may lie under other
tiles, and [mounted devices](#mounting) may hang over them. Racks and cabinets stand at their
[real size](#real-size) instead.

### Racks at their real size {#real-size}

A rack or cabinet with an outer width and depth, its own or its type's, takes that size on the
plan. One without takes one cell.

Cable managers that stand outside the rack show as a narrow strip at its side. They count when racks
overlap, snap or line up. When two racks share one manager, hide it on one of them under
[Pathways](../../dcim/racks/cables.md#pathways).

Drag one or more racks near another to put them side by side with the fronts in line. ++alt++ turns snapping
off, and ++alt++ with the arrow keys moves a tenth of a cell.

Racks placed in an earlier version keep their place and size until you change them:

| To | Do this |
|---|---|
| Give a rack its real size | Select it and press **Fit to size** |
| Put a row side by side | Select a rack in the row, or several racks, and press **Line up row…** |

**Line up row…** asks which end **Stays in place** and for the **Gap (mm)** between the racks. The
plan shows the new places, and the card lists what is **In the way**: a wall, a door or another
tile. Nothing moves until you press **Line up**.

**2 racks overlap**, in the corner of the plan, counts the racks that would stand in each other at
their real size, cable managers included. In Edit it opens **Line up row…** for the first such row. Select a rack to see
what it overlaps and by how much.

### Free placement {#free-placement}

**Free placement**, at the foot of the tool rail, lets tiles stand anywhere, turn to any degree and
overlap. ++alt++ turns snapping off.

A device with a width and depth then takes its real size on the floor. For a tile placed earlier,
right-click it and choose **Fit to size**.
{ #true-size }

**Back to the grid…** moves every tile to the nearest cell. Racks and cabinets at their real size
stay where they are. It first shows how many move and which would then overlap.

## Mount on a wall, the ceiling or a tray {#mounting}

Select a device, for example an access point or a camera, and pick its **Mounting**.

| Mounting | What you can set |
|---|---|
| **Floor** | Nothing. Every tile starts here |
| **Wall** | **Height (mm)** above the floor, 2400 when empty. Its front turns away from the nearest wall |
| **Ceiling** | **Drop (mm)**, the length of the pole it hangs on. Empty is right against the ceiling |
| **Tray** | Which tray, and under it or on one of its sides. Under a tray it can have a **Drop (mm)** too |

**Above the floor** shows the height that gives. **Tilt (°)** turns the whole device at its mounting:
down on a wall or the side of a tray, up towards its front under a ceiling or a tray.

- To mount many at once, select them, press **Mounting** in the bar and pick **Ceiling**.
- Drop a device on a tray and press **Mount on tray …** on the card that appears.
- To have new tiles mounted from the start, set **Default mounting** on the device role or the tile
  type.

You can also set it on the device's own form, see [Place a device in a room](../../dcim/devices.md#room).

A device on a tray follows when the tray moves or gets another height. When the tray is deleted, the
device hangs from the ceiling at the same height.

A mounted device draws smaller than its cell, over what stands under it. It takes no floor space, so
an access point can hang over a rack. Racks, cabinets and zones always stand on the floor.

## How tiles look {#icon-tiles}

A placed device or rack has the color of its role. Its icon is the first of these that is set: the
device's own, its device type's, the tile type's, the role's.

These choices are under **Display → Objects**. When you may change the plan they are saved for everyone,
else they last for your visit. **Reset to default** [puts them back](3d.md#display-reset).

| Setting | What it does |
|---|---|
| **Object size** | **Readable** keeps small objects large enough to see. **Real** draws true sizes |
| **Detail** | **Auto** shows rooms from afar, rows closer and every rack up close. **Always full** draws everything |
| **Direction line** | Shows the line along the front of **All** tiles, of **Racks** and cabinets, or **Off**. A selected tile always shows it |
| **Tile icons** | Shows an icon in each tile |
| **Icons when zoomed out** | Small objects become icons, and crowded ones are grouped with a count |
| **Callouts** | Names a row as one, and puts names that don't fit in a box beside the object |
| **Fit labels to tiles** | Makes a name as large as its tile allows |
| **Photos** | Shows a photo of each object that has one. **Show as photo** does it for one tile |
| **Photo outlines** | Draws a line in the object's color around its photo |

**Display → Plan** has the position, size and color of **Room and area names**, and turns **Zone labels** on and off.

With **Detail** on **Auto**, click a room or a row to zoom to it and press ++0++ to go back.
Zoomed out, a click on a callout selects its object and zooms in on it.

**Cables** on the toolbar, or ++k++, hides the cables for a moment. It changes only your own view.

## Cameras {#camera-views-and-coverage}

A camera is a tile whose type or role has **Camera field of view**, or that has a device with such a
role. It draws the floor it sees. Walls stop the view, and doors count as open.

When the device type has [lenses](../../dcim/device-catalog.md#camera-lenses), the view follows from
the lens, where the camera is [mounted](#mounting) and how it is aimed. 2D and 3D show the same.

| Setting | What it does |
|---|---|
| **Aim** | **Turn**, **Tilt** and **Rotate**, as far as the camera itself can. **Reset** puts it back as it comes |
| **Reach** | How far the view is drawn, 20 m when empty |
| **Set by hand** | Your own direction, angle and reach, or a full circle with **PTZ**, instead of the lens. The camera turns to it. **Use the lens**, or a change to **Turn** or **Tilt**, goes back. **Rotate** works with both |

**Front faces** says how the camera is fixed, and **Turn** turns it from there. With both at the start, a
camera under a ceiling looks to the tile's front, and one on a wall straight out of the wall.

A camera without a lens has a direction, an angle and a reach. A new one looks to the tile's front, 90°
wide and 3 cells far. A view that was set by hand before stays as it is.

To see the room as the camera does, select it in [3D](3d.md#edit) and press **Look through**. ++esc++ or
**Back** ends it.

**Display → Plan → Camera cones** turns the cones on and off. With **Detail** on **Auto** they are left out while the plan only shows its rooms. **Camera coverage** marks the floor that no camera sees and gives the share that is seen.
Racks only block the view with **Racks block view** on, because the plan doesn't know how high a
camera hangs.

## Deleting

Removing a tile leaves the rack or device in Danbyte. Deleting the rack or device removes its tile,
unless the tile has a type of its own. Then the tile stays, without a link.
