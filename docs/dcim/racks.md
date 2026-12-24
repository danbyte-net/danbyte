---
icon: lucide/columns-3
---

# Racks

A **rack** gives your devices a physical home and draws an **elevation** - the
familiar front/rear diagram showing what's mounted in each rack unit.

## Add a rack

1. Open **DCIM → Racks & cabinets → Racks** and click **Add rack**.
2. Name it and set its **height** in rack units (e.g. 42U) and **starting unit**
   (usually 1).
3. Optionally assign a **site**, a **rack role**, and tags.
4. Optionally record the cabinet's **outer width / depth (mm)** - the physical
   footprint including the frame. These drive the 3D room view and scaled
   drawings; left blank, the 3D view takes the rack type's, else plausible
   defaults (depth 1000 mm, width derived from the rail width plus a 150 mm
   frame).

Picking a [**rack type**](#rack-types) fills the height, width, outer
dimensions, weight budget, power budget and cooling from the cabinet model in
one go.

A rack's units can't shrink or shift out from under its devices: lowering
the **height** or raising the **starting unit** below a mounted device is
refused, naming the devices in the way (`Devices are installed outside
U1–U10 (hi at U40). Move or remove them first.`). Side-mounted strips have no
U position and never block. A rack with devices in it can't change site on
an ordinary edit; [move it to the other site](#move-a-rack-to-another-site)
together with its devices instead.

### Rack roles

A **rack role** classifies a rack's purpose (e.g. *network*, *compute*,
*storage*) with a color, so racks group visually. Define them on the **Rack
roles** page - like everything else, none ship by default.

### Rack types

A **rack type** is a cabinet *model* - "APC NetShelter SX 42U 600mm" - with
the dimensions a cabinet of that model always has: rail width, height in U,
starting unit and numbering direction, outer width/depth (mm), the load
rating, the **power budget (W)** a rack of the model may draw, and its
**cooling** - what the cooling takes (air, hybrid, liquid or immersion) and
how much heat it removes (see [Cooling](../features/cooling.md)). Define them
on **DCIM → Racks & cabinets → Rack types**; picking one on the rack form
**pre-fills all of those fields** (each stays editable - the rack remains the source of truth,
so a one-off odd cabinet just overrides a value). The API carries them as
`max_power_w`, `cooling_capability` and `cooling_capacity_w` (watts) on the
rack type and on the `rack_type` a rack embeds.

**Import from library** on the Rack types page reads the NetBox
devicetype-library's `rack-types/` folder - single files, pasted YAML, uploads,
or a `/tree/` link to a manufacturer - through the same import the device types
use. The model, width, height, starting unit, top-down numbering, outer width
and depth (converted from inches when the file uses them) and load budget come
across, and the form factor and mounting depth become the
[Look](#look)'s frame and rail depth. The outer height and the rack's own
weight aren't held on a rack type, and the import report lists them as
skipped. A file may also carry a `look:` block with the Look's fields. The
library has no power or cooling figures, but a file of your own may add
Danbyte's keys: `max_power_w` and `cooling_capacity_w` (whole watts) and
`cooling_capability` (`air`, `hybrid`, `liquid` or `immersion`). A value that
is not a positive whole number, or a capability Danbyte doesn't know, is
dropped and reported. A model that already exists is left alone.

A rack type can also carry **accessories**: the factory-fitted 0U gear the
model ships with - typically a pair of vertical PDU strips. Each accessory
names a **0U device type**, a **label** (`PDU-A`), a **rail** (left/right),
a **channel** (front/rear), and the optional offset/span of a
[side mount](#zero-u-side-mounting-vertical-pdus).
When you create a rack with a type picked, tick **Create accessories** and
Danbyte stamps one side-mounted device per accessory, named
`{rack}-{label}` (deduped `-2`, `-3`… if taken), with the device type's
component templates materialised - so a stamped PDU arrives with its real
outlets, ready for power cabling.

Stamping writes devices, so the checkbox requires permission to **add
devices at the rack's site** - without it the rack is refused wholly (no
half-created rack). The stamp is create-only: re-saving a rack never
duplicates its strips. Deleting a rack type never touches racks or devices
(and is refused with a conflict while racks still use it).

### Look

The **Look** card on the rack type and rack forms says what the
[3D view](#the-rack-in-3d) builds the rack as:

| Field | Values | Default |
|---|---|---|
| Frame | Cabinet, 4-post, 2-post, Wall cabinet | Cabinet |
| Rail depth | front to rear rail, mm | derived from the outer depth |
| Front door, Rear door | None, Perforated, Glass, Solid, Split perforated, Split solid | Perforated / Split perforated |
| Hinge | Left, Right (as you face the door) | Left |
| Side panels | yes / no | yes |
| Top | Vented, Solid, Fans, Brush, None | Vented |
| Base | Plinth, Casters, Feet, Base plate, None | Plinth |
| Colour | Black, Grey, White or a custom hex colour | Black |
| Kit | a [rack kit](model-packs.md#rack-kits) from a model pack | none: Danbyte's own drawing |
| Blanking fill | yes / no | no |

Doors, hinge, side panels and top apply to cabinets and wall cabinets; an
open 4-post or 2-post frame has none.

A rack type holds a value for each. A **rack** holds the same fields as
overrides: left blank (the form's *Type's* option) a field takes its rack
type's value, so changing the type changes every rack that didn't set it;
a rack without a type takes the defaults. The rack page's Look card shows
the values the rack is drawn with, the inherited ones muted. A rack can set
a kit of its own but can't take away its type's; pick a kit-less rack type
for that.

**Blanking fill** draws blanking panels in the rack's empty front units in
3D, so a cabinet looks finished. They are drawing only: never devices,
never counted in space or utilisation. A pack's `BLANK-1U` / `BLANK-2U`
[accessory types](model-packs.md#rack-accessories) give them their look,
for a reader who may view pluggables; otherwise they are plain panels.
Two empty units next to each other take one 2U panel when there is a 2U
model. Each panel goes in from the front like an eared device: its ears'
back on the front rail's face. A blanking panel you record as a device
stays a real device.

The **Blanks** toggle on the 3D toolbars (the rack's 3D view, and the
floor plan's **Display** menu in 3D) hides the fill everywhere for you; on,
each rack shows the fill its Look asks for. It is kept in this browser.

The API carries the fields under their names (`frame`, `rail_depth_mm`,
`front_door`, `rear_door`, `hinge`, `side_panels`, `top`, `base`, `colour`,
`kit` / `kit_id`, `blanking_fill`) on the rack type, the rack (null =
the type's) and the `rack_type` a rack embeds. A rack's `look` is the
resolved set, with `inherited` naming the fields that came from its type
or the defaults. Rack types and racks are audited, Look changes included.

!!! note "New in 0.21"
    Racks used to be one drawn cabinet with smoked-glass doors. A rack with
    no Look of its own now draws its type's, else the defaults above:
    perforated doors, split at the rear.

#### Syncing a rack with its type

A model changes after its racks are built - the cabinet gains a second PDU,
or its recorded depth was wrong. **More ▸ Sync type** on a rack's page (the rack
twin of a device's *Sync from type*) compares the two and shows a preview
before touching anything:

- **Dimensions to copy** - every dimension, budget (weight, power) and
  cooling figure (capability, capacity) that drifted from the model, old
  value and new. Drift is legitimate (you can edit a rack's dims after
  picking a type), so this reports rather than nags.
- **Accessories to add** - strips the type defines that this rack hasn't
  got, stamped exactly as they would be at creation.
- **Strips to bring in line** - a strip that *exists* but no longer agrees
  with its accessory: the model's device type was swapped, the rail moved,
  a channel was set. Applying re-points the existing device rather than
  creating a second one. A changed **device type** adds the new type's
  components and leaves the ones already there - pruning those is the
  *device's* own Sync from type, which is the only place that knows what
  the cabling depends on.
- **Not on the type** - stamped-looking strips the type no longer defines.
  These are listed and **left alone**: a strip in a live rack is real,
  probably cabled hardware, so syncing never deletes one.

Apply needs **change** on the rack, and the accessory half additionally
needs device-add at its site. A height or starting unit that would leave a
mounted device outside the rack is refused, as on the rack form, and nothing
is applied. Syncing twice does nothing the second time.
`POST /api/racks/{id}/sync-from-type/` is the same operation
(`apply`, plus `dims` / `accessories` to narrow it); without `apply` it is
a dry run that returns the diff.

## Work on several racks at once

Tick racks in the **Racks** list to bring up the selection bar:

- **Print labels**: one label per rack, from a rack
  [label template](../features/label-templates.md). Shown when a rack template exists.
- **Export**: the selected racks as CSV, JSON or YAML.
- **Delete**: Danbyte first shows what would go. A rack that still holds
  devices is skipped with the reason, as when you delete one rack; remove
  or move its devices first.

## Move a rack to another site

**More ▸ Move to site…** on the rack page moves the rack and every device in it to
another site in one step - a re-homed cabinet, a site split or merge. Pick the
site and, optionally, a location in it. The dialog first shows what the move
takes:

- **Devices going along**: everything racked in it - positioned, half-width
  and side-mounted alike - plus the devices installed in their device bays.
  Each keeps its U position, face and rail; its site and location become the
  rack's. Without a location, the old one is cleared. The [room](rooms.md) of
  the rack and of each device is cleared: a room is at the old site.
- **Cleared**: a floor-plan tile at the old site that places the rack or one
  of its devices loses its link. The tile itself stays on the plan.
- **Blocking the move**: anything still tied to the old site. The move is
  refused until each is resolved, and every reason is listed:
    - a cable from one of its devices to anything outside the rack - another
      device, a power feed, a circuit. Cables between its own devices go along.
    - a VLAN of another site on one of its interfaces, untagged or tagged.
      Shared VLANs with no site are fine.
    - an IP address of another site, or in a prefix of another site, on one
      of its devices.
    - a power feed delivered to the rack from another site's panel.
    - a device whose cluster is at another site.
    - a device in a bay of a device outside the rack, or a bay child racked
      in another rack or mounted in a DIN cabinet.
    - a device in a virtual chassis with members outside the rack.
    - a rack of the same name at the new site.
    - with [enhanced site separation](../access/site-separation.md)
      on: a catalog entry local to another site - a device type, status,
      tag, VRF, IP role, manufacturer or custom field - on the rack, its
      devices, their ports and other components such as inventory items,
      their IP and MAC addresses, their services, NAT rules, installed software and port rules,
      or their static routes, BGP sessions and other routing processes.

Port reservations on the moving ports follow them to the new site. Each moved
rack, device and tile is written to its change log.

The move needs **change** on the rack and on every device it takes along, at
both the old and the new site, and **change** on any floor-plan tile it
clears. Without them the move, and its preview, is refused.

`POST /api/racks/{id}/move/` with `site_id` and an optional `location_id` is
the same operation; `?dry_run=1` reports and writes nothing. The response
holds `rack`, `from_site`, `to_site`, `to_location`, the `devices` that go
along (`id`, `name`, `position`, `face`, `mount`, and `racked`: false for a
bay child), `cleared.floor_plan_tiles`, the `blockers` (`code`, `message`),
`can_move` and `moved`. A move with blockers answers 409 with the same body
and a `detail`. Blocker codes: `cable`, `vlan`, `ip`, `power_feed`,
`cluster`, `bay`, `virtual_chassis`, `name` and `catalog`. A reason names
an object only when you may view it, and otherwise says "a device", "another
site" and so on; a far cable end is never named.

## Mount a device in a rack

On a device (or in the rack), set:

- **Rack** - which rack it's in.
- **Position** - the lowest rack unit it occupies. The dropdown lists the
  rack's real units (top-down, matching the elevation); units that are already
  taken are greyed out and show the blocking device, so you can only pick a
  spot where the device actually fits.
- **Face** - front or rear. Leave it blank and the device takes both faces.
- **Side** - only for half-width device types: which half of the U (left/right).

The form draws the rack's front and rear beside these fields: click a free unit
to put the device there - that unit becomes its lowest - and its outline turns
red where it would collide. Typing a position or choosing a face moves the
outline.

The device's **height** comes from its [device type](device-catalog.md), so the
elevation knows how many units to fill. Danbyte checks the device actually fits -
it won't let you mount a 2U device where only 1U is free, or overlap two devices
on the same face.

**Full depth takes both faces.** A device whose type is *full depth* (the
default) fills its units front to back, so nothing mounts on the other face of
those units, and a full-depth device can't go behind anything either. Two
shallow devices - patch panels, half-depth switches - share a U front and rear.
A device with no type counts as full depth, as the elevation draws it.

**A racked device is at its rack's site.** A rack from another site is refused
(`Pick a rack in the device's site.`), and so is moving a racked device to
another site without taking it out of the rack. A device with no site takes
its rack's. Its **location**, when set, is in its site too.

**A rack takes the hardware its cooling serves.** Air-cooled gear goes in
any rack. Where the rack records a cooling capability, a liquid, hybrid or
immersion device it does not take - liquid gear in an air-cooled rack, say -
is refused (`Rack R12 is air-cooled; this device type is liquid-cooled.`).
See [Cooling](../features/cooling.md#which-hardware-a-rack-takes).

**A device type's change keeps its racked devices in place.** A new height,
full depth or width that would put one of its devices over another device or
past the top of its rack is refused, naming the devices (`Racked devices of
this type would no longer fit: top at U10 in R1 would run past U10. Move them
first.`). So is giving a type with side-mounted strips a U height. This holds
on the type form, the API and a [bundle import](device-catalog.md) that
replaces the type.

These rules hold on every write: the form, the API, the elevation's drag, and
the [spreadsheet import](../features/import-export.md). A placement, a change
to the rack's units or site, and a change to a device type's size queue on the
rack, so two at once can't both pass. Rows stored before a rule existed keep
reading and editing, from their forms too; the rule applies when the
placement, site or location itself changes, and a type change is refused only
for the conflicts it makes.
`manage.py check_dcim_integrity` lists them - devices over each other,
outside their rack's units, or at a different site than their rack - and
changes nothing.

### Half-width devices

Some gear is half a 19″ rack wide - e.g. a Mellanox SN2010 ToR switch - so two
mount side-by-side in a single U. Mark the **device type** as *Half width*
(next to its U height), and each device of that type then picks a **Side**
(left or right) when racked. Two half-width devices may share a U as long as
they're on opposite sides; a full-width device still claims the whole U. The
elevation draws the halves side by side, and a shared U counts once in the
rack's used-units figure.

### Zero-U space (room for PDUs and cabling)

The mounting rails are a fixed width (450 mm at 19″); anything you add to a
cabinet's **outer width** beyond that becomes the **zero-U space** - the
channel down each side of the rails where vertical PDUs and cable management
live. Widen a rack's **Outer width (mm)** past the rails and the form tells
you how much zero-U space that opens per side; the 3D room seats the vertical
strips in it. A cabinet with no extra width has no zero-U space, so a strip
sits hard against the rail.

### Zero-U side mounting (vertical PDUs)

A vertical PDU strip bolts to a rack **rail** instead of occupying units.
Give it a **0U device type**, then on the device pick **Side mount** - left
or right rail - plus an optional **offset from the base** (mm) and a
**span** in U (blank draws about three quarters of the rack). Side mounting
replaces U placement: no position and no half-width side.

A side-mounted strip also picks a **channel** - front or rear - which is
the face it's reachable from. The elevation then draws it on **that
elevation only**, and the 3D room seats it at that depth in the cabinet.
Leave the channel blank and the strip shows on **both** elevations, which
is what strips mounted before this field existed do: we genuinely don't
know which channel they're in, so neither view claims otherwise.

The elevation grows a slim **rail lane on each side** of the U grid listing
that rail's strips (click one to open it; **+** hangs a new one with the
rack and rail pre-picked), and the 3D room draws the strip on the cabinet's
flank. In a rack built from a [kit](model-packs.md#rack-kits) with 0U
channels, the strip is seated on the kit's channel on its side (the left
rail is the one the rack draws on the left without a kit) at its channel's
end, rear by default, with the kit's PDU bracket behind it; up close it
draws its device type's 3D model there when it has one. Without a kit, or
without a channel there, it stands where it always did. A 0U device in a rack with neither a unit nor a side mount takes the
rails in turn in 3D, by name - the first on the left, the next on the
right - so it stands in its rack instead of not at all. **0U gear never counts against used units** - including 0U types
parked at a U position, which previously (and wrongly) charged a full unit.

A side-mounted device can also name the **0U channel** it sits in, one of
the rack's [pathways](#pathways): the device form's **0U channel** lists
the rack's shown channels on the strip's rail and, with a face, at that
face (`mount_pathway_id` on the device, a row of `/api/rack-pathways/`;
or `mount_pathway_key`, the channel's key, which pins the row for an
inherited channel itself; blank clears it). A power cord to a strip in a
channel is [proposed](#cable-ways) along that channel.
The channel must be on the device's rail side and, when the device has a
face, at that face. Moving the device to another rack or taking away its
side mount clears it. Without one the device is placed exactly as above.

## Pathways {#pathways}

The rack page's **Pathways** tab lists where cables run in the rack: its
vertical cable managers and corner channels, horizontal managers, cable
**entries** (roof cut-outs, brush grommets, floor and side-panel openings)
and **0U channels** (where vertical PDUs mount), with the **Cables** whose
recorded [route](#cable-ways) runs through each (a link to them). The 3D
views draw them, and the cables along them ([In 3D](#cable-ways-3d)).

| Kind | Where | Size |
|---|---|---|
| Vertical | side (left, right), face (front, rear, full depth), units | inner width × depth, mm |
| Horizontal | face, units (or its device in the units) | inner width × depth, mm |
| Entry | roof, floor or side panel; across from the centre and back from the front, mm | opening width × height, mm |
| 0U channel | side, face (front, rear), units, offset above the first unit and depth behind the front rail, mm | |

Each has a type (finger, D-ring, channel, lacing bar for managers; open,
brush, gland, sealed for entries), a fill limit (the usable share of its
cross-section, 40 % unless set) and optionally a name, a description and
the cable manager model it is.

**Where they come from.** Each row's **Source**:

- **Kit**: the rack's [kit](model-packs.md#rack-kits) names them, fitted to
  the rack: vertical ones run its full height, a full-depth manager grows
  with its depth, a 0U channel keeps the units it leaves free at the top,
  and an entry keeps its place as a share of the roof or base. Entries come
  with the roof and base the [Look](#look) uses (none for Top *None*). The
  vertical managers a kit's racks have from the start are the ones its
  `kit.yaml` lists under `pathways: installed:`; a kit that lists none
  installs a cabinet's front managers and rear corner channels, and on
  other frames one per side - rear first, then full depth, then front. The
  others are **add-ons**, hidden until shown.
- **Default**: a rack without a kit, or with a kit imported before 0.21,
  gets its frame's: a cabinet a front vertical manager each side, two rear
  corner channels, a roof and a floor entry and two rear 0U channels; a
  wall cabinet a roof and a floor entry; a 2-post a vertical finger manager
  each side; an open 4-post none.
- **Type**: added on the rack type's **Pathways** tab, for every rack of
  the type.
- **Manual**: added on this rack.

**Inheritance.** The rack type's tab changes its kit's or frame's pathways
for all its racks, and the rack's tab changes them, or the type's, for this
rack, like the Look: **Edit** an inherited pathway and only what you change
is kept on the rack (*Changed*), the rest keeps following the kit, so a
pack re-import that resizes a kit's channel resizes it on every rack that
didn't. **Hide** takes one away (and **Show** brings back an add-on),
**Reset** undoes the changes. A pathway the kit no longer has stays listed
as *Not in kit* while the rack still has changes on it; delete them there.
Kit, default and type pathways are only stored for a rack once changed or
pointed at; the list is worked out each time.

**Where they are.** Each pathway also has its place in the rack (`geo`, in
mm: across from the centre seen from the front, back from the front, up
from the floor), where the 3D views draw it and the [routes](#cable-ways) run.
A kit's manager stands where its part is in the kit's reference rack: as far
in from the nearer side panel (an open frame: beside its posts), a front one
as far behind the front, a rear one as far from the rear, a full-depth one
both, and up the pathway's units; its inside is its `path` empty's. A kit
imported before Danbyte stored the places is read from its model once (and
cached); a re-import stores them. A pathway without a kit part, a default
or one of a type or rack stands where its frame has room: a cabinet's
between the rail opening and the side panel, a 2-post's outside its posts,
an entry where its across and back say, a 0U channel at its depth.

**Checks.** A vertical or 0U channel needs its side and face, an entry its
surface; a 0U channel is at the front or the rear; a 2-post frame's
managers are full depth; an open frame has no entries; a side-panel entry
needs side panels. Units stay inside the rack's, and a shown pathway may not
overlap another of its kind on the same side and face (full depth meets both
faces; 0U channels at different depths may share units). A vertical
manager's model is a 0U [cable manager](model-packs.md#rack-accessories);
its type and size come from the model unless set.

**Permissions.** Pathways are the *Rack pathways* object type, scoped by the
rack's site. A rack type's rows have no site: readable to all who may view
them, written only by users not bound to sites, and they need change on rack
types too. Every row is audited.

**API.** `GET /api/rack-pathways/resolved/?rack=<id>` (or
`?rack_type=<id>`) is the merged list: `frame`, `kit`, `units`,
`fill_limit_pct` (the default) and `items`, each with its `key`, `source`
(`kit`, `default`, `type`, `manual`), `id` (this level's row, or null),
`kind`, `subkind`, `side`, `face`, `surface`, `u_from`, `u_to`,
`offset_mm`, `depth_mm`, `x_mm`, `y_mm`, `inner_w_mm`, `inner_d_mm`,
`fill_limit_pct`, `label`, `hidden`, `addon`, `orphan`, `overridden` (the
fields changed), `accessory_type`, `device` and, for a 0U channel,
`devices`. `/api/rack-pathways/` holds the rows (`?rack=`, `?rack_type=`):
`rack_id` or `rack_type_id`, and `key` for one that changes an inherited
pathway (`path:vertical:left:rear`, `entry:top:roof`,
`channel:0u:right:rear`, `type:<id>`), else `kind` for one of its own. On
a row with a `key` a blank or null field inherits and `hidden` is true,
false or null (inherit). The owner and key never change.
`POST /api/rack-pathways/pin/` with `{rack_id, key}` returns the rack's row
for that pathway, making it (201) when there is none. On a rack, each
resolved item also has `cables`: the recorded cable routes through it, of the
cables the reader may view (absent without a grant on cable routes in racks).

### On the elevation {#pathways-elevation}

Tick **Pathways** in the [elevation](#rack-elevations)'s **Display ▾** to draw
the rack's shown pathways on its 2D faces (off by default; your browser
keeps the choice):

- **Vertical managers and 0U channels** are bars in a strip beside each
  rail, over their units: a face's own and the full-depth ones, managers
  nearest the rails, channels (dashed) outside them. Each says its type
  (*Finger*, *Channel*, *0U*), its source (*Kit*, *Default*, *Type*,
  *Manual*) and a pin when the rack has its row.
- **Horizontal managers** sit dashed in their units over the gear, marked
  with a cable icon.
- **Roof and floor entries** are marks above and below the units, at their
  place across the rack.

With **Fill** (next to Pathways, the 3D views' choice) the managers and
entries take the fill overlay's colour from the cables recorded through
them ([In 3D](#cable-ways-3d)); otherwise they stay grey. Hidden pathways
and rows left from a kit are only on the Pathways tab.

Press a pathway to open it in the panel beside the faces: the Pathways
tab's form (an inherited one keeps only what you change), with **Reset**,
**Hide** and **Delete** where the tab offers them. Who may not change
pathways sees what it is, and no drag handles or add spots.

- **Add**: press an empty unit in a strip - the dashed lane at its outer
  edge is always free - for a vertical manager over the free units there
  (a 0U channel where a manager already runs), an empty unit of the rack
  for a horizontal manager, or the roof or floor for an entry. The form
  opens with that side, face, units or place filled in.
- **Drag** a bar's top or bottom end to other units, or a horizontal
  manager (one not tied to a device) to free units: it saves at once, as a
  device dragged on the elevation does. The From and To fields do the same
  from the keyboard.

The SVG and PDF [exports](#export) draw the devices only; Render's PNG is
a picture of the screen, so it has the pathways when they are on.

## Cable routes {#cable-ways}

A cable's **route** is the pathways it runs along inside a rack: from its
port, maybe through the horizontal manager next to it, along a vertical
manager to the far port's unit or to the rack's top or bottom, and out of a
roof or floor entry. The cable page's **Route in racks** card shows it per rack the
cable is in, as one chain:

```
Gi1/0/12 → Right rear → Roof rear-right → tray OH-A
```

with its length, the end it is (A, B, or A + B for both ends in this rack)
and its state: **Proposed**, **Recorded** (*Automatic* when Danbyte
recorded it), **Dismissed**, or **Out of date** (a pathway it names is gone
or hidden, the cable's ends in the rack changed, or the port's device moved
to another unit, face or side since it was recorded). **Show in rack** opens
the rack's 3D view with the cable's route lit.

- **Accept** records the proposal; **Change** opens the hops: one of the
  rack's shown pathways each, in order, and for a vertical manager or a 0U
  channel the units it enters and leaves at; **Dismiss** records that this
  rack has no route to propose; **Reset** removes a recorded or dismissed
  route, so the proposal shows again.
- A route someone sets is *manual*: it is never replaced. An automatic one
  follows the cable's ends.

**Suggest or save.** [**Settings → Devices & maps → Floor plans → Cable routes**](../reference/app-settings.md#devices-cable-routes), per
tenant: *Suggest* (the default) shows the worked-out route on the cable until
someone accepts it, and it counts (Pathways tab, lengths) only then.
*Save* records it when the cable is made or its ends
change; when the ends change again, an automatic route is worked out again.
With *Suggest* an accepted automatic route whose proposal changes goes back
to Proposed.

Every writer of cable ends counts, not only the cable form and the API: a
switch stack's [auto-connected](virtual-chassis.md) cables, imports and
integrations too. **A device that moves** - another unit, face, rack, half
or 0U channel - refreshes its cables' routes the same way: an automatic route
is worked out again (recorded again in Record mode; back to Proposed in
Propose mode when it changed), and a manual one is kept but shows **Out of
date**.

### How a route is proposed

Only shown pathways take part, and a rack with none (an open 4-post
without pathways) gets no proposal. For each end the engine reads:

- **the port's unit**: its device's middle unit (a 0U device's channel's
  middle);
- **its face and side**: from the port's photo marker, the face it is on
  (a rear-facing device's front ports are at the rack's rear) and the half
  of the faceplate it is in, seen from the front; without a marker, the
  face is a guess from its kind (interfaces, front and console ports at the
  device's front; rear ports and power at its rear) and the side unknown.

Then, of every route that serves the port, the one with the fewest
compromises, then the shortest, then by pathway key - so the same cable
always gets the same proposal:

- a vertical manager on the port's side at the port's face (or full
  depth), reaching the port's unit; one on the other side counts as a
  compromise, a full-depth one as a small one;
- the horizontal manager at or next to the port's units on its face, when
  there is one, first;
- **both ends in one rack**: the manager reaching both units; front to rear
  prefers a full-depth manager, else crosses the depth; two ports next to
  one horizontal manager go through it alone;
- **a power cord to a 0U PDU**: across to the PDU's channel (its
  `mount_pathway`, else the rack's channel on its rail and face); a PDU's
  own cord runs along its channel and out;
- **out of the rack**: to the top of the manager and the roof entry, or
  the bottom and the floor entry, by where the room route meets the rack
  (below); with no route, the first entry there is; without entries (an
  open frame), out of the top of the manager;
- no manager reaches the port: straight to the entry.

The next distinct routes are offered as **alternatives**
(`accept/` with `alternative`). Each route carries short **reasons**:

| Reason | |
|---|---|
| `side-left`, `side-right` | The port's half of its face. |
| `side-guessed`, `face-guessed` | Not known from a photo marker. |
| `other-side` | No manager on the port's side. |
| `full-depth`, `crosses-depth` | Front to rear. |
| `horizontal-manager` | Through the horizontal manager next to the port. |
| `pdu-channel` | Along or to a PDU's 0U channel. |
| `exit-overhead`, `exit-underfloor`, `exit-default`, `exit-against-route` | The way out. |
| `no-vertical`, `no-entry`, `same-rack` | |

### Lengths and the room route {#cable-way-lengths}

A route's length is its run in the rack, square (across, front to back and up
and down), through the pathways' [places](#pathways): a unit is 44.45 mm
from unit 1 where the 3D rack stands it (its kit's, else 100 mm up), the
ports a little in front of the front rail (behind the rear one), and the
roof entries at the rack's height.

When the cable has a stored [floor-plan route](../features/floor-plans/cables.md#lengths)
between racks, the route's first or last tray at each rack chooses the way
out: a tray at or above half the rack's height means the **roof** entry
(overhead), below it the **floor** entry (underfloor or on the floor). With
a recorded route in the rack, the room route's drop at that end runs from the entry (the
rack's top, or the floor) to the tray instead of from the port, and the
route's own length adds:

```
length = route run + level changes
       + (way A + entry A ↔ first tray) + (way B + last tray ↔ entry B)
       + service loop × 2, then + slack %, rounded up to the step
```

An end without a recorded route keeps the floor plan's own drop. For a cable
with both ends in one rack the estimate is its route, by the same rules.
Recording or changing a rack route re-measures the cable's stored room routes, and a
cable length a route computed follows; a length a person entered is never
changed. The **Route in racks** card shows the estimate.

### Permissions and API

They are the *Cable routes in racks* object type, scoped by the rack's site, and the
cable must be one the reader may view; site roles get it. Every route is
audited.

- `GET /api/cable-ways/summary/?cable=<id>` (and `POST
  /api/cable-ways/propose/` with `{cable_id}`, the same): `mode`, `racks`
  (each `rack`, `end`, `ports`, `route` - `{exit, elevation_mm, tray}` from
  the stored route, or null - `proposal` with `hops`, `exit`, `points`,
  `length_mm`, `reasons`, `alternatives`, and the stored `way`), `orphans`
  (routes of racks the cable left) and `length` (`length_mm`, `ways`,
  `route`, `run_mm`, `drop_a_mm`, `drop_b_mm`, `way_a_mm`, `way_b_mm`,
  `extra_mm`, `slack_mm`). Nothing is written.
- `POST /api/cable-ways/accept/` `{cable_id, rack_id, alternative?}`
  records the proposal (an automatic route); `POST /api/cable-ways/dismiss/`
  `{cable_id, rack_id}` records a dismissed one.
- `/api/cable-ways/` (`?cable=`, `?rack=`, `?pathway=`, `?state=`): a route
  is `cable_id`, `rack_id`, `state` (`recorded` or `dismissed`), `hops`
  (`[{key or pathway_id, enter_u, leave_u}]`) and, optionally, `exit`
  (`top`, `bottom`, `side`; an entry as the last hop says it, and a route
  between two ports in one rack ends at the far `port`). The hops must be
  the rack's shown pathways, an entry last, a run's units inside the
  pathway and joining the hop before; `points` (mm in the rack: across
  from the centre, back from the front, up from the floor), `length_mm`
  and `end` are worked out. Every hop is stored with its pathway's row
  (`pathway`, pinned for an inherited one) and its `key`.
- A cable's `ways` (on `/api/cables/<id>/`) sums them up; `/api/cables/
  ?pathway=<row id>` lists the cables with a recorded route through one.

### In 3D {#cable-ways-3d}

The rack's 3D view and the floor plan's 3D room draw each rack's pathways and
the cables along their routes:

- **Managers and entries.** A kit's vertical managers stand in their
  [places](#pathways), stretched to their units; an add-on only once it is
  shown. Horizontal managers are devices, drawn by their models. A kit's
  roof and plinth carry their entries' cut-outs and brushes. A manager's
  cover (a kit part `<manager>:cover`, spec §14 v1.16) is left off while the
  routes are shown, see-through while they are ghosted and closed while they
  are hidden. Without a kit, and for pathways of a type or a rack, Danbyte
  draws its own: a thin channel open on the side its cables enter (with
  fingers at their pitch for a finger manager or D-ring), and an entry as a
  framed opening with its brush.
- **Cables along their routes.** Each stored route starts where its port's
  seated cord ends - the tail of the plug the device's model draws, in the
  cord's jackets and colour - or, with no cord drawn, at the port's own
  anchor past a plug's reach. From there it runs on along the tail by a
  bend's clearance, then down to a lane just under the panel's port rows
  (over the top row when the run heads up and the tail does not hang
  down), along that lane in front of the plugs to its manager, into it,
  along it, and to the far port the same way mirrored, or under the roof
  (over the floor) to its entry and out. Cords off one panel fan out a
  cable's width apart in depth, then in height, the one nearest the
  manager innermost, so they read as a bundle. In the rack view a cord's
  tail that no shown route continues ends in a short taper. Cables sharing a
  manager lie side by side in its inside, in lanes fixed by cable, one
  diameter apart and never outside it. Colour is the cable's; thickness
  its outer diameter, else its type's (Cat6 6.1 mm, fibre 3 mm, a DAC
  4.5 mm, a power cord 8 mm).
  **Recorded** routes are solid; **proposed** ones see-through, as they count
  for nothing until accepted. Dismissed routes draw nothing. A route that names a
  pathway the rack no longer shows skips that hop.
- **Near and far.** Up close each cable is drawn; further off each manager's
  cables are one bundle, as thick as their cross-sections together.
- **In the room** a cable with a route leaves its rack by the entry and the
  room's run carries on from there along its trays to the other rack's entry,
  so it reads as one cable, rack → tray → rack. A cable without a route, or with
  **Cable routes** on *Hide*, runs port to port as before.
- **Cable routes: Show / Ghost / Hide** (the rack view's toolbar; the room's
  View menu) - Ghost draws the cables see-through with the managers and
  entries solid. Kept in this browser, shared by both views.
- **Fill** marks each manager with a narrow strip down its front, coloured
  by how full it is: the recorded cables' cross-sections over its inside
  times its fill limit - green, amber from 70 %, red past the limit. The
  manager itself keeps its colour; a roof or floor entry takes the colour. Indicative only: it uses type diameters where a
  cable records none; the [Pathways](#pathways) tab's counts are the record.
- **Trace.** Click a cable in a rack (or a run in the room) to pick it: the
  cable itself becomes the highlight - its real path through both racks
  and the trays drawn as one tube in the trace colour, never thinner on
  screen than about 6 px however far off, and unlit so no shadow hides it.
  Where it runs behind a cabinet, a panel or other gear it still shows,
  faint and see-through, so you see both where it goes and that it is
  behind something. The other cables and routes step back to a faint ghost.
  A ring marks each end port with a short label (**A** / **B** ·
  device · port). When the cable's
  [trace](cabling.md#tracing-a-connection) carries on through patch
  panels (front and rear ports), the other cables of that path drawn in
  the view are traced with it and each panel it passes is a numbered ring
  (1, 2, …). On a pick one bright band runs along it once from A to B;
  after that it stands still (with reduced motion on, there is no band).
  The card has **Fit** - the camera frames the whole traced path, looking
  at its ports - and, with panels on the path, **‹ ›** to step the camera
  from one panel to the next (the card names the panel and its ports). A
  click elsewhere or **Esc** lets it go. The trace colour is the theme's
  `--syntax-number` violet, kept apart from the blue the app uses for a
  selection and from the usual jacket colours.

`manage.py propose_cable_ways --tenant <slug> [--rack <name or id>]
[--cable <id>]` prints the route it would propose for each cable with an end
in those racks, its length and reasons; nothing is written without
`--apply`, which records them (**Save**) or stores them as
proposals to accept (**Suggest**). Manual and dismissed routes are kept.

## Rack elevations

The rack's **Overview** puts the rack's facts on the left - the **Rack** and
**Capacity** cards, with custom fields between them - and the rack itself on
the right, under **Elevation**: paired elevations, **front and rear side by
side**. Until you zoom by hand the zoom steps down until both faces fit the
column, so a whole rack reads without scrolling; **−** and **+** take over
from there. Zoomed wider than the column, the faces scroll sideways with
their scrollbar floating at the bottom of the window. The Devices tab keeps a single toggleable elevation beside a
searchable list of the rack's devices. Three
**display modes**:

| Mode | Shows |
|---|---|
| **Names** | Clean labeled blocks (position, name, height). |
| **Images** | The device type's [rack-face image](device-catalog.md#rack-face-images) stretched across the block, name overlaid. Gear without ears and with a recorded width or height is drawn at its size instead, centred on its lowest unit ([rack mounting](device-catalog.md#rack-mounting)). |
| **Render** | The type's **faceplate drawn as hardware** (the same mm-true port rendering as the device page), whole rack at true proportions. |

**Display ▾**, after the modes, holds the drawing's ticks: **Text** (Images
and Render) writes the names over the photos and drawings, so a photo-real
rack stays clean when you want it to; **Ports** draws each device's live
ports - see [below](#live-ports-on-the-elevation); **Pathways** draws the
rack's [pathways](#pathways-elevation) to edit, with **Fill** beside it;
and **Show** picks the gear to show. On a narrow screen the button is its icon.

**Depth-aware faces:** a device mounts on one face, but if its device type is
**full depth** (the default) it fills the other face too, and shows its
**other side** there: in Names a block like its own; in Images its type's
rear photo; in Render its rear photo with the ports marked on it, or the
drawing of its rear. Where the type has no rear photo or drawing, the block
is **hatched** (diagonal stripes) with its name, so the face still shows
what's blocking the space - never an empty block. Mark shallow gear (patch
panels, half-depth switches) as *not* full depth on the device type and it
frees the other face.

**Show** keeps the gear mounted on one face - **Front-mounted** or
**Rear-mounted** - or **All**. The gear it leaves out stays in its units as
nameless hatched space, on both faces, so the used and free units still read
true; the 0U strips on the rails always show. The choice is in the URL
(`?show=rear`), like the 2D | 3D switch, so a link opens the same view.

Elevations follow the rack's **width** (10″ / 19″ / 21″ / 23″) - a 10″
lab rack draws narrower than a 23″ telco rack, and Images/Render modes use
true 1U proportions so photos aren't squashed. Occupied units fill
edge-to-edge and take the **device role's color** in Names mode.

On a rack's own page you can **drag device blocks between units** - drop a
block on an empty band and the device re-mounts with that band as its top U
(occupied space, rack edges and half-width columns are respected; a plain
click still opens the device). **Export** saves the front + rear pair for a
change ticket, a wiki page or the rack door (see [Export](#export)).

### Export

**Export**, at the end of the Elevation toolbar, saves the rack as a file
(on a narrow screen the button is its icon). The file is drawn from the
rack's data, not captured from the screen, and is light-themed whatever
theme the app is in: the front and rear side by side under their names,
the units numbered beside each frame in the rack's own numbering, every
device in its units in the mode on screen - Names, or Images with **Text**
on or off - half-width devices in their half, the 0U strips in their rail
lanes, and full-depth gear's other side on the face it isn't mounted on: a
block like its own in Names, its rear photo in Images, hatched with its name
where it has none. **Show** applies too: the gear it leaves out is drawn as
nameless hatched space.

| Format | What you get |
|---|---|
| **PNG** | The drawing at twice screen resolution |
| **SVG** | The same drawing as vectors, with its font and every photo inside the file, so it opens anywhere without Danbyte |
| **PDF…** | The drawing on one sheet of A4, A3, Letter or Tabloid, portrait or landscape - A4 portrait until you choose - fitted, under a title block |
| **Print** | The same PDF on the paper last chosen, in a new tab to print |

The PNG and SVG carry the rack's name over the drawing, with its site,
location, width, units used and the time. On a PDF the title block sits in
the sheet's bottom-right corner and is written by the server from the rack:
its name; its site, location, type and the units used and free; the date,
the Danbyte version and the page. Print it at **Actual size**; if the
browser blocks the new tab, the PDF is downloaded instead. The paper is
remembered in your browser, and Print shows which it will use.

Every file is named after the rack and the day:
`r12-elevation-2026-10-02.pdf`. A photo that will not load is drawn as its
device's Names block - on a device's other side, hatched - and the menu says
how many. **Render** has no vector
drawing yet: in Render the PNG is a picture of the screen, and the SVG and
PDF draw the Images look - the menu and the PDF dialog say so. The 3D view
keeps its own **PNG**.

### Live ports on the elevation

On the rack's own page, with **Ports** ticked in Display ▾ (the default),
the elevation carries every device's port state, read for the whole rack in
one request while the Overview is open (the
[port state](#api-port-state-and-3d-geometry) below):

- **Render** draws each device as its device page's Panel does. A type with
  [photo ports](device-catalog.md#photo-ports) shows its photo with the
  ports marked on it; any other draws its faceplate as hardware - its type's
  saved layout with the installed modules composed in, or the automatic one.
  **Images** marks the ports on the photo the same way; a type without photo
  ports keeps its plain photo. On the face a full-depth device isn't mounted
  on, its rear plate is live the same way: a server's NICs and power inlets
  on its rear photo.
- Ports wear the device page's colours: cabled ports in their speed tier,
  free ones outlined, reserved amber, disabled dashed, trunks notched; a
  hardware marker wears its part's status and a module bay its occupancy.
  Where the device is polled over SNMP, a port also wears its **live dot**.
- **Hover** a port for the device page's hover card - the fields set under
  [**Settings → Devices & maps → Devices → Port pop-up**](../reference/app-settings.md#devices-port-popup), including **Far end**: the device and
  port its cable reaches, named only when you can view that device.
- **Click** a cabled port to open the trace of its run in a dialog; a free
  port opens its own page, and a click between ports opens the device, as
  before. A disk bay or another hardware marker shows its part, and its
  card - or a right-click on it - sets the part's
  [status](device-panel.md#part-status); the rest of the part is edited on the
  device.
- **Right-click** a port for the device's port menu - connect a cable,
  trace, disconnect, reserve, mark connected, edit - and a module bay on a
  photo for its module menu (install, replace, edit, remove), the
  [device page's menus](device-panel.md#right-click-menus), each item shown only
  when you may do it. The [rack in 3D](#the-rack-in-3d) offers the same on its
  devices' photo ports, mapped model ports and module bays.
- Every block shows its **ports in use** over its counted ports - `38 / 48`,
  in all three modes, on the face the device is mounted on only - by the
  [port counting rule](devices.md#what-counts-as-a-port): ports cabled or
  reserved, out of its physical interfaces and front ports, plus its virtual
  interfaces where **Count virtual interfaces as ports** is on. Hover the count for
  that in words. A device with no counted ports shows none. In Images and
  Render the count goes with the name, so **Text** off clears both.

**Ports** off draws the elevation as it was before: the bare photos in
Images, each type's plain drawing in Render, and no counts. The tick is kept
in your browser, and it is the same one as on a
[cabinet's plate](cabinets.md).

The elevation asks nothing per device for its ports: each device type loads
once, and the live SNMP state once per device that draws interface ports in
Images or Render and that SNMP may have seen - polled with interfaces, or a
stack member. It is shared with the device page and the 3D room, and fresh
for a minute. Names mode asks for no SNMP state at all.

The **Capacity** card gives the rack's **Free** units (those no device
occupies) and its ports in use over counted ports, in two rows: **Ports**,
the counted interfaces of its devices that are not patch panels, and
**Panel ports**, its front ports and every port of a patch-panel device -
the split the racks list, the floor plan and the site's
[Capacity](../models/site.md#the-capacity-tab) tab show, so a rack reads the
same everywhere. Each links to **DCIM → Connections → Port utilization**
filtered to this rack (`/port-utilization?rack=<id>`), for the per-device
breakdown. Like the rack's used units and power, the rack's port figures
count every device in it, while the blocks and the breakdown list the
devices you can view.

!!! note "Changed in 0.17"
    The Capacity card's **Ports** row counted a rack's patch-panel ports
    together with its devices' interfaces. They are now two rows, **Ports**
    and **Panel ports**, which add up to the old figure.

### The rack in 3D

**2D | 3D**, first on the Elevation toolbar, swaps the drawing for the rack in
3D (`?viz=3d` keeps it in the URL) - the same cabinet, devices and photo
faceplates as the floor plan's [3D room](../features/floor-plans/3d.md),
this rack alone. Click to set the pivot, drag to turn around it, right-drag to pan and scroll to zoom toward the pointer ([how 3D views move](../features/floor-plans/3d.md#navigate-3d)); **Orbit** / **Pan** sets what a drag does; **Front** and **Rear**
look straight at either face, and a double-click on a device frames it.
Ports on the photos are coloured as the room colours them - cabled by
speed, free faint, disabled grey, live SNMP where it is polled - and a port
held for a cable shows amber. Click a device or a port for its card;
**PNG** saves the view. The view draws at the quality picked in a floor
plan's 3D View menu on this device. **Pluggables** and **Stacks** choose
how the parts in model ports and a switch stack's
[stack cables](virtual-chassis.md#in-3d) draw (**Show**, **Ghost** or
**Hide**, kept in this browser), and **Blanks** shows or hides the
[blanking fill](#look). **Cable routes** and **Fill** draw the rack's
[cables along their routes](#cable-ways-3d) and how full its managers are;
`?cable=<id>` (the Route in racks card's **Show in rack**) opens it with that cable's
route lit.

The cabinet is built from its [Look](#look): its frame, doors, side
panels, top, base and colour, from its rack kit's parts when it has one.
A kit's split doors and side panels keep their frame members at their real
size on any rack, glass doors are see-through, and with **U numbers** on
the rack's own numbering is printed on the kit's U strips, on every post.
**Click a door to open it**: it swings out on its hinge side, and a split
door's leaves open one at a time; click it again to close it. Open doors
are yours alone and last until the page reloads - nothing is saved. With
reduced motion set in the system, doors snap open. A closed door catches
the click, so open it before picking a device behind it, or use **Cutaway**
or **X-ray**, which draw no doors. The shell modes keep their meaning:
**Solid** draws the doors and panels, **Cutaway** the frame only, **X-ray**
the frame up close and an outline far off.

Gear stands on the rails: a front-mounted device's faceplate on the front
rail, a rear-mounted one's on the rear rail (**Rail depth** behind the
front one), and on a 2-post frame both on the one mid-depth rail. A device
fitted at its type's mid or rear ear position stands out from the rail by
that position's offset - see [Rack mounting](device-catalog.md#rack-mounting).

Racks roll up **power**: supply is every *primary* power
feed delivered to the rack (volts × amps × max-utilisation%,
three-phase × √3) - or, where no primary feed with a voltage and amperage
reaches the rack, the rated (maximum) draw of the rack's PDUs, marked as a
**PDU rating**. A PDU's inlets are redundant feeds of the same outlets, so a
PDU counts its smallest rated inlet - unless its outlets name different
inlets, when each inlet feeds its own bank and they add up. Two or more PDUs
are taken as A and B sides, split as evenly as their ratings allow, and the
supply is the smaller side, since either
side must carry the rack alone: an unequal pair of 3.7 kW and 7.4 kW is
3.7 kW, four equal PDUs two of them. A **Power budget (W)** on the rack
form (`max_power_w`) overrides both: what the rack may draw - a cooling or
contract limit - whatever its feeds could deliver. With a budget set, demand
is measured against it and the figure is marked *budget*; the API keeps what
the feeds or PDUs would give as `supplied_w`. Demand is the racked devices' power-port draws -
allocated where you've recorded it, otherwise the nameplate sum (labelled
*nameplate*). The rack page shows **demand / supply** (`1.2 kW / 3.6 kW`,
in W below 1 kW) and turns red when over; a rack drawing power with neither
a feed nor a PDU rating says *No feed*. The floor plan's tile popover and
rack panel read the same figure, and so does the racks list's **Power**
column, with a bar in front: it is offered in the list's **Columns** menu,
hidden until you tick it. The list pages on the server, which works the
figure out for the page's racks only, so the column does not sort.

The rack's **Power feeds** tab lists the feeds delivered to it, the same rows
as the feeds list; tick them to edit or delete several at once (see
[Power](../features/power.md#editing-and-deleting-several-at-once)).

Racks roll up **cooling** the same way: the heat their devices give off -
each device's type heat output where it has one, else the power it draws,
PDUs aside - over the rack's **cooling capacity**, on the same scale and with
the same *nameplate* fallback. The rack page's Capacity card reads it under
**Cooling** (`3.2 kW / 10 kW`, *No capacity* without one), with the rack's
**Cooling capability** beneath, and the racks list offers a **Cooling**
column like **Power**. The capability decides which liquid, hybrid and
immersion hardware the rack takes - air-cooled gear goes in any rack - and a
device it does not take is refused. See [Cooling](../features/cooling.md).

The racks list offers **Ports** and **Panel ports** the same way - hidden
until ticked, each a bar and *in use / counted* (`46 / 48`), opening the
Port utilization page on the rack; like **Power**, neither sorts. Counting
ports costs the list a few queries, so it asks for them
(`?include=ports`) only while one of the two is shown.

A rack's space, power, cooling and ports share one scale wherever they are
drawn as a bar or a colour: green up to the warning level, amber above it, red above the
critical level. The levels are 80 % and 95 % until a tenant admin changes them
under **Settings → Devices & maps → Devices → Rack capacity** (`capacity_warn_pct`,
`capacity_critical_pct`; the warning level must sit below the critical one).
The racks list's **Used**, **Power** and **Ports** bars, the floor plan's
tiles and its [Color by](../features/floor-plans.md#color-by) legend, the
tile popover, the 3D room and the site's Capacity tab all use them. A page
already open picks up changed levels on its next load.

!!! note "Changed in 0.18"
    The 80 / 95 % levels are a tenant setting, and a rack can carry a power
    budget that capacity measures against instead of its feeds.

!!! note "Changed in 0.17"
    Power figures of 1 kW and up read in kW (`3.6 kW` where the page showed
    `3600 W`). A rack with no primary feed had no supply figure at all; it now
    falls back to its PDUs' inlet ratings, taken as A and B sides - model
    the feeds (a primary and a redundant one) for the exact figure. The
    racks list's **Used** bar measures the exact share: a 42U rack with 40U
    used (95.2 %) is red there now, as it already was on the floor plan.

!!! note "Changed in 0.17.2"
    The PDU rating no longer adds up a PDU's inlets or averages a pair: a
    PDU with two 3680 W inlets rates 3680 W (it read 7360 W), and a 3680 W
    and a 7360 W PDU rate 3680 W (it read 5520 W).

!!! note "Power numbers changed with the PDU fix"
    Devices that **have power outlets** (PDUs - distributors) no longer
    contribute their inlet draw to the rack's demand: a PDU's inlet
    restates its children's draws, so counting both **double-counted**
    every rack that recorded its PDU. If a rack's demand dropped after
    upgrading, this fix is why - the new number is the honest one.

Racks can carry a **weight budget** (max weight + unit on the rack form -
the floor or rack load rating). Every racked device's *type* weight sums
against it, normalised to kg; the rack page shows **used / budget** and turns
red when over. Types without a weight contribute nothing, so the number is a
floor, not a guarantee.

Racks can carry a **location** (building / floor / room within their
site) and a [**room**](rooms.md) in it - the Locations page's **Rack
elevations** button then shows exactly the racks in that location, and
`/api/racks/?location=` and `?room=` filter likewise. A wall wider than
the page scrolls sideways from a scrollbar that stays at the bottom of the
window, so there is no need to scroll down past the racks first. The
wall reads the devices of all its racks in one request:
`/api/devices/?rack=` takes one rack id or several, comma-separated. A
location can also be drawn as a [floor plan](../features/floor-plans.md),
with tiles linked back to its racks.

Every device's own page shows its rack with the device **highlighted**.

## Images

The rack's Overview has an **Images** gallery - attach any number of captioned
photos (front/rear shots, cabling, labels). Uploading and removing require
**change** permission on racks; viewers see it read-only. It's the same shared
attachment system used on [devices](devices.md#images), sites, and locations -
including the grid/list toggle and the file details the list shows.

## API: a floor plan's racks and their ports

`GET /api/racks/?floor_plan=<id>` lists the racks the tiles of one
[floor plan](../features/floor-plans.md) stand for, each once - none unless you
can view that plan. Add `include=ports`, on the list or on one rack's
`GET /api/racks/{id}/`, and each rack also carries its port figures, split in
two:

- `ports`: the counted interfaces - physical, plus virtual ones where
  **Count virtual interfaces as ports** is on - of its devices that are not patch
  panels;
- `panel_ports`: its front ports, and every counted port of a device whose
  role is a patch-panel role.

Each holds `total`, `connected`, `reserved`, `free` and `marked` under the
[port counting rule](devices.md#what-counts-as-a-port); added together they
are the rack's `ports` in the [port state](#api-port-state-and-3d-geometry)
below. Without `include=ports` both are null. Like the rack's units and
power, they count every device in the rack. A page of racks costs the same
number of queries whatever stands in them, ports or not.

A rack's `power` holds `available_w`, `allocated_w`, `maximum_w` and
`supply`: `feed` when the supply is its primary feeds, `pdu_rating` when it is
its PDUs' inlet ratings (the smaller of two sides), null when there is
neither. Its `cooling` holds `available_w` (the cooling capacity),
`heat_allocated_w`, `heat_maximum_w`, `supply` (`budget`, or null without a
capacity) and `mismatched`, and `cooling_free_w` is the capacity less the
allocated heat - see [Cooling](../features/cooling.md#in-the-api), with the
`?cooling_capability=` and `?cooling_free_w_gte=` filters. A site adds its
racks up floor plan by floor plan on its
[Capacity](../models/site.md#capacity) API.

## API: port state and 3D geometry

Two read-only endpoints serve a single rack's views. Both need **view** on
racks, and each costs the same number of queries whatever the rack holds.

`GET /api/racks/{id}/port-state/` returns every port in the rack:

- `rack`: `u_height`, `u_used` and `u_free` (the units its devices occupy,
  as the Overview's *Used* counts them), `power` (the same roll-up as the
  rack page), `ports` and `count_virtual`. `ports` holds `total`,
  `connected`, `reserved`, `free` and `marked`, counted by the
  [port counting rule](devices.md#what-counts-as-a-port); `count_virtual`
  says whether virtual interfaces were counted.
- `devices`, keyed by device id, each with:
    - `ports`: the device's counts, the same numbers as its Port utilization
      card. A device with no counted ports reads zero.
    - `face`: its photo-port markers resolved to its real components, as
      `GET /api/devices/face-ports/?ids=` returns them, with `drift` always
      null.
    - `interfaces`: its physical interfaces, with what the drawn faceplate
      colours and hovers them by: name, label, type, speed, enabled, VLAN
      mode, VLAN and tagged count, LAG, IPs, MAC, MTU, description and tags.
      The cable comes as its state (`free`, `connected`, `reserved` or
      `marked`) with its id, label and type, and `peer` names the far end.
    - `modules`: its installed modules as the drawn faceplate composes them -
      `id`, `module_bay`, `module_type_faceplate` and `module_interfaces`,
      as `GET /api/modules/?device=` gives them.
    - `components`: by kind (`console-port`, `power-port`, `front-port`…),
      the `id`, `name` and `type` of each component of a kind its type's
      saved faceplate layout (or a module type's) places - only those kinds.
    - `observed`: whether SNMP may have seen its ports - it was polled with
      interfaces, or it is a stack member, whose stack's poll may describe
      it. The page asks for live port state only for these.

The rack's figures count every device in the rack, as its used units and
power do. The `devices` entries list only the devices you can view, and in
them only the interfaces, IP addresses, modules and components you can view.
A photo marker for a port you can't view - a front port, a power port - stays
unresolved, without its id, cable or far end; `GET /api/devices/face-ports/`
follows the same rule. A far end is named only when its device (or, for a
PDU inlet, its power feed) is one you can view.

`GET /api/racks/{id}/scene/` returns the rack alone for a 3D view. It is the
same object a [floor plan's](../features/floor-plans/3d.md) 3D
scene carries for a rack tile: size, numbering and outer dimensions (its
type's when the rack has none), plus the
positioned and side-mounted devices with their photos, port markers, power
component names and the feed type of each PDU. The devices are limited to the
ones you can view. `pathways` are its shown pathways with their places
(`key`, `source`, `kind`, `subkind`, `side`, `face`, `surface`, `u_from`,
`u_to`, `inner_w_mm`, `inner_d_mm`, `fill_limit_pct`, `label`, `addon` and
`geo`: a manager's `x0`/`x1`, `y0`/`y1`, `z0`/`z1`, `cx`/`cy` (its inside's
centre), `wall`, `open` and `pitch_mm`; an entry's `x`, `y`, `z`, `w`, `d`;
a 0U channel's `x`, `y`, `z0`, `z1` - mm as above). `ways` are the stored
recorded and proposed [cable routes](#cable-ways) through it of the cables you
can view: `cable_id`, `label`, `color`, `type`, `outer_diameter_mm`, `end`,
`state`, `source`, `exit`, `hops` and `ends` (each `end`, `device`, `port`
and `kind`).

## API: the elevation as a PDF

`POST /api/racks/{id}/export/pdf/` lays the elevation out on one sheet of
paper and returns the PDF as a download. The body:

| Field | Shape |
|---|---|
| `svg` | the drawing, as the Export menu's SVG draws it (required) |
| `paper` | `{size: a4\|a3\|letter\|tabloid, orientation: portrait\|landscape}`; A4 portrait when absent, and either key alone keeps the other's default |
| `title_block` | `false` leaves the title block off; `true` by default |

The title block is written by the server from the rack - its name; its
site, location, type and the units used and free, counted as the rack's
*Used* figure counts them; the date, the Danbyte version and `Page 1 / 1` -
and nothing in the request changes it. The drawing is the one your browser
made from the devices you can view.

It needs **view** on racks (a 403 without), and the rack must be one you can
see: another tenant's, or one outside the sites you are limited to, is a
404. The SVG is checked and limited exactly as the topology's is - the same
sanitizer and size, text and render limits (see
[PDF export API](../features/topology.md#pdf-export-api)) - and the same
one PDF at a time per user and two at a time across the server count every
drawing's PDFs together.

`?print=1` answers `{"url": "/api/racks/{id}/export/pdf/<token>/"}` instead
of the file: the PDF for five minutes, to you alone and in the same tenant,
while you can still view the rack. `GET` it to open the PDF in the browser,
or add `?download=1` to save it. You keep one such rack PDF per tenant: a
newer one replaces it, and the older link is a 404. Without a cache to keep
it the answer is a 503.
