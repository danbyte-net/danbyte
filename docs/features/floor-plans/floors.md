---
icon: lucide/layers
---

# Floor plans: floors and building levels

A floor plan holds one or more floors. Each floor has its own grid, background, tiles,
walls and cables. The **+** beside the floor switcher adds a floor and needs *add* on
floor plans.

## Add a floor

1. Open the plan and press **+** beside the floor's name.
2. Choose **Above** for a floor, or **Below** for a basement.
3. Leave **Same footprint as** ticked when the floors lie on top of each other. The new
   floor becomes a level of the same building, and 3D draws them together.
4. Leave **Copy outer walls** ticked to start with the walls marked **Exterior wall**.
   **Copy background** also copies the picture or CAD drawing.

Without **Same footprint as**, the new floor stands on its own. **Same grid and scale
as** can still copy the grid.

## Change the floors

The name of the floor plan opens a menu. It needs *change* on floor plans.

| Choice | What it does |
|---|---|
| **Manage floors…** | Put floors in order, rename, move to another floor plan, make a plan of its own, delete |
| **Merge floor plans…** | Brings the floors of other plans at the same site into this one. Two floors can't have the same name |
| **Align floors…** | Moves and turns one level over another |
| **Edit…** | Name, location and description |
| **Clone this floor** | See [Copy a plan](export.md#cloning-a-plan) |

!!! warning "Deleting"
    Deleting a floor deletes everything drawn on it. Deleting the last floor deletes
    the floor plan. The linked racks and devices stay.

A floor's location is the plan's location, or one inside it. The site of a plan can't
be changed later.

## Building levels {#building-levels}

Aligned floors share one footprint and have heights. The level picker at the left
replaces the tabs, with the roof at the top.

### Heights

Leave **Elevation** empty to have it worked out: the ground floor is 0 m,
and each floor above adds the ceiling of the floor below and its own slab (300 mm unless
you change it). Fill in **Elevation** to set it yourself.

### Draw over the floor below

**Onion skin** shows the walls and objects of the
level below, or above, faintly under this one.

### Line up floors you already have

In **Align floors…** pick the **Level** to move and the level
it lies **Over**. Move it with the arrow keys and turn it with ++bracket-left++ and
++bracket-right++. The grids can have different sizes.

### In 3D

The level picker chooses what is drawn:

| | |
|---|---|
| **All** | Every level. Those below are simple, those above are outlines |
| **Up to** | This level and those below |
| **Only** | This level. The start, until you choose another. Your browser keeps the choice |

![A building with five levels in 3D. The ground floor is complete, those above are outlines](../../assets/floor-plans/levels-3d.png)

**Explode** pulls the levels apart, to see the cables between them.

Click an object on another level to go to it. Click the level picker to change level: empty
floor and walls never do. What you isolated or focused ends when the level changes.

### The view

2D and 3D open on the building, also when the plan covers the whole site. Press **Fit all** or
++0++ to get back to it, and once more to see the whole plan.

In 2D the place and the zoom stay when you change level, so you can compare the same corner on
two floors. In 3D you can go down to the lowest level drawn.

## Cables between floors {#risers}

A **riser** is where cables leave a floor: a shaft, or a sleeve through the slab.

1. Place a tile where the shaft is, and tick **Riser** in its inspector.
2. On aligned floors, save, then tick the other levels under **Through to**. Danbyte places
   the same riser there.
3. On other floors, choose the riser it **Pairs with**. It can be on any floor at the same
   site, and a riser pairs with one other.
4. Leave **Height (mm)** empty to use the height between the two floors.

A cable with one end on each floor then goes through the riser, and its length includes the
climb. With several pairs the shortest way wins. Moving a riser makes the routes through it
[out of date](cables.md#out-of-date-routes). To route such a cable you need *change* on both
floors.

## Try it

`make seed-building-demo TENANT=<slug>` makes a demo building with five levels in that
tenant. Running it again only adds what is missing.
