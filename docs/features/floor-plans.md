---
icon: lucide/layout-grid
---

# Floor plans

A floor plan shows where racks, cabinets and devices stand in a room, a hall or on a whole site, with
the walls, trays and cables around them. It uses the objects you already have in Danbyte, so their
status and capacity show on the plan. Find it under **Maps → Floor plans**.

![The editor with a floor of a building: rooms, doors, two trays and the cables in them](../assets/screens/floor-plan-light.webp#only-light)
![The editor with a floor of a building: rooms, doors, two trays and the cables in them](../assets/screens/floor-plan-dark.webp#only-dark)

| To | See |
|---|---|
| Put a map, picture or CAD drawing under the plan | [Backgrounds and CAD drawings](floor-plans/backgrounds.md) |
| Place racks, devices, cameras and other tiles | [Placing equipment](floor-plans/equipment.md) |
| Draw rooms, walls, doors and raised floors | [Rooms, areas, walls and doors](floor-plans/rooms.md) |
| Draw trays, route cables and plan new ones | [Cables and trays](floor-plans/cables.md) |
| Add floors and build a building of levels | [Floors and building levels](floor-plans/floors.md) |
| Walk through the room | [The 3D room](floor-plans/3d.md) |
| Copy, print or export | [Snapshots, copies and export](floor-plans/export.md) |
| Use the API | [Floor plans API](../reference/api/floor-plans.md) |

## Create a floor plan

1. Open **Maps → Floor plans** and press **Add**.
2. Pick the **Site**, and a **Location** in it. Leave it at **Whole site** for a plan of a campus or a
   yard.
3. Save. The plan opens with one empty floor.
4. Press **Edit** (++e++), then **Draw a room** or **Place devices**.
5. Press **Save** (++ctrl+s++).

The grid starts at 24 × 16 cells of 600 mm, one raised-floor tile, with a ceiling of 3,000 mm. Change
them under **Plan settings**. A cell can be 50 to 5,000 mm, and a grid can have 2,048 cells a side.

A plan's site can't be changed later. Deleting a location or a site deletes its floor plans.

### Site-wide plans {#site-wide-floor-plans}

A plan without a location covers the whole site. Its areas can stand for any room or location there.
To start one from a map, see [Start a plan from the site map](floor-plans/backgrounds.md#start-a-plan-from-the-site-map).
{ #plans-made-from-the-site-map }

## The editor {#the-editor}

A plan opens in **View**. With *change* on floor plans you also have **Edit**.

| Tool | Key |
|---|---|
| Place… | ++p++ |
| Select | ++v++ |
| Room or area | ++r++ |
| Polygon area | ++shift+r++ |
| Detect outline | ++o++ |
| Label | ++t++ |
| Tiles | ++g++ |
| Walls and raised floors | ++w++ |
| Door | ++d++ |
| Cable trays | ++c++ |
| Snapshot | ++s++ |

| Other keys | |
|---|---|
| ++e++ | Switches between View and Edit |
| ++h++, ++shift+h++ | Hides what is selected, shows everything |
| ++ctrl+z++, ++ctrl+shift+z++ | Undo, redo |
| ++delete++ | Deletes what is selected |
| ++esc++ | Stops drawing, then clears the selection, then leaves Edit |

Nothing is written until you press **Save**. The cables in a tray and the settings of a CAD drawing are
the exceptions: they are saved as you change them. Leaving with changes asks you first.

When somebody else changed the same thing meanwhile, **Changed elsewhere** lists it. Choose **Keep mine**
or **Take theirs** for each.

## Find and filter {#finding-things}

- **Find on plan…** finds tiles, cables, trays and areas by name, and cables by a device and port at
  either end.
- **Objects** lists everything on the plan with its status. The eye hides one object, a type or a role.
  What is hidden is saved with the plan and left out of exports.
- **Filter** shows only some kinds, roles, statuses or tags. **Views** saves a filter by name, for you or
  for the tenant.
  { #filters-and-saved-views }
- A rack, cabinet, device or room has a button on its own page that opens the plan at that place.

## Read the plan

The status is read every 30 seconds. A rack has a red border when a device in it is down, and a bar for
how full it is.

### Color racks by capacity {#color-by}

**Display → Color by** colours the racks by **Space**, **Power**, **Cooling**, **Ports**, **Panel ports**,
**Rack role** or **Status**. The colours are green, amber from 80 % and red from 95 %, unless the tenant
has other levels. Grey means that there is nothing to measure, such as a rack without a power feed. A
table of the racks opens under the plan.

### Panels and pop-ups {#detail-panels}

Point at a tile for its pop-up. Click a rack, cabinet, device or cable for its panel, with its ports,
addresses, monitoring and cables. **Contents & trace** shows the rack's elevation and follows a cable to
its far end.

A tenant administrator chooses what they show under **Settings → Devices & maps → Floor plans**:

| Card | What you choose |
|---|---|
| **Tile pop-up** | The rows of the pop-up, for all tiles or for one type or role |
| **Detail panels** | The fields of the panel, for all or for one type, role or profile, and up to 3 fields for callouts |

## Permissions {#tenancy-permissions-audit}

| To | You need |
|---|---|
| See a plan | *view* on floor plans |
| Add, change or delete plans, floors and tiles | *add*, *change* or *delete* on floor plans |
| See rooms, areas and labels | *view* on floor-plan areas and floor-plan labels |
| Draw walls, raised floors and trays | also *add*, *change* or *delete* on these |
| Store a cable's route | also *change* on the cable |
| Set a device's room from the plan | also *change* on the device |
| Change tile types or area types | *change* on floor tile types or area types |

A person limited to some sites sees the plans of those sites. A tile whose rack or device you may not see
is shown as **Hidden**, without its name. A cable you may not see isn't drawn.

All changes to a plan are in the [change log](change-log.md).

## Try it with a demo plan {#try-it-the-demo-floor-plan}

`make seed-floorplan-demo TENANT=<slug>` adds a site *Demo campus* with a plan of two floors, racks, trays
and routed cables to that tenant. Running it again only adds what is missing.

How it works inside: [Floor plans: how it works](../architecture/floor-plans.md).
