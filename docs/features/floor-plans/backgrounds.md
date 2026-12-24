---
icon: lucide/image
---

# Floor plans: backgrounds and CAD drawings

A floor has two layers under its tiles: a **map** at true scale, and a **floor
drawing** over it. The floor drawing is a picture or a CAD file. Every change here
needs *change* on floor plans.

Open **Background** in the plan's toolbar. On a narrow window it is under **More**.

| Layer | What it holds |
|---|---|
| **Map** | A snapshot of the [site map](../site-map.md), street map or satellite |
| **Floor drawing** | One picture (PNG, JPEG or WebP) or one CAD drawing (DXF or DWG) |

The eye hides a layer on this floor and **Opacity** fades it. Both are saved with the
floor and also apply in the 3D room. **Display → Muted background** greys the street
map and the picture, so that racks and cables stand out. It is on by default.

A picture can be 20 MB, 8,192 pixels a side and 40 megapixels.

## Put a map under a plan {#from-site-map}

1. Open **Background → From site map…**. A map opens with a frame the size of the
   floor.
2. Drag the frame to the building. The dashed box in it is what is already drawn on
   the plan.
3. Drag a corner or an edge to make the frame larger or smaller, in whole cells. It
   can't get smaller than the dashed box.
4. Pick **Map** or **Satellite** and press **Capture**.

The grid takes the size of the frame, and everything on the plan moves with the dashed
box. The plan now knows where it is on the earth, its *geo anchor*. That is what
**Update snapshot**, **Edit area…**, **Expand…** and placing by GPS need.

Your browser draws the snapshot from the map's tile server. When it can't read the
tiles, the dialog says so and nothing changes.

On a [building with aligned floors](floors.md#building-levels) all levels of the same
size share the map and move together. Basements hide it until you turn it on.

| Later | What it does |
|---|---|
| **Update snapshot** | Takes the same area again from today's tiles. Nothing on the plan moves |
| **Edit area…** | Grows or trims the edges. Everything keeps its place on the ground |
| **Expand…** (plan name menu) | Adds metres on the sides you choose. Save your edits first |
| **Remove** | Deletes the map and the geo anchor, on every floor that shares it |

After **Refresh map…** or **Expand…** you can add the site's
[building outlines](../site-map.md#building-outlines) that aren't on the plan yet as
areas.

!!! note "Limits"
    A grid has at most 2,048 cells a side. A frame that would cut an object is
    refused, with the name of what it would cut.

A plan with a geo anchor shows its outline on the site map. Devices of the site with a
GPS position on the plan are listed first in the
[place picker](equipment.md#the-place-picker), with **Place at GPS position**.

## Start a plan from the site map

On the site map, choose **New floor plan** in **Layout** mode and frame the area. You
get a plan for the whole site, at true scale, with the map under it and the site's
building outlines as areas. See
[New floor plan from this view](../site-map.md#new-floor-plan-from-this-view).

A larger area gets larger cells. An area more than 10.24 km across is refused.

## CAD drawings {#cad-drawings}

1. Open **Background → Upload drawing…** and choose a `.dxf` or `.dwg` file.
2. Wait until it is processed. A failed file says why, and **Reprocess** tries again.
3. Press **Drawing** in the toolbar to open its panel.
4. Check the size under **Scale**. When it is wrong, pick the right unit in **Drawn
   in**, or press **Calibrate**, click two points and type the distance in mm.
5. Press **Fit grid to drawing** to give the plan the drawing's size.

A CAD drawing replaces the picture, and a picture replaces the drawing. The map under
it stays.

| In the panel | |
|---|---|
| **Layers** | Tick the layers to show. **Architecture only** hides layers that hold only hatches, dimensions or text. **Hide text** hides all text |
| **Placement** | Opacity, turn (0°, 90°, 180°, 270°) and offset in mm |
| **Scale** | The unit in use and where it comes from |

The panel saves as you go. Without *change* on the plan you can still hide layers for
yourself.

### Units and calibration {#units-and-calibration}

The scale comes from the first of these that is set: a calibration, the unit in
**Drawn in**, the unit in the file, millimetres. Picking a unit removes the
calibration.

Files often carry the wrong unit. When the drawing comes out under 2 m or over 5 km,
the panel warns and offers the unit that fits.

### Formats and limits {#formats-and-limits}

| | |
|---|---|
| DXF | Read directly, text or binary |
| DWG | Needs a converter on the server. The release bundle and the Docker image have one, a source checkout builds it with `make cad-tools`. See [DWG converter](../../getting-started/from-source.md#dwg-converter) |
| File size | 50 MB |
| Drawn size | 20 MB and 250,000 shapes. A larger drawing loses hatches first, then dimensions, text and the shortest lines |
| Over 60,000 shapes | Shown as one picture. Hiding a layer then takes a moment |
| Not drawn | Paper space, images, PDF underlays, OLE objects, external references, endless lines |

Without a converter a DWG is refused. Save it as DXF in the CAD program and upload
that.

!!! warning "Drawings come from outside"
    The converter runs in a sandbox without network and without access to Danbyte's
    files. A server that can't run the sandbox refuses DWG, unless
    [`DANBYTE_CAD_SANDBOX`](../../reference/settings.md#converter-sandbox-danbyte_cad_sandbox)
    turns it off.

## Related

- [Floor plans API: backgrounds and drawings](../../reference/api/floor-plans.md#backgrounds)
