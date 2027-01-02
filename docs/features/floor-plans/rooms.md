---
icon: lucide/door-closed
---

# Floor plans: rooms, areas, walls and doors

Draw the rooms on a floor, mark other areas such as parking or a cage, and add walls, doors
and raised floors. Press **Edit** first. Everything here goes with the plan's **Save**.

## Draw a room or an area {#rooms-and-areas}

1. Pick **Room or area** (++r++) and drag a rectangle. For another shape pick **Polygon area**
   (++shift+r++), click the corners and press ++enter++.
2. Under **Stands for**, choose a **Room**, a **Location** or **Just an area**. The **+**
   makes a new room or location.
3. Set the fill, the border and the name if you want something else than the default.

![A room is selected. On the right, what it stands for, its color, fill and border](../../assets/floor-plans/area.png)

A linked area has the name and color of its room. Changing **Room color** changes the
room itself, everywhere, and needs *change* on rooms.

Click an area to select it, then drag it. Drag its handles to resize or turn it. ++shift++ keeps
the proportions or turns in steps of 15°, and ++alt++ turns snapping off. Areas may overlap.
**Bring forward** and **Send back** set which is on top, and **Lock** keeps one from moving.

Drawing a room round a device doesn't change the device's room. See
[Rooms are never set by placing](equipment.md#rooms-are-never-set-by-placing).

## Let Danbyte find the outline {#detect-outline}

1. Pick **Detect outline** (++o++) and click inside a building, a room or a closed shape.
2. Pick how to look: **Color** for a map, **Fill room** for a scan or a line drawing,
   **CAD shape** for a CAD drawing.
3. Move the corners if needed. ++shift++ + click adds more outlines.
4. Press **Accept**, or **Accept + walls** to add walls as well.

| Setting | When to change it |
|---|---|
| **Tolerance** (1–40) | Lower it when the outline runs into what is around it |
| **Threshold** | What counts as a wall in a scan |
| **Door gap** | Raise it when the fill runs out through a doorway |
| **Simplify** | Fewer corners |
| **Square corners** | Makes almost square corners square |

It works best on street maps, drawings and scans. A satellite picture has no clean edges. An
area has at most 200 corners.

## Area types {#area-types}

An area type says what a plain area is, for example *Parking* or *Road*. It gives the area a
color, a pattern (solid, hatched, cross-hatched or dotted) and an icon. Add types under
**Organization → Area types**. Danbyte has none to begin with.

Only areas that stand for neither a room nor a location have a type. Deleting a type leaves
its areas in place.

## Labels {#labels}

Pick **Label** (++t++), click where it goes and type. The size is the height of the text on the
floor, 20 to 5,000 mm. A label can have a plate behind it, so that it reads over lines.

## Open another plan with a click {#opens-links}

An area or a label can open another floor plan, for example a building on a site plan.

1. Select it and press **Opens…**.
2. Pick a floor, a snapshot or another floor plan.
3. Turn on **Back button** to put a label on that plan that leads back.

A reader who may not see the other plan is told that it opens a hidden plan, without its name.

## Walls {#walls-doors-structure-mode}

Pick **Walls and raised floors** (++w++), then **Draw wall**. Click the corners and press ++enter++.

To put walls round a room, select its area and press **Add walls around this**. An edge that two
rooms share gets one wall.

| Setting | Blank means |
|---|---|
| **Height (mm)** | The plan's ceiling height |
| **Material** | The floor plan's **Wall material** |
| **Thickness (mm)** | The material's thickness, else 100 mm |
| **Color** | The material's color |
| **Exterior wall** | Tick it on outer walls. They are copied to new floors and shape the building in 3D |

Drag a wall, one of its points or a segment to change it. Double-click a segment to split the
wall. Join two walls whose ends touch with ++j++.

### Walls linked to a room {#linked-walls}

Walls made from an area stay linked to it: move the room and its walls and doors follow, move a
wall and the room follows. When that isn't possible, a card offers **Update walls** or **Update
area**. **Unlink** ends it. When you delete the area, you are asked whether its walls go too.

## Building materials {#materials}

A building material says what a wall or a ceiling is made of. It gives it a texture, a color and a
usual thickness. Change the list under **Organization → Building materials**. It starts with
*Concrete*, *Brick*, *Drywall*, *Wood*, *Metal*, *Glass*, *Coated glass* and *Ceiling tiles*.

| To set | Where |
|---|---|
| All walls of a plan | In **Edit**, **Plan settings** (the button right of **Export**) → **Wall material** |
| One wall | Select the wall → **Material** |
| The ceiling | In **Edit**, **Plan settings** → **Ceiling material**, **Ceiling color** and **Ceiling thickness (mm)** |

The textures are *Plain*, *Concrete*, *Brick*, *Blocks*, *Drywall*, *Wood*, *Metal*, *Glass* and
*Ceiling tiles*. You see them in 3D, and you can see through glass. The 2D plan shows the color
and the thickness. The ceiling shows in 3D when **Display → Ceiling** is on.

Walls and ceilings without a material look as they always did. When you delete a material, its
walls get the floor plan's.

## Doors {#doors}

Pick **Door** (++d++) and drag along a wall. A click makes a standard door of 900 mm. A door is
2,100 mm high unless you change it, and ++f++ flips the way it opens. Set **Swing** to *Opening*
for a gap without a door.

## Raised floors {#raised-floors-structure-mode}

Pick **Walls and raised floors** (++w++), then **Draw area** or **Polygon**. To use the shape of a
room, right-click its area and choose **Raised floor from this**.

**Plenum depth** is the space under the floor, 300 mm unless you change it. Trays marked
**Underfloor** lie at that depth, and cable lengths count it. Raised floors can touch but not
overlap.

A zone whose tile type has **Perforated floor (3D)** ticked is drawn as tiles with slots in 3D.
