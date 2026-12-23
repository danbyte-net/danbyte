---
icon: lucide/box
---

# Device catalog

Before you add devices, it helps to define the **catalog** they draw from:
who makes the hardware, what models exist, and how you classify devices. You
build this once and reuse it across every device.

There are five catalog objects, each with its own sidebar page:

| Object | Answers | Example |
|---|---|---|
| **Manufacturer** | Who makes it? | Cisco, Juniper, Dell |
| **Device type** | What model is it? | Catalyst 9300-48P |
| **Device role** | What job does it do? | Access switch, core, firewall |
| **Platform** | What OS does it run? | IOS-XE, JunOS, PAN-OS |
| **Platform group** | What OS family is that? | Windows, Linux, network NOS |

## Manufacturers

The vendor. Create a manufacturer with a **name** (and optional URL and
description) before - or while - creating its device types.

!!! note "Can't delete a manufacturer?"
    A manufacturer can't be deleted while device types still reference it. Remove
    or reassign those device types first. The delete dialog tells you when this is
    the case.

## Device types

A **device type** is the reusable hardware template - "a Catalyst 9300-48P is 1U
tall, made by Cisco, model C9300-48P." Every device of that model points at the
same type, so you describe the hardware once.

Fields:

- **Manufacturer**, **model**, **part number**
- **Platform** - optional default OS for devices of this type. A device
  without a platform of its own inherits it - see
  [effective platform](#platform-groups-and-the-effective-platform)
- **Height (U)** - how many rack units it occupies
- **Rack width** - full (default) or **half**, for gear like a Mellanox SN2010
  where two units mount side-by-side in one U (see
  [half-width devices](racks.md#half-width-devices))
- **Full depth** - occupies both rack faces (default). Shallow gear unticks
  this and frees the opposite face in [rack elevations](racks.md#rack-elevations).
  A change to the height, width or full depth that would put a racked device
  of the type over another or past the top of its rack is refused, naming the
  devices.
- **Generate 3D model** - draw a 3D model built from the type's ports and
  bays while it has none ([generated models](model-packs.md#generated-models)).
  Off by default.
- **Rack mounting** - its rack ears and where they fit
  (`rack_mount`, see [Rack mounting](#rack-mounting))
- **Airflow**, **weight** - hardware facts (airflow also exists per device as
  an override). The airflow directions - front to rear, rear to front, left
  to right, right to left, passive, mixed - are the `airflow` list of
  `GET /api/dcim/choices/`, the list the forms offer and the library import
  accepts; the type's page shows it in the **Hardware** card.
- **Cooling** - how the hardware is cooled: air, liquid, hybrid or immersion
  (`cooling_method`; blank reads as air). A device of the type takes it unless
  it sets its own, and a rack's cooling capability is checked against it -
  see [Cooling](../features/cooling.md).
- **Heat output (W)** - the heat the hardware gives off, where that is not its
  allocated draw (`heat_output_w`): a rack counts it in place of the device's
  draw when it adds up its heat. Blank counts the draw. Cooling and heat
  output sit in the form's **Chassis** card and the page's **Hardware** card.
- **Size (mm)** - the body's width, height and depth, in tenths of a
  millimetre. Drawings scale the hardware by it, and it sizes the type's
  devices on floor plans: a free plan places a device at its width × depth
  ([True size](../features/floor-plans/equipment.md#true-size)), and the 3D room
  stands one with no model as a box of that size. A device can carry its
  own size over the type's ([Size](devices.md#size)). A rack-mounted type
  (Height (U) above 0 and no DIN rail profiles) can't record a body taller
  than its units: more than 44.45 mm a unit, plus 0.5 mm for datasheet
  rounding, is refused on the height (a 1U type takes up to 44.95 mm). The
  rule is checked when the height, the units or the DIN profiles change,
  so an older record can still be edited. A
  wider body than the rack takes is not refused - racks come 10 to 23 inches
  wide, and many datasheets give the width across the ears - but a
  [generated model](model-packs.md#generated-models) draws no wider than the
  19-inch rack face.
- **DIN rail** - the rail profiles the type mounts on (*TS 35*, *TS 15*,
  *G 32*, *S7-1500*, *S7-300*) and the rail's position: its centreline below the body's top edge,
  the middle when left empty. A type with a profile needs its width and
  height. See [mounting devices](cabinets.md#mounting-devices).
- **I/O** - for a PLC module: its digital and analog input and output counts
  (`io`: `di`, `dq`, `ai`, `aq`, 0 to 1024) and voltage, shown on
  [stations](stations.md). Blank takes the model pack's `meta.io`. The form
  shows it for DIN-rail types. `/api/device-types/?din_profile=ts35` lists
  the types that mount on a rail profile.
- **Icon** - a Lucide icon (`icon`, e.g. `router`, `network`, `shield`)
  that devices of the type draw with on floor plans when zoomed out. It wins
  over the role's icon; a device can set its own over it. Blank uses the
  role's. The type's page shows it in the **Hardware** card. See
  [Icons when zoomed out](../features/floor-plans/equipment.md#icon-tiles).
- **Description**, **tags**, **custom fields**

Device types accept [custom fields](../features/tags-and-custom-fields.md)
(target **Device types**) - handy for catalog-level attributes such as a
warranty window or an end-of-life date that belongs to the model, not the
individual device.

### Rack mounting {#rack-mounting}

The **Rack mounting** card says how the hardware sits on a rack's rails:

- **Rack ears** - unticked for gear with none (shelf gear, a server on a
  sliding rail kit, free-standing boxes).
- **Front**, **Mid**, **Rear (mm)** - the ear positions the install guide
  offers, each as the faceplate's distance in front of the ear plane,
  positive toward the rack front: `0` for ears flush with the faceplate,
  `220` for ears fitted mid-chassis, a negative value for a recessed front
  fitting. Leave a position blank when the hardware doesn't offer it.
- **Reversed (mm)** - the box turned round in its U, its rear panel toward
  the rack front (Cisco's C9300 "rear mount"): the rear face's distance in
  front of the ear plane, `0` for ears flush with the rear panel.
- **Default position** - the fitting it ships with.
- **Ear plate (mm)** - the ears' plate thickness, 0.5-10 mm; blank is 2.
- **Rails** - none, fixed or sliding.

Not recorded, a type has front ears flush with its faceplate, as every type
had before. A device of the type picks its **Ear position** on the device
form (shown when the type offers more than one); blank takes the type's
default, and a position the type doesn't offer is refused. A type can't
drop a position its devices are fitted at. The device page's Rack card shows
the fitting.

The library and pack import read a `rack_mount:` block (the export spec's
§8 "Rack mounting"):

```yaml
rack_mount:
  ears: true
  positions: { front: 0, mid: 220, rear: 430, reversed: 0 }
  default: front
  rails: none
  ear_mm: 2        # optional
```

Next to it, a type may give its body size and rack width:

```yaml
width_mm: 310.6     # the body, not the ears
height_mm: 28.9
depth_mm: 205.7
rack_width: half    # full (default) or half
```

A desktop or half-width unit is drawn and framed by this size: without it a
1U type is drawn the full rack width. The import sets them on new and matched
types alike; a rack width change waits while devices of the type are racked,
and is reported. A height taller than the type's rack units is skipped and
reported.

A block that can't be used is dropped and reported. The API carries the
block as `rack_mount` on the type, and on a device `ear_position` plus a
read-only `rack_mount`: `{ears, position, offset_mm, shift_mm, rails,
reversed, ear_mm}`, where `shift_mm` is how far the device's 3D model stands
in front of the rail (its origin is the front of its ears in the front
position) and `reversed` says it is turned round. `ear_position` takes
`front`, `mid`, `rear` or `reversed`.

In the [3D racks](racks.md#the-rack-in-3d) a device stands on its rack's
rail plane, out by its fitting: its faceplate `offset_mm` in front of the
front rail, so gear fitted mid-chassis sticks out of the rack front by its
mid offset. A rear-mounted device stands on the rear rail and moves toward
the rear by the same rule. A reversed device is turned round on its rail,
its rear face `offset_mm` in front of it and its faceplate toward the other
aisle. Ears are drawn at their plate thickness (2 mm unless the type gives
its own), their back on the rail's face, so eared gear stands that much
further out. Gear without ears
has its faceplate on the rail. Gear without ears and with a recorded
width or height (the device's own [size](devices.md#size), else its
type's) - a desktop router or firewall on a shelf - is drawn at that
size, centred across the rack and standing on its lowest unit, never
stretched to fill its units; it is still drawn no wider than the rail
opening nor taller than its units. The 2D elevation's Images mode draws
its rack-face image the same way. Gear with ears keeps filling the rack
face, a model wider than the face shrunk to it.
A 3D model stands by its origin - the front of its ears, or the faceplate
of earless gear - not by the front of its box, so whatever the model has
ahead of its ears (handles, a bezel, the adapters of a fibre panel) stands
out in front of the rail and the ears stay on the rail's face. A model
whose origin lies outside its own box (not made to the
[spec](model-packs.md)) is stood by its box's front instead, as is a
reversed device by its rear face.
On a 2-post frame both sides share the one mid-depth rail. Its model,
plugs, port markers, hover box and cable ends move with it.

!!! note "New in 0.21"

### Picking an icon {#icon-picker}

The role, device type and device forms share one **icon picker**: a search
box over every Lucide icon, with a **Network** group at the top - router,
switch, firewall, server, access point, camera, printer, phone, UPS and
power, PDU, storage, patch panel, load balancer, VPN, cloud and monitor.
The group's icons are found by what they stand for too: type `firewall` or
`ups`. **Clear** sets it back to blank. Nothing is pre-filled; every icon is
optional.

!!! tip "3D model packs"
    **Install pack…** on the Device types page installs a Danbyte
    [model pack](model-packs.md#installing-in-the-app): types with their 3D
    models, photos, photo ports and LEDs. It opens the same dialog as
    **DCIM → Device library**, and shows for users who may install packs.

### Importing from the device library {#importing-from-the-netbox-devicetype-library}

You rarely have to type a hardware model in by hand. **Import from library** on
the Device types and Module types pages opens
[Browse library](model-packs.md#browse-the-library) on that kind of type:
search for the part number, then **Add** it, or **Get pack** when it has a 3D
model. It works with and without internet on the server.

The definitions without a 3D model come from the community
[devicetype-library](https://github.com/netbox-community/devicetype-library)
(public domain), whose component templates use the same taxonomy as Danbyte's,
so they import 1:1.

For anything that isn't in the list, **Link or file…** on that page takes:

- **GitHub links** to `.yaml` files, one per line (regular `blob` links work),
- a **folder link**, a `/tree/` URL such as `…/device-types/Cisco`, to import
  every type in it (one manufacturer at a time; it runs in the background),
- the **YAML itself**, or
- **files**: `.yaml` files, or a `.zip` of them to pick from in the list.

A file may be 2 MB. Aliases (`*name`) and merge keys (`<<`) are refused, since a
few lines of them can unfold into millions, and a number or date may be 100
characters long; no library file comes near. The message
names the line.

The elevation images a file declares are downloaded with it from the community
project, except for a type added from the list, which asks first.

Manufacturers are created as needed. Everything Danbyte models - interfaces,
console/console-server ports, power ports/outlets, front/rear ports,
**module bays**, **device bays** (+ subdevice role, exclude-from-utilisation),
**inventory items**, plus **full-depth, airflow, and weight** - comes across, and
the library's **elevation images** are downloaded automatically when the file
declares them. The library has no cooling key, so a device type arrives
without a cooling method or heat output. **Module-type files** (`module-types/…`) and **rack-type
files** (`rack-types/…`) import through the same dialog - auto-detected, so a
mixed paste works; the keys a rack-type file may carry, Danbyte's own
`max_power_w`, `cooling_capability` and `cooling_capacity_w` among them, are
listed under [Rack types](racks.md#rack-types). On the
Rack types page **Import from library** opens the dialog itself, as the list
holds no rack types. The button is right after **Import / Export** on all three
pages (CSV round-trips live in that menu).
**Every construct in the library schema now maps** - anything unrecognised in
a file would still be reported, never silently dropped.

**Front ports and their rear ports.** A front port's rear port is read from
either library form: `rear_port` / `rear_port_position` on the front port
(older files), or the top-level `port-mappings` list (newer ones; it wins
when a file has both). A Danbyte front port links to one rear port, so a front
port with several mappings keeps its first and the import notes the rest; one
with no mapping is left out with a note. Module types don't carry front or
rear ports, so a module-type file's are reported as skipped.

**Aux ports.** The library has no aux ports; Danbyte's own `aux-ports` key
(rows with `name`, `type` and an optional `description`) becomes the type's
aux port templates. The type is one of the aux port types (`usb-a`, `hdmi`,
`rj11`, …), `other` for a connector none of them fits, such as an alarm
contact block; a type Danbyte doesn't know is left blank, with a note.
Module types have no aux ports: a module-type file's are reported as skipped.

Each file needs **add** on what it creates: a device-type file needs add on
device types, a module-type file on module types, a rack-type file on rack
types. A file you can't add is reported as refused and the rest of the batch
goes on. A folder import checks the same when it runs in the background.

**Vendor links in `comments`.** Library files put a type's vendor links in
`comments` as Markdown - `[… Data Sheet](https://…)`. A device or module
type imports them as link documents on its **Documents** tab, one per URL,
in a category picked from the link text (*Datasheet* for a data sheet,
*Install guide*, *Config guide*, *EoL notice*, otherwise *Other*; created
the first time one is needed, as [a model pack's links](model-packs.md#meta)
are). The description keeps the plain text: each link becomes its label,
and `comments` that are nothing but links leave it empty. Only public
`http(s)` URLs are taken; anything else (an image, a `mailto:`, an internal
host) stays in the description as written. A rack type has no documents:
its `comments` are its description unchanged.

Types imported before this carry the Markdown in their description. The
pages show its plain text either way; to move the links to the documents,
run

```bash
.venv/bin/python manage.py description_links [--tenant <slug>]   # dry run: lists the types
.venv/bin/python manage.py description_links [--tenant <slug>] --apply
```

It converts every device and module type (of the tenant, or all) whose
description holds a Markdown link: the link documents are added (a URL
already attached is left alone), the description becomes the plain text,
and on a type from a model pack the documents join its pack record and an
emptied description takes the pack's summary. The change log records it
with *Description links* as the cause. A second run finds nothing to do.

**Stackable switches:** the upstream library has no stack-position concept, so
its port names are literal (`GigabitEthernet1/0/1`).
Tick **Stackable** during import and Danbyte rewrites the leading slot digit
to the [`{position}` token](virtual-chassis.md#position-aware-interface-names)
(`1/…` → `{position}/…`, Juniper-style `0/…` → `{position:0}/…`) so one
imported type serves every member of a stack.

Library files that already write the stack member as NetBox's
`{vc_position:1}` need no option: it is always read as `{position}`
(`{vc_position:N}` as `{position:N}`).

**Server without internet access?** [Browse library](model-packs.md#without-internet)
works through your browser or from a file. For links, tick **Download with my browser** in the dialog. The links
you pasted - single files or a whole `/tree/` folder - are downloaded by your
browser (GitHub allows that cross-origin) and the YAML text is sent to Danbyte,
exactly as if you had pasted it; the server never contacts GitHub. The tick is
remembered per browser. It needs the reverse proxy's Content-Security-Policy to
allow `raw.githubusercontent.com` and `api.github.com` in `connect-src` - the
shipped nginx template does; a hand-written config must add them.

### Filtering a long catalog {#filtering}

Import a vendor folder or two and the catalog runs to hundreds of models, so the
Device types list carries a full filter rail. The search box still matches name
and model; the rail narrows by:

| Facet | Picks out |
|---|---|
| **Manufacturer** | one vendor's models |
| **U** | a height range - 1U top-of-rack gear, or everything ≥ 4U |
| **Images** | whether the type has a [rack-face photo](#rack-face-images) at all |
| **Faceplate** | how its devices draw their panel: **Photo ports**, **Custom** or **Auto** |
| **Usage** | **In use** vs **Unused** - catalog entries no device is built from |
| **Lifecycle** | [vendor lifecycle state](../features/lifecycle.md) - what's end-of-life |
| **Scope** | site-local vs tenant-wide entries, where the deployment scopes catalogs per site |
| **Tags** | any tag; the chips in the Tags column toggle the same filter |

Facets stack (**Cisco** + **Unused** + **End of life** is the prune list), and
the count chip beside the title always reports what survived them. A facet that
can't split the rows you have - every type global, nothing laid out yet - hides
itself rather than take up rail space.

Two columns carry what the rail filters on. **Images** shows which faces exist
(**Front**, **Rear**, or `-`), and **Faceplate** reads *Photo ports* when
[markers are placed on a photo](#photo-ports), *Custom* when a
[faceplate layout](#faceplate-builder) is saved, and a muted *Auto* when the
panel is drawn automatically - so **Images: Yes** plus **Faceplate: Auto** is
exactly the queue of types you have a photo for but haven't marked up yet. Hide
either column from the **Columns** menu if you don't work with panels; the
filters stay.

### Deleting types in bulk {#bulk-delete}

Tick the checkbox on any row and a bar appears at the bottom of the list with
the selection count, **Export** (CSV / Excel / JSON of just those rows) and
**Delete**. The selection is drawn from the rows the rail is currently showing,
so the usual prune - **Cisco** + **Unused** + **End of life**, select all,
delete - clears a vendor's dead models in one pass. The bar only appears if you
hold `delete` on device types.

The confirm names up to five of the types and, crucially, **sums the devices
attached to the whole selection**: *"12 devices use these types - they'll keep
working but lose their type reference."* Deleting a type never deletes its
devices; `Device.device_type` is nulled, so those devices keep running,
untyped, until you point them at another type. What *does* go with the type is
its own [component templates](#component-templates), faceplate and photo-port
markers.

Deletion runs through `POST /api/device-types/bulk-delete/` (`{ids}`) and
returns `{"deleted": n}` - a count of **types**, not of the templates that
cascaded with them. More than 100 types go to a background run - a library's
worth of templates in one request outruns the request timeout - and the button
counts along in hundreds (*Deleting… 3 / 8*). If one is refused the run stops
and the message says how many types went; the rest stay selected (see
[Large selections](../features/table-preferences.md#large-selections)). The
submitted ids are re-checked server-side against your
tenant and, where the deployment scopes catalogs per site, your site scope: an
id you can see but not write (a tenant-wide entry, or one local to another
site) is skipped rather than deleted, so `n` can be smaller than the number you
selected. Every removal lands in the change log.

### Rack-face images

On a device type's detail page you can upload a **front image** and a **rear
image** of the hardware. These get painted onto the device wherever it appears in
a [rack elevation](racks.md), with the device name overlaid - so a rack diagram
looks like the real thing. Use the **Front / Rear** toggle on the rack to switch
faces. The same images also render read-only on each **device's** Overview tab,
so you can see the hardware without opening the type.

Uploads are downscaled server-side to at most 2000 px on the longest edge -
aspect ratio preserved, EXIF rotation applied - so a raw phone photo doesn't
ship megabytes to every rack view. Library-fetched images get the same
treatment, and so do image attachments.

Every upload also loses its metadata - the GPS position, the camera and its
serial, XMP and IPTC data, comments - because device type photos are served
without a login. A photo that carries none is stored exactly as uploaded,
whatever its format. A re-saved animated GIF, WebP or APNG keeps every frame
with its timing, loop count and disposal, and a lossless WebP stays lossless.
0.17.0-dev3 kept the metadata of photos under 2000 px; `manage.py
strip_photo_metadata` (with `--dry-run` to list them first) re-saves the
photos stored since without it. It removes an old file only once the new one
has been read back clean with all its frames, and reports any photo it
kept instead.

A type with a 3D model can have these images **generated** from it, with a
third **3D** image (a three-quarter view) and its ports and status lights
placed on the faces - see
[Generated images](model-packs.md#generated-images). The 3D image shows
beside the title on the type's and its devices' pages and in spec sheets and
PDF reports. It can be uploaded or removed by hand like the faces
(`iso_image` / `clear_iso` on the `images/` action). A face uploaded by hand
is never replaced by generated images unless you tick it in the generate
dialog.

A [model pack](model-packs.md#rendered-photos) can also ship the faces
rendered in Blender. Its import uses them as the type's photos and places
the ports and LEDs on them. They count as generated: a later pack import or
**Generate images** replaces them. A face uploaded by hand is kept unless
the import is given `--replace-photos`.

### Recovering lost images {#reimport-images}

Images live in the media folder; the device types live in the database. Lose
the media folder - disk corruption, a restore that skipped `media/`, a botched
migration between hosts - and every type still *lists* an image it no longer
has. **Reimport images** on the Device types page (needs `change` on device
types) rebuilds exactly that: it matches your **existing** types against a
devicetype-library-layout repository and re-downloads their elevation images.
Nothing is created, renamed, or otherwise modified - only the two image fields
are written, and every write lands in the change log.

Point it at a repository in whichever form you have handy - plain
`owner/name`, a `github.com` URL (optionally `/tree/<ref>`), or a full https
base such as an internal mirror. The default is Danbyte's
[device-library](https://github.com/danbyte-net/device-library) fork, which
keeps the upstream layout: images at
`elevation-images/<Manufacturer>/<slug>.front|rear.png`. Matching reuses the
import's own naming: the slug embedded in a surviving image filename first
(it's still in the database even when the file is gone), then
vendor-prefixed slugs derived from the type's name, part number and model.

**Dry run** classifies without writing: **matched** (the repo has images for
it), **no match**, or **has images** (both faces present *and their files
actually exist on disk*). Apply is **fill-gaps-only** by default - a face is
written only when its field is empty *or* the field is set but the file is
missing from storage. That second case is the whole point: after media loss
the database still says "has image", and Danbyte treats it as a gap rather
than trusting the stale reference. Tick **overwrite** to replace intact
images too, e.g. after switching to a repo with better photos. A repo that's
unreachable mid-run marks the affected faces `fetch failed` and carries on -
one bad fetch never aborts the batch.

Small catalogs answer synchronously with a per-type report; anything over
~50 types runs in the background with the same pollable progress as the
[folder import](#importing-from-the-netbox-devicetype-library). The API is
`POST /api/device-types/reimport-images/` (`{"repo": …}`, flags `?dry_run=1`
/ `?overwrite=1`), which either returns the report or `202` + a run to poll
at `import-runs/<id>/`.

**Airgapped deployments** (update checks disabled) get a clean refusal
instead of a hanging timeout - no outbound request is attempted. Recovery
there is the offline route: restore the media folder from a backup, or
re-upload images per type, or import [bundles](#bundles) exported with
*Include photos*, which carry the files themselves.

### 3D models {#3d-models}

A device type can carry a **3D model** of the hardware. The
[3D room view](../features/floor-plans/3d.md) draws every
device of the type that stands on the floor with it, fitted to the
hardware's size. A [device](device-panel.md#3d-model) can have its own model,
which wins over its type's. A type without one draws a model Danbyte
[generates](model-packs.md#generated-models) from its size and components;
the card reads **Model: Generated** and the viewer shows it.

A type with a model shows it on its Overview in a **3D model** viewer at
the top of the right-hand column. The model stands the way the room stands
it, front toward you. It moves like every
[3D view](../features/floor-plans/3d.md#navigate-3d) (click to pivot, drag to
orbit, right-drag to pan, scroll to zoom; **Orbit** / **Pan** on the
toolbar); the toolbar has
**Front**, **Rear** and **Top** (straight at that face, no perspective,
like a photo), **3D** (the perspective three-quarter view), **Fit**,
**Ports** (the [mapped ports](#model-ports), outlined in one neutral
colour - a type has no port state; hovering one names it) and
**Fullscreen**. A device's viewer also has **Pluggables** - **Show**,
**Ghost** or **Hide** the transceivers, cords and plugs in its ports
([Show, ghost or hide](model-packs.md#pluggables-show-ghost-hide)); with
**Ports** on they ghost, so the port colours read through them. A module type's Overview has the same viewer. The type's rack-face
photos stay in their own section below the cards. The viewer lights the
model like a studio product shot - soft shadows, ambient occlusion in port
cages and vents on a capable graphics card, a pack's baked occlusion - see
[How the viewer lights a model](model-packs.md#how-the-viewer-lights-a-model).

The **3D model** card manages it - **Upload** / **Replace** and **Remove**,
then:

| Setting | What it does |
|---|---|
| **Size** | **Fit to size** (the default) scales the model to the device's width, height and depth where they are recorded - its own ([Size](devices.md#size)), else the type's - else to the footprint of the tile it stands on, so a model fills its tile. Give the type a width, height or depth to size it exactly. Scaling is uniform, by the tightest axis, so nothing is squashed. **Own size** draws it at its own size in metres. |
| **Up axis** | **Y up** (glTF's convention) or **Z up** (most CAD exports). |
| **Front** | The model axis its front faces: +Z (glTF's convention), −Z, +X or −X. The room turns that face to the tile's front edge. |

| **Far model** | An optional low-detail copy, drawn instead from about 14 m away. **Upload** / **Replace** / **Remove**; it needs the model first, and goes with it when the model is removed. |
| **Anchors** | What the model's named nodes hold - module bays, ports, status lights - and, on a warning badge, the names that match nothing in the type. See [3D model packs](model-packs.md#names-the-models-carry). |
| **Modules** | A modular model only: the modules the generated images show - **Covers**, or how many bays show a module. **Edit** picks a module type per bay. See [Generated images](model-packs.md#generated-images). |
| **Images** | Where the faces came from: *From pack …* (a [model pack's renders](model-packs.md#rendered-photos)), *Generated* or *Uploaded*. **Generate images** renders the rack-face images, the 3D image, the photo ports and the LED positions from the model. **Pending** while they are missing or were made from an older model. |

Uploading, replacing and removing need **change** on the type; anyone who can
view the type sees the card read-only. Each change lands in the type's
change log.

A model can be **modular**: the chassis names its module bays, and each
[module type](#module-types) has a model of its own. A device then draws
with its installed modules in their bays and covers on its empty ones, and
the ports the models name are its port markers. Saving a model shows what
it names (*7 bays, 53 ports, 54 LEDs*) and what matched nothing. Whole
families come as [3D model packs](model-packs.md).

#### What can be uploaded

The upload dialog takes **.glb**, **.gltf** (self-contained), **.step** /
**.stp**, **.iges** / **.igs**, **.stl** and **.obj**. Everything is
converted in the browser and stored as one **binary glTF (.glb)** - the only
format the server keeps:

- STEP and IGES go through OpenCascade (compiled to WebAssembly, shipped
  with Danbyte and loaded only when a CAD file is picked - nothing is fetched
  from the internet, so it works airgapped). It runs in the background, so a
  large assembly doesn't freeze the page. Part and face colours in the STEP
  file are kept; parts without one are a neutral grey.
- STL and OBJ go through three.js's own readers, in a neutral grey (an OBJ's
  `.mtl` materials aren't carried).
- A `.gltf` that refers to separate `.bin` or texture files is refused -
  upload the `.glb` instead.
- Native CAD files (`.sldprt`, `.ipt`, `.f3d`, …) can't be read: export them
  as STEP or STL first.

Before saving, the dialog shows the converted model with its **triangle
count**, **stored size** and **dimensions**, and lets you set:

- **Units** - mm, cm, m or in. STEP and IGES default to mm; STL and OBJ carry
  no unit, so a part more than 10 units across is taken as mm, a smaller one
  as metres. If the dimensions look a thousand times off, change this.
- **Up axis** - STEP, IGES and STL default to Z up, glTF and OBJ to Y up.

The saved file is always metres and Y up, with parts merged per material so a
400-part assembly draws as a handful of meshes. A model over **300,000
triangles** can't be saved as it is; **Simplify** reduces it to the cap (with
meshoptimizer's simplifier, also shipped with Danbyte).

#### Using models from GrabCAD

GrabCAD models are mostly native CAD files plus STEP, IGES or STL exports.

1. On the model's GrabCAD page, download the **STEP** (`.step` / `.stp`)
   file if there is one, else the **STL**. A native file (SolidWorks,
   Inventor, Fusion) won't load - Danbyte says *Export it from GrabCAD as STEP
   or STL*.
2. Unzip it if it came as a `.zip`, and upload the `.step` or `.stl` on the
   type's **3D model** card.
3. Check the dimensions under the preview. If they are wrong by a factor of
   10, 25.4 or 1000, pick the right **Units**; if the model lies on its side,
   switch the **Up axis**.
4. Save. If it faces the wrong way in the room, set **Front** on the card.

#### Format rules

The server checks every upload, whichever way it arrives:

- the file starts with the binary glTF header (`glTF`), says **version 2**,
  and its declared length equals its size;
- it is at most **25 MB** - set by
  [`DEVICE_MODEL_MAX_BYTES`](../reference/settings.md#device-3d-models-device_model_max_bytes);
- every buffer and image is inside the file (the binary chunk, a buffer view,
  or a `data:` URI). A model can't refer to anything outside itself, so it
  can't make a viewer's browser fetch from elsewhere. The one data-less
  buffer allowed is a meshopt fallback buffer, which `gltfpack -c` writes
  and the room never reads;
- any extension it **requires** is one the room reads without a decoder from
  elsewhere: the `KHR_materials_*` family, `KHR_texture_transform`,
  `KHR_mesh_quantization`, `KHR_lights_punctual`, `EXT_meshopt_compression`,
  `EXT_mesh_gpu_instancing`, `EXT_texture_webp` and `EXT_texture_avif`.
  Draco (`KHR_draco_mesh_compression`) and Basis textures are refused.
  A meshopt-compressed model is decoded by bundled WebAssembly, which the
  page policy allows with `'wasm-unsafe-eval'` ([Hardening →
  Content-Security-Policy](../getting-started/hardening.md#content-security-policy));
- what it declares is no more than a viewer's browser should build. A few
  hundred bytes of glTF can declare gigabytes of geometry, so the server
  refuses a model whose:
    - accessors read past their buffer view, views past their buffer, or a
      buffer is longer than its data;
    - accessors with no buffer view (all zeros, but allocated in full) come to
      over **16 MB**, or all accessors and meshopt-decoded views to over
      **256 MB**;
    - node hierarchy is not a set of trees (a node with two parents, a cycle)
      or is deeper than **256** levels;
    - default scene draws over **1,000,000 triangles**, GPU instances counted;
    - embedded images are over **8192 px** a side;
    - top-level lists (nodes, meshes, accessors, …) have over 100,000 entries.

  The browser checks the same numbers before it parses a model, so one
  stored before these checks shows as a failed model instead of freezing
  the page. Pack models also meet their tighter
  [triangle budgets](model-packs.md).

The file is stored under the media folder but never served from `/media/`:
only through the type's (or device's) `model/` endpoint, to a signed-in user
who may view it, as a download (`model/gltf-binary`, `nosniff`, attachment).

#### API

| Call | Does |
|---|---|
| `GET /api/device-types/{id}/model/` | Downloads the model (view on the type). |
| `POST /api/device-types/{id}/model/` | Sets or replaces it: multipart `file`, optional `fit` (`auto` / `native`), `up` (`y` / `z`), `front` (`+z` / `-z` / `+x` / `-x`). Change on the type. Answers the type, with the scan as `model_scan`. |
| `DELETE /api/device-types/{id}/model/` | Removes it (change on the type). |
| `GET/POST/DELETE /api/device-types/{id}/model-far/` | The far-distance copy, the same way. Needs the model first. |
| `GET/POST /api/device-types/{id}/studio/` | [Generated images](model-packs.md#generated-images): what the renderer needs (view), and storing what it rendered (change). |

The type's `model_3d` is the model's download URL (never a file path), or
null; `model_3d_fit`, `model_3d_up` and `model_3d_front` are plain fields you
can `PATCH`. The spreadsheet export carries the three settings; the file
itself is never imported or exported. Library bundles and the NetBox
library import don't carry models; a library YAML with a `model3d:` block
imports without it, and a [model pack](model-packs.md) brings the files:
installed under **DCIM → Device library**
([installing in the app](model-packs.md#installing-in-the-app)) or with
[`import_model_pack`](model-packs.md#importing-a-pack).

### Jumping to the devices

The **Devices** count on a device type's detail page is a link: it opens the
[Devices](devices.md) table pre-filtered to that type (the Type facet is
seeded from the URL), so you land on exactly those devices - the same
foreign-key linkage used throughout Danbyte to keep related objects one click
apart.

### Share a device type as a bundle {#bundles}

Teaching Danbyte a piece of hardware is real work: stamp the component
templates, draw the [faceplate](#faceplate-builder), place the photo-port
markers on the rear image, find the vendor OID that reports drive health. All of
it is knowledge about the **model** - identical for everyone who owns that box.

A **bundle** is that work in one file. On a device type, **Export ▸ Bundle**
downloads everything that makes the model work:

- the type's own fields - height, width, depth, airflow, cooling method and
  heat output, weight, DIN rails
- every component template (interfaces, console, power, cooling, panel ports,
  bays) - cooling under the keys `cooling_intakes` and `cooling_outflows`, an
  outflow naming its `intake`
- the faceplate layout and the photo-port markers
- the front and rear photos, when you tick **Include photos**
- inventory-item templates (the disk bays a chassis ships with)
- the [custom SNMP sensors](../features/snmp-discovery.md#sensors) bound to it

**Import bundle** on the device-type list reads one back. It **previews first** -
importing a file from elsewhere should never be blind - showing what would be
created, and only then offering to apply it.

Three rules make a bundle safe to accept from anyone:

- **No credentials.** Sensors poll with *your* deployment's own
  [SNMP profile](../features/snmp-discovery.md#snmp-profiles); a bundle
  references nothing secret.
- **Imported sensors are observe-only.** Whatever the file says, they arrive as
  `drift` - they surface differences for review and can never overwrite a status
  you set. Switch one to automatic yourself if you want that.
- **Nothing is overwritten silently.** A device type you already have is skipped
  unless you tick *Update the device type if it already exists* (which needs
  change access, not just add).
- **The same rules as the form.** The type's fields - sizes between 1 and
  5000 mm, a DIN rail on the body, a body size for DIN-rail types, choices,
  the faceplate - and every component template and sensor are checked as the
  API checks them, and on a replace the type's devices on DIN rails and in
  racks must still fit. A file that breaks one is refused whole with the field at fault, and
  nothing of it is saved. The preview checks the type's own fields already.

Ids never travel - manufacturers, an outlet's inlet, a front port's rear port all
move as **names** and are re-resolved locally. Anything that can't be resolved is
reported, never dropped in silence. Photo-port coordinates are normalized 0–1, so
they line up at any resolution of the same photo; if the bundle was built against
an image you don't have, the import says so - upload it on the device type and
the markers land correctly.

#### Photos in a bundle {#bundle-photos}

A type with photos asks on **Export ▸ Bundle** whether to include them; the box
is ticked. The photos travel inside the file as base64, so the far side gets
the same pictures the markers and the [calibration](#photo-ports) were
placed on. Without them a bundle is a small text file you can read and diff.

- **Caps.** 3 MB per photo and 6 MB per bundle, decoded. A stored photo is at
  most 2000 px on its long edge, so most fit; one that doesn't is left out of
  the export with a warning and travels as a reference.
- **Checked by content.** On import each photo must be a JPEG, PNG, GIF or
  WebP when its bytes are read, and match the type the bundle states. A photo
  that fails, or a bundle over a cap, is refused whole with the photo named.
  The preview checks the photos too.
- **Stored as an upload.** Imported photos go through the same path as an
  upload on the device type: downscaled to 2000 px, metadata stripped,
  animation kept. The bundle's photo ports and calibration come along
  unchanged.
- **Replace.** With *Update the device type if it already exists*, a bundle
  that carries a photo replaces that photo; one that doesn't leaves the
  stored photos alone. A replaced photo without photo ports in the bundle
  loses its old calibration, as on an upload.

The format stays version 1. In the file, `images.front` and `images.rear` are
`true` or `false` when the photo is only referenced, or
`{"mime", "filename", "data"}` when it is carried. Bundles from earlier versions import as before,
and an earlier version reads a photo bundle as one that references its photos.

API: `GET /api/device-types/{id}/library-export/?include_photos=1` and
`POST /api/device-types/import-bundle/?dry_run=1&replace=1`. The API leaves
photos out unless asked, so existing scripts get the same file. The import
report lists the photos a bundle carries in `images`.

### Local copies of global types {#local-copies}

With [site separation](../access/site-separation.md#local-vs-global-catalog-entries)
a site's people can't change a global device or module type. They copy it to
their site and change the copy.

**Copy to site** on a global type makes a local copy at one site: its fields,
component templates, tags and documents. Pick the site when you may add
types at several. The copy is named *<type> (<site>)* unless you name it;
a name exists once in the tenant, so the copy and its origin never share
one. Anyone who may add device (or module) types at that site may copy;
reading the global type is enough. A local type, or a copy, is not copied.

- **Files are shared, not duplicated.** The copy names the same 3D model,
  photos and document files as its origin. A file stays on disk while any
  type or document still names it: removing the origin's model, replacing
  it, deleting a document or the origin itself leaves the copy's file in
  place.
- **Copy of.** The copy's page shows *Copy of <origin>*, and its Overview
  lists what it changed from its origin (fields and templates). *Origin
  updated* and the second list show what the origin changed since the copy
  was made. Nothing syncs by itself: a copy follows its origin only when
  someone merges.
- **Pack imports leave copies alone.** A model pack or library import updates
  the global type and lists its copies as *local copies not updated*. See
  [model packs](model-packs.md#importing-a-pack).
- **Local copies** on the origin's Overview lists the copies you can see.

Head office (a change grant without a site limit):

- **Promote to global** makes a copy global. It keeps its link to the
  origin, so imports still update the origin only.
- **Merge back** applies the copy's changes to its origin after a preview. A
  field or template both sides changed differently is a conflict: pick the
  copy's or the origin's value for each. It can then move the copy's
  devices (or modules) to the origin and delete the copy. Merges are in
  the origin's change log as *Merge of <copy>*.

**Moving devices.** *Move to…* on a type's Devices tab (a module type's
header for modules) moves devices or modules between a global type and its
copy, one or many. Components, cables and addresses stay as they are, since
both types have the same templates. The move is refused, with the reasons,
once the two no longer match: a template one has and the other hasn't, or a
different height, width, depth or parent/child role. A copy takes only
devices at its own site. A site editor moves only devices they may change,
and only to types they can see. Moves are in each device's change log as
*Moved from <type> to <type>*.

API, on `/api/device-types/{id}/` and `/api/module-types/{id}/`:

| Call | Does |
|---|---|
| `GET copy-sites/` | The sites you may copy to, with a suggested name. |
| `POST copy/ {site_id, name}` | Makes the copy (201). |
| `GET copies/` | The type's copies you can see. |
| `GET copy-diff/` | `local`, `origin_changes`, `conflicts`, `origin_updated`, `same_shape`. |
| `POST merge/ {choices, dry_run, move, delete_copy}` | Merge back; `choices` maps a conflict key to `local` or `origin`. |
| `GET members/` | The type's devices or modules you can see, with `can_change`. |
| `POST move-devices/`, `POST move-modules/ {to, ids}` | Move; `ids` is a list or `"all"`. |

Device and module types carry `copied_from` (`{id, name}` or null) and
`copied_at`.

## Component templates

A device type owns **component templates** - the ports the hardware ships
with: interfaces, console port(s), power inlets, PDU outlets, and patch-panel
rear/front ports. When you create a device of the type, Danbyte **stamps every
template into a real component** on the device, so a "C9300-48P" arrives with
its 48 interfaces, console port, and two PSU inlets already in place - no
hand-typing ports per device.

Manage them on the device type's **Components** tab, which splits the component
kinds - Interfaces, Console ports, Console server ports, Power ports, Power
outlets, **Cooling intakes**, **Cooling outflows**, Rear ports, Front ports,
**Aux ports**, and **Services** - into
sub-tabs with counts. The open sub-tab is part of the URL
(`?tab=components&sub=power-port`), so you can link someone straight at one
kind, and reload or back/forward without losing your place.

Device bay, module bay, inventory item, antenna and cooling templates have no
**type**; their API endpoints neither take nor return one, and ignore a `type`
sent anyway (before 0.20, adding a device bay template failed with a server
error).

**Aux ports** are the catch-all for connectors the other kinds don't cover: USB
(A/B/C/mini/micro), video outputs (HDMI, VGA, DVI, DisplayPort), SD/microSD
slots, RJ11, audio jacks, grounding lugs, and **RF connectors** (RP-SMA, SMA,
N-type, MMCX, U.FL, QMA, 4.3-10) - so a device type can model *everything* on
its panel, including the coax run from an AP to its external antenna. Template names support
two shorthands: a **`[1-24]` range** creates one template per port in a single
add (`[01-24]` keeps the zero padding; front-port templates take consecutive
rear positions), and a **`{position}` token** resolves to the device's stack member number
when components are stamped (and renames ports when a device changes stack
position) - see [virtual chassis](virtual-chassis.md#position-aware-interface-names).
Tick rows to reveal a bulk bar with **Edit**, **Rename**, **Clone**, and
**Delete**:

- **Rename** - find/replace across the selected templates' names (optional
  regex), with a live before→after preview. Ideal for renumbering a bank of
  ports (`Gi` → `GigabitEthernet`, `1/0/` → `2/0/`). It refuses names that would
  collide, and takes at most 1000 rows at a time, as **Clone** does.
  Photo-port markers, faceplate slots, and the placed ports on
  existing devices follow the rename, exactly as a single rename does - a
  marker left on an old name would otherwise read as a port the type still
  has, and syncing a device would stamp it a second time as a bare
  component.
- **Clone** - duplicate the selected templates, applying a find/replace so the
  copies get new names (e.g. clone `1/0/*` to `2/0/*` for a second line card);
  with no find/replace the copies get a “ copy” suffix. The same bulk bar (and
  actions) works on a real device's Interfaces too.

Notes:

- Materialisation happens on **device create** (and skips any name the device
  already has, so imports that pre-create ports are safe). Existing devices are
  not retro-modified when you edit templates - but each device has a **Sync
  from type** button (see below) to back-fill the changes on demand.
- Power **outlet** templates can reference the power **inlet** template that
  feeds them; front-port templates map onto rear-port template positions - the
  same relationships the concrete components carry.
- **Cooling intake** and **cooling outflow** templates carry a connector,
  diameter and max flow; an outflow template can name the intake template
  that feeds it, as a CDU's do. They have no faceplate marker. See
  [Cooling](../features/cooling.md#cooling-intakes-and-outflows).
- **Service** templates (name · ports per protocol) stamp a **Service** onto each
  new device; tick **Monitor** and those services are watched from the moment
  the device has an IP - fleet-wide service monitoring configured in one place.
  See [service monitoring](../../architecture/service-monitoring.md).

### Sync an existing device to its type

Editing a device type's templates doesn't touch devices that already exist. To
push the changes onto one, open the device and pick **More ▸ Sync from type** (top-
right). It opens a **preview** first - no changes until you
confirm:

- **Add** (safe, always applied on confirm) - components the type defines that
  the device is missing (e.g. interfaces added to the type after the device was
  built). Shown as green chips.
- **Not in type** (amber chips) - components on the device with no matching
  template: hand-added ports, SNMP-discovered interfaces, or components dropped
  from the type. These are **kept by default**.
- Tick **Also remove the components not defined by the type** to delete those
  extras. This is **destructive** - it cascades their cabling and IP
  assignments - so the dialog turns the affected chips red and warns when any
  interface being removed carries IPs. The button becomes a red *Sync & remove
  extras*.
- Interfaces of an installed [module](#module-types) belong to the module, not
  the type: they are never listed as extras and never removed by a sync.

Faceplate slots and photo markers count as expectations too: a port drawn on
the layout that no template defines still shows under **Add**, and confirming
stamps it as a bare component (type "other") for you to refine - so a marked
port never points at nothing after a sync. Front-port markers are the one
exception (they need a rear-port mapping a marker can't express) and are left
as ghosts on the render.

Sync is name-based (it never renames or retypes existing components) and needs
`device.change`.

### Antennas {#antennas}

Antennas are pure L1 on a lot of APs, and this is where they document. Two
situations, two shapes:

- **Integrated antennas** (most indoor APs) are **components** on the device -
  how many, what kind, what gain. Nothing to cable. Add **antenna templates**
  to the device type and every AP built from it carries its elements; or add
  them per device on the **Hardware** tab.
- **External antennas** - a sector on a mast, a dish on a wall - are their own
  small **device**: give it a device type whose antenna component describes the
  radiating element and whose **aux port** carries an RF connector type. The
  coax run AP → antenna is then an ordinary cable between two RF aux ports,
  with placement, faceplates and tracing for free. Create an "Antenna" device
  role for them with the quick-add on the device form if you want one - roles
  stay yours to define.

An antenna records its **type** (omni, directional, sector, patch, yagi,
parabolic, internal), **gain** (numeric dBi), **bands** (a picked list -
2.4/5/6/60 GHz, sub-1 GHz, cellular; multi-band is simply several), **polarization**,
**connector**, and a **direct mount** flag for elements screwed straight onto
the device's connector with no cable run - so they don't fall between
"integrated" and "external". Gain and bands are structured on purpose: a future
coverage view can consume them without a re-model.

Antennas are never cable endpoints themselves - the aux port is the cable end -
but photo markers can place them on a device image like hardware parts.

### Sync the whole fleet at once {#sync-all-devices}

When a template change affects every device of a model, **Sync devices** on the
*device type* page does the same job across the fleet instead of one device at
a time. It appears once the type has devices and needs `device.change`.

It previews first, like the per-device flow: how many devices would change, and
a per-device count of what would be added or is extra. **Also remove components
this type no longer defines** is the same destructive option, and the dialog
names how many of those extras carry IP addresses before you tick it.

Pressing **Sync** shows a confirmation naming how many devices are about to
change - and, when removal is ticked, that components and their cabling are
about to be deleted and cannot be recovered. Confirming queues a background
run - a type with hundreds of devices is not
something to hold a browser request open for - and the dialog follows its
progress. When it finishes it reports how many devices changed, how many were
**skipped** (your grants don't cover them), and any that failed.

!!! note "Permissions are re-checked per device"
    Being allowed to sync the type is not the same as being allowed to change
    every device built from it - a site-scoped grant may cover some and not
    others. The job re-checks each device as it goes and skips the ones you
    can't change, rather than trusting the check made when you pressed the
    button.
- Per the zero-pre-filled-data rule, no templates ship - but the type/connector
  dropdowns follow the standard taxonomies, so imported
  device-type definitions carry over.

### Faceplate builder

Every device draws its **front panel** at true physical scale - connector
cages are sized from the real form-factor dimensions (an SFP28 cage renders
narrower than the QSFP28 beside it; an RJ45 jack is taller than both), laid
out on an EIA-310-proportioned 1U bar. With no configuration, Danbyte lays the
panel out **automatically**: ports group by slot, split where the media type
changes, fill two rows belly-to-belly (odd on top), and bank in twelves - the
way real 1U hardware is built.

When the automatic layout isn't how *your* hardware looks, open the device
type's **Faceplate** tab and build it yourself. The canvas **is** the panel -
the same true-scale drawing devices render, with every cage draggable:

- Toggle between the **Front** and **Rear** sides - each is its own layout,
  and a port lives on exactly one of them.
- **Drag templates** from the palette (all eight component kinds - interfaces,
  console, power, aux, panel ports) onto the panel; reorder by dragging,
  drop onto the dashed **+** zone to start a new group, double-click a cage to
  remove it.
- **Drag a module bay** from the palette to drop a **placeholder** where the
  bay physically sits. On a device, the installed module's faceplate composes
  **into that spot** (`{module}` resolves to the bay position); an empty bay
  shows a labelled placeholder cage. A bay you don't place still appends its
  module at the end, as before - so old layouts keep working.
- **Click a group** to edit its **label**, **rows** (1–4), and **banking**
  (visual gaps every N ports) in the toolbar, or add **blank** cages and
  silk-screen **label** text.
- On a **multi-U** device the panel splits into one lane per rack unit; the
  toolbar's **U** control picks a group's unit. Set **U tall** to have a group
  span several units - the lanes it covers merge into one taller canvas (no
  separate **+** zone), handy for devices whose ports don't line up on U
  boundaries.
- **Save** stores the layout on the device type - every device of the type
  (including each member of a [virtual chassis](virtual-chassis.md); `{position}`
  names resolve per member) renders it, and devices with a rear side get a
  **Front / Rear** toggle on their panel. **Reset to auto** deletes it.

Templates renamed or deleted after a layout was saved render as dashed
**ghost** cages, and the tab counts them so you can tidy up. Interfaces the
layout doesn't place are appended automatically - nothing silently disappears.

### Photo ports (anchoring ports on a real image) {#photo-ports}

When a device type has a front and/or rear **[image](#rack-face-images)**, a
**Photo ports** tab appears. Instead of the schematic cage layout, you place
port markers **directly on the photo** - drag an interface (or console / power
/ panel port) template from the palette onto the image, then position it
precisely: drag it, grab the corner handle to resize, nudge with the **arrow
keys** (Shift = coarser), or type exact **X / Y / W / H** percentages. A
**fine-grid snap** keeps rows aligned. Coordinates are stored normalized
(0–1), so they scale to any render size. Markers reference their template by
name, and renaming a template follows into them (and into custom faceplate
slots) automatically - a placed port never orphans on rename. On the device
side each port carries a frozen **marker identity** (stamped from the template
at creation), so renaming a device's own port - `Port 1` → `X1-P1` - keeps its
placed marker resolving too; hovers then show the real name.

A **special device** can override the type's layout entirely: the device page
grows a **Photo ports** tab (when the type has an image) whose palette lists
that device's real components and whose Save writes a device-only layout -
**Reset to type layout** returns to inheritance.

**Bulk place** lays a whole run at once: pick the kind and a from/to port
range, set rows, numbering direction and optional bank gaps, then anchor the
grid - type the corner percentages or click **Set first/last port on photo**.
Amber ghosts preview every marker live before you commit. The range spans
*all* ports of the kind, so an already-placed run can be re-laid too: opening
Bulk place on a fully placed side seeds the grid from where the run sits now,
and the header counts how many markers a placement would overwrite.

What the **port hover card** shows is configurable deployment-wide under
[**Settings → Devices & maps → Devices → Port pop-up**](../reference/app-settings.md#devices-port-popup): an ordered field list (name, type, state,
far end, VLAN, live SNMP facts, IPs, description, MAC, MTU, LAG, tags -
defaults to the first seven). **Far end** names the device and port at the
other end of the port's cable (`→ sw-2:Gi1/0/1`); on a rack's elevation it
shows only when that device is one you can view. A field with no value on
that port simply doesn't render, so a rich list costs nothing on sparse
interfaces. The same list applies to the schematic and the photo faceplate
alike, on the device page and on the
[rack's elevation](racks.md#live-ports-on-the-elevation). A list an admin
saved before Far end existed keeps its own fields; add Far end to it there.

Once a type has an image **and** at least one placed marker, its devices show
the **photo faceplate** in place of the schematic one - each marker matched to
the device's real interface by name (so it carries the same state colour, live
SNMP dot, hover card and link), and the markers also render **on the device's
face in the [3D room view](../features/floor-plans/3d.md)**.
**Hover.** A photo port's hover card shows the same rows as the drawn
faceplate's - name and printed label, type, state, far end, VLAN (native /
trunk), live SNMP state, IPs - in the order set under [**Settings → Devices & maps → Devices → Port pop-up**](../reference/app-settings.md#devices-port-popup). A power, console, aux or panel-port marker shows its kind and
type, whether it is cabled, and - when that list includes Far end - what its
cable reaches.

**Size.** By default the photo draws at its upload size (its own pixels,
never wider than the pane). Tick **Use this size everywhere** in the editor
and its **Fit** / **−** / **+** zoom is saved with the layout for that side:
Fit keeps the photo inside the pane, a percentage draws it at that fraction of
its natural pixels - and the device page's photo panel follows. The topology
Diagram draws photos at rack width unless the device, its type or its role
sets **Topology photo size** to *Own size*; then it uses this saved size, else
the upload size (see [Photo nodes](../features/topology/diagram.md#photo-nodes)).

**Calibration.** A photo can also say how big it really is: two guides at
known points across it - its edges, or any two features a known distance
apart - with the real distance between them, and where the DIN rail runs
across it. That gives the photo's true width in millimetres, which
[cabinet](cabinets.md) drawings and the Diagram's *Own size* draw it at.
**Calibrate** in the photo editor shows the two guides (on the photo's edges
to start) and the dashed rail line: drag them, or nudge the focused one with
the arrow keys (Shift for bigger steps), and type the **Distance (mm)**
between the guides - the type's width to start. The rail band is drawn at
the true height of the type's first DIN profile, and the editor reads out the
photo's size (*Photo 60.0 × 146.5 mm*). **Clear calibration** removes it;
zooming while calibrating only magnifies. A device can carry a calibration of
its own - its photo editor shows the type's, marked *From type*, until the
device changes it; without one it uses its type's.
Replacing or clearing a photo drops that side's calibration; resizing it keeps
it. In the API it is `image_ports.view.<side>.cal = {left, right, span_mm,
rail}`: the guides as fractions of the photo's width, the distance between
them in mm, and the rail's centreline as a fraction of the photo's height (or
null). A device's own `image_ports` is checked the same way as its type's.

Types without photo ports keep using the schematic faceplate builder above.

The palette also offers the type's **[inventory-item](#inventory-items)
templates** under *Hardware* - place disk bays, PSUs and other parts on the
photo the same way. Hardware markers resolve to the device's real parts by
name and are coloured by the **part's status** (a *Failed* disk reads red on
the faceplate and in 3D); hovering shows the part's media, capacity, speed,
status and serial. The status can be set right there - see
[part status](device-panel.md#part-status). Hardware markers never join the
cable-connect flow.

**[Module bay](#module-types) templates** are placeable too, under *Module bays
(line cards)* - mark where a chassis's card slots physically are. Because a
slot is a broad rectangle rather than a connector-sized sliver, a dropped bay
marker starts at **20 % × 45 %** instead of the port default; resize it from
there like any other marker.

A bay marker answers one question - **is this slot free?** - so it is drawn as
occupancy, not speed and not health: a bay with a module seated in it is
**filled**, an empty one is the same faint outline an idle port wears. Hovering
(2D) or clicking (3D) names the installed module type and its serial, or reads
**Empty**. On a device *type* there is no device yet, so every bay draws as
empty - that is the honest answer, not an error. The key under the panel lists
only the occupancies actually on screen, and only when the panel carries bay
markers at all. Bays are informational here too; install and remove modules on
the device's **Hardware** tab.

Note the split with the schematic [faceplate builder](#faceplate-builder),
which stays port-only: there a bay is a **group placeholder** whose installed
module's own faceplate gets composed in, while the photo builder marks the
slot's real position on the artwork.

### Mapping ports on a 3D model {#model-ports}

A type with a [3D model](#3d-models) can carry its ports on the model the
way [photo ports](#photo-ports) carry them on a photo. The
[3D room](../features/floor-plans/3d.md#port-markers-on-3d-models) then draws
each mapped port on the model, coloured by its state, and cables end at the
port instead of the middle of the box.

**Map ports** on the type's **3D model** card opens the editor: the model
large on the left, the type's interface, front/rear port, console and power
templates on the right, grouped by kind, with a search box and a mapped
count per kind.

- **Place a port.** Pick it in the list and click the model. The marker
  lands where you clicked, facing out of the surface there, and the next
  unmapped port is picked, so a run of ports is one click each. **Next
  unmapped** (or **Enter**) skips ahead.
- **Move or clear.** Drag a marker over the surface to move it. Pick a port
  and press **Backspace** (or **Clear**) to take its marker off.
- **Row.** Switch to **Row**, place the row's first port, then its last
  (Gi1/0/1, then Gi1/0/24): the ports between fill in evenly, each dropped
  onto the surface. **2 rows** lays the common switch layout - odd ports on
  the first port's row, even ports on the last's, one column per pair; **1
  row** spaces them on the line between the two.
- **Copy from photo ports.** Starts from the type's photo ports: the front
  photo's markers project onto the model's front, the rear photo's onto its
  back, each dropped onto the surface, ready to adjust. Ports already mapped
  stay where they are.
- **Move the camera** as in every
  [3D view](../features/floor-plans/3d.md#navigate-3d); a click that places a
  port also pivots there. **Orbit** / **Pan** on the editor's bar sets what
  a drag off a marker does.
- **Undo / redo** (Ctrl+Z / Ctrl+Shift+Z) work inside the dialog. Nothing is
  written until **Save**, which sends the whole mapping in one request. If
  someone saved a mapping since you opened the editor, Save is refused and
  says so rather than overwrite it.

A port is stored at its spot in the model's upright bounding box - after the
**Up axis** and **Front** that stand it in the room - as fractions 0..1 of
each side, with the outward direction of the surface there. That survives
the room fitting the model to any size. Changing the model's **Up axis** or
**Front** turns its mapping with it, so each port stays on the same spot.

**Replacing the model** clears its mapping, since the ports were placed on
the old shape. When the new model has the old one's proportions (within 5%
on each side), the upload dialog offers **Keep port mappings**, ticked.
Removing the model clears the mapping too.

Markers name templates by kind and name, as photo ports do, so a device's
ports match by name, case and spacing tolerant, with `{position}` rendered
for a stack member. A device that draws its type's model uses its type's
mapping; **Map ports** on the device's own card saves a mapping for that
device only (starting from a copy of the type's, listing the device's real
components), and **Use type's ports** goes back to the type's. A device with
its own model has its own mapping or none.

Mapping needs **change** on the type (or the device); anyone who can view it
sees the mapped count. Each save lands in the change log. The mapping is the
`model_ports` field - `{bounds, ports: [{kind, name, p, n}]}`, `p` the 0..1
spot, `n` the unit normal, `bounds` the upright size it was made on - and the
spreadsheet export carries it as a JSON column, checked on import like any
other field.

| Call | Does |
|---|---|
| `GET /api/device-types/{id}/model-ports/` | The mapping and its `version` (view on the type). |
| `PUT /api/device-types/{id}/model-ports/` | `{version, model_ports}` replaces the whole mapping; `null` clears it. A stale `version` answers 409. Change on the type. |
| `GET /api/devices/{id}/model-ports/` | The device's own mapping, its `version`, and the `effective` one it draws with its `source` (`own` / `type`). |
| `PUT /api/devices/{id}/model-ports/` | Saves the device's own mapping; `null` inherits the type's again. |

A model upload takes `keep_ports=1` with `ports_bounds` (the new model's
upright size, JSON `[w, h, d]`) to keep the mapping; the server keeps it only
when the proportions match. Each device's `face-ports/` answer lists the
mapped ports under `model`, resolved to the device's real components like
photo markers, with their `p` and `n` and an interface's untagged VLAN.
Ports a model's anchors place may also carry their opening's exact size
([port sizes](model-packs.md#port-sizes)): `s` (`[w, h]`) and `r` (corner
radius) as shares of the upright box's longest edge, and `u`, the
opening's width axis - in the `effective` mapping and in `face-ports/`.

## Device bays (chassis nesting)

A **parent** chassis (blade enclosure, FEX parent) declares **device bays**
on its type (Components → Device bays) and sets **Subdevice role: parent**;
blade/child models set **child** (usually 0U). Devices of the parent type get
concrete bays stamped, and the device page's **Hardware** tab shows a **Device
bays** table - *Install…* puts a whole child device in a bay (it keeps its
own ports, IPs and lifecycle; the bay records where it physically lives).
Unlike [modules](#module-types), a bay's occupant is an independent device.

Types can also tick **Exclude from utilisation** (blanking panels, cable
management): they render in elevations but don't count toward the rack's
used-units number.

## Inventory items

**Inventory items** are serial-tracked physical parts that aren't cabled
components - disks, CPUs, RAM, PSUs, fans, discrete SFPs. Templates on the
device type (Components → Inventory) stamp onto new devices; on the device
page's **Hardware** tab you can add/edit parts with manufacturer, part ID,
serial and asset tag, and nest them one level (a fan tray containing fans).
Roles are just [tags](../features/tags-and-custom-fields.md) - no pre-filled
role catalog, per the zero-data rule.

Each part also carries its **hardware identity and health**:

- **Kind** - what the part is: Disk, CPU, RAM, PSU, Fan, GPU, Controller,
  Transceiver, or Other (the default for pre-existing parts).
- **The form follows the kind.** A disk offers media, speed and capacity; RAM
  offers speed (DDR grade / MT/s) and size; a CPU offers its clock and nothing
  about capacity; a fan its RPM; a PSU none of the three. Every kind used to
  wear the disk outfit - a CPU offering "7200 RPM" and a capacity in GB.
  Fields a kind doesn't show keep their stored value, so editing a
  BMC-synced part never wipes facts Redfish wrote.
- **Slot** - where the part sits: *Socket 1*, *DIMM A1*, *Bay 3*, *PSU 2*.
  Optional, free text, shown as its own column and on the hardware sheet.
- **Cores** (CPUs) - so the Hardware tab and the hardware sheet can add the
  box up: total cores across sockets, total memory, total storage, each with
  the count, size, clock or grade most parts share underneath.
- **Add another** on the Add part dialog saves the part and keeps the dialog
  open with the next name and slot in the sequence (CPU1 → CPU2, DIMM A1 →
  DIMM A2) and the serial and asset tag cleared.
- **Media** (disks) - NVMe, SSD (SATA/SAS), HDD, or Tape.
- **Capacity** with a unit picker (KB → PB; stored in bytes, so it's
  backwards- and future-proof).
- **Speed** - a dropdown of the common industry values for the part in front of
  you: spindle rates for an HDD (5400/7200/10K/15K RPM), the bus for flash
  (SATA 6Gb/s, SAS 12/24Gb/s, PCIe 3.0–5.0 x4), memory grades for RAM
  (DDR4-3200, DDR5-5600), LTO generations for tape. The field stays free text,
  so any vendor's wording still fits - the list is there to keep eight disks
  from being recorded eight different ways.
- **Status** - the part's lifecycle/health from the shared
  [status catalog](../features/catalogs-and-settings.md): every tenant gets
  **Active / Planned / Failed / Spare** for inventory items (extensible like
  any other status). Marking a disk *Failed* colours it red wherever the part
  is shown.

Templates carry kind/media/capacity/speed too, so a device type modelled with
eight `Bay {position}` NVMe templates stamps ready-described disks onto every
new device.

### Bulk-editing parts

On the device's **Hardware** tab, tick the checkbox on one or more parts (the
header checkbox selects all) - a bulk bar floats up:

- **Edit** opens a *keep/set* dialog: anything left on **Keep current** is
  untouched; set **Status** (mark eight disks *Failed* in one go), **Kind**,
  **Media**, **Capacity** (value + KB…PB unit), **Speed**, **Part ID**,
  **Description**, or add/remove **tags** - applied to every selected part.
- **Rename** does find/replace across the selected names (regex optional),
  with a live preview.
- **Clone** duplicates the selected parts under new names.
- **Delete** removes them after a confirmation.

The same bulk bar (and the same keyboard-free flow) is used on the interface
and port tables, so one habit covers every component list.

## Module types

A **module type** is a pluggable hardware model - a line card, uplink module,
or PSU sled (e.g. a Cisco `C9300-NM-8X`). It lives under **DCIM → Catalog →
Module types** and carries its own **interface templates**, whose names may use the
**`{module}` token**: when a module is installed into a device's bay, the
token resolves to the bay's *position* (`TenGigabitEthernet1/{module}/1` in
bay position 1 → `…1/1/1`), and the [`{position}` stack
token](virtual-chassis.md#position-aware-interface-names) still applies after.
The `[1-24]` range shorthand works here too: `A[1-24]` or
`TenGigabitEthernet1/{module}/[1-8]` adds one template per port in a single
add, from the dialog or the API. A range written with curly braces
(`{1-24}`) is refused rather than stored literally. A module type records its
own **cooling** method (`cooling_method`) too; it is a fact about the module
and does not change its host device's.

A module type can also carry **power port templates** - a PSU's inlet - in
the **Power port templates** table under its interface templates (API
`/api/module-power-port-templates/?module_type=<id>`: `name`, `type`,
`maximum_draw`, `allocated_draw`, `description`). Names take `{module}`,
`{position}` and `[1-2]` ranges as interface templates do, so a PSU type
with `PSU{module}` gives the device `PSU0` in bay position 0 and `PSU1` in
position 1. The resulting power port is a normal device power port: cable it
to a PDU's power outlet like any other, and it counts towards the rack's
power. RBAC object type: **Module power port templates**
(`modulepowerporttemplate`).

A module type can carry **rear and front port templates** as well - the
ports of a patch-panel insert. See [Patch panels with
inserts](#patch-panels-with-inserts).

With [enhanced site separation](../access/site-separation.md#local-vs-global-catalog-entries)
on, a module type is **Global** or **Local - \<site\>** like a device type
(`owning_site` in the API, the **Scope** column and the badge on its page).
A site-limited user sees global module types and their own sites' local
ones, and changes only their own local ones - the type, its 3D model and its
templates, whose locality is the module type's. What they create, or import
from YAML, is local to their site, and a module can't be installed from
another site's local type. A tenant-wide editor promotes a local module type
with **Promote to global** (`POST /api/module-types/{id}/promote/`) or
re-homes one (`POST /api/module-types/{id}/assign-site/ {site_id}`). With
separation off, module types stay tenant-wide.

The workflow:

1. Give a device type **module bay** templates (Components → Module bays) -
   each bay names the slot and sets its position, and optionally its
   **label**: what the hardware prints on the slot (a drive bay's `00`). The
   label is copied to each device's bay, read from a library or pack YAML's
   `label`, and printed on an installed module's 3D model
   ([Bay labels](model-packs.md#bay-labels)). Optionally pick a **Default
   module** on a bay template: a module of that type is pre-installed when the
   bay is stamped onto a new device, and seated into an empty matching bay when
   you **sync from type** on an existing device (see below). List the bay's
   [suggested modules](#suggested-modules) to have the install picker offer
   them first.
2. Devices of the type get concrete bays stamped at creation, with any default
   modules already seated.
3. On the device page's **Hardware** tab, **Install…** a module type into an
   empty bay - its interfaces and power ports appear on the device (and its
   faceplate) instantly. **Remove** takes exactly those away again, and asks
   where the module goes: to stock, kept on the device as a part, out as
   scrap or RMA, or deleted. **Install…** can also take a module **From
   stock**. See [Inventory & stock](stock.md).

A module **owns** the interfaces, power ports, rear and front ports it
creates (`module_id` on each in the API; null for the device's own ports).
Ownership survives renaming the component, and decides what goes when the
module does. Power ports, rear and front ports follow every rule below
exactly as interfaces do:

- **Install** refuses a module whose component names the device already
  uses - its own ports or another module's - unless you
  [adopt them](#adopting-existing-components). The refusal names them and
  says which can be adopted.
- **Remove** deletes the module's own interfaces and power ports and nothing
  else - whether the module itself goes to [stock](stock.md#removing-a-part)
  with its serial or is deleted - with the usual delete rules: a cable left with no port on that end
  is removed (see [Cabling](cabling.md)) and IP addresses stay, unassigned.
- **Deleting a module bay** removes its module the same way, as does deleting
  the device.
- **Moving a module to another bay, or changing its type**, keeps the
  interfaces that still correspond and renames them in place, so cables, IP
  addresses, VLANs, LAG membership, MACs, tags, custom fields, descriptions
  and the journal stay with them. Only ports the new type lacks are removed
  and only its new ports are created. See [Re-stamping a
  module](#re-stamping-a-module).
- **Moving a module to another device** removes its interfaces and creates
  them again on the new device.
- **Copies are your own**: a bulk-cloned interface (a sub-interface made from
  a module port, say) has no module and survives removing the module.
  Imports cannot set or clear an interface's module either.
- A **default module** whose interface names clash with the device's is not
  seated.

### Patch panels with inserts

A modular patch panel is a panel with empty slots that take inserts - LC or
MPO cassettes, copper modules, or single keystone jacks. Model it as:

- A **device type** for the panel itself, with one **module bay** template
  per slot. The bay's **position** is what the insert's port names number
  from: `1`, `2`, `3` for a three-slot panel.
- A **module type** per insert, carrying **rear port templates** (the trunk
  side: `type`, `positions`, `is_splitter`) and **front port templates**
  (the jacks: `type`, the rear port template, `rear_port_position`,
  `positions`), with `description` on both. A front port maps onto a rear
  port of the **same** module type, and its positions must fit that rear
  port and not overlap a sibling, as on device types.

Installing an insert into a bay stamps its rear ports first, then its front
ports, each on the rear port its own module stamped. They are ordinary
device rear and front ports: they show on the panel's **Front ports** and
**Rear ports** tabs, cable and trace like any other, and carry the
module's `module_id`. Removing, moving or replacing the insert follows the
rules above: a bay move renames them in place and keeps their cables;
removing it deletes them, and a cable left with no port on that end goes.

The naming convention Danbyte uses (and its pack follows): front port
`{module}-N`, and the rear port behind it `{module}-N-R` when each jack has
its own, or one `{module}-MPO` (or `{module}-R`) for a cassette's trunk. A
six-port LC insert in bay 2 gives the panel front ports `2-1` … `2-6` on
rear ports `2-1-R` … `2-6-R`; an MPO-12 cassette in bay 1 gives `1-1` …
`1-12` on positions 1-12 of `1-MPO`.

A **keystone panel** is the same with one-port inserts: a device type with
one bay per keystone hole (position `1` … `24`), and a module type per
keystone kind (Cat6 coupler, LC duplex, HDMI…) with one front port `{module}`
on one rear port `{module}-R`. Snapping a Cat6 keystone into hole 7 gives
the panel front port `7` on rear port `7-R`.

The module type page lists **Rear port templates** and **Front port
templates** under its power ports, with the same columns and dialog as a
device type's (`[1-6]` ranges take consecutive rear positions). API:
`/api/module-rear-port-templates/?module_type=<id>` and
`/api/module-front-port-templates/?module_type=<id>` (`rear_port_template_id`
must name a rear port template of the same module type in the current
tenant). RBAC object types: **Module rear port templates**
(`modulerearporttemplate`) and **Module front port templates**
(`modulefrontporttemplate`); site roles read them as part of the module
catalog.

The NetBox device-type library's module-type YAML and [model
packs](model-packs.md) read `rear-ports` and `front-ports` on a module type,
with a front port's rear port either on the port (`rear_port`,
`rear_port_position`) or in the top-level `port-mappings`:

```yaml
manufacturer: Generic
model: LC-6 insert
rear-ports:
  - name: "{module}-1-R"
    type: lc
  # … {module}-2-R to {module}-6-R
front-ports:
  - name: "{module}-1"
    type: lc
    rear_port: "{module}-1-R"
    rear_port_position: 1
  # … {module}-2 to {module}-6
---
manufacturer: Generic
model: MPO-12 cassette
rear-ports:
  - name: "{module}-MPO"
    type: mpo
    positions: 12
front-ports:
  - name: "{module}-1"
    type: lc
  # … {module}-2 to {module}-12
port-mappings:
  - front_port: "{module}-1"
    rear_port: "{module}-MPO"
    rear_port_position: 1
  # … one mapping per front port
```

A front port that names no rear port, or one the module type lacks, is left
out with a note.

### Adopting existing components

A device type sometimes models a module's ports as fixed ones - a C9300
type with the `TenGigabitEthernet1/1/1-8` uplinks a C9300-NM-8X brings, or
PSU inlets a PSU module also carries. Installing the module then clashes.
When the install or replace dialog reports the clash, it offers **Adopt
existing components**: tick it and save again, and each clashing interface
or power port is handed to the module instead of a new one being created.
It is the same row, so its cables, IP addresses, MACs, VLANs, tags, custom
fields, description and journal stay; one with no media type, or type
`Other`, takes the template's.

Only a component without a module and of the template's media type (or
with no type or `Other` on either side) is adoptable. `Other` counts as no
type because the device library gives a chassis's module uplinks and PSU
inlets that type as placeholders. If any clashing component is
another module's or of another type, nothing is adopted and the install is
refused. In the API, send `"adopt_components": true` with
`POST /api/modules/` or the `PATCH` that replaces the type; a refused
install's error carries `adoptable` with the names an adopting install
would take over. The response lists what was taken over in `adopted` (on a
replace, `interfaces.adopted`). Each adoption is a change-log update on the
component.

An adopted component belongs to the module from then on: removing the
module removes it, and sync-from-type creates the device type's port again.

Modules installed before 0.17.2 had no recorded owner. The upgrade marks an
existing interface as the module's only when that is unambiguous: its name is
one the module's templates render to, no other module on the device renders
it, the device type does not define it (as a template or a faceplate or photo
marker), and it was created no earlier than the module. Anything else stays
the device's own - it survives removing the module, and you delete it by hand
if it was the module's.

A port under its short name counts as the same port: `Te1/1/1` is adopted and
takes the module's spelling, `TenGigabitEthernet1/1/1`.

An empty bay may say **Suggested**: a module that fits the bay has all the ports
in that slot and no others. **Install** beside it installs that one and adopts
the ports; **Other…** opens the dialog. Power supplies and fans are never
suggested this way. In the API it is `suggested_type` on
`/api/module-bays/?device=<id>`.

### A module type's 3D model {#module-3d-model}

A module type can carry a **3D model** of its own, on the **3D model** card
of its Overview (with the viewer above it): **Upload** / **Replace** /
**Remove**, and an optional **Far model**. Its origin is the module's mount
point, so a device whose chassis model names the bay (`bay:<bay name>`)
draws the module there - in the 3D room and in the device's 3D viewer. Ports
the module's model names keep the `{module}` token and resolve to the bay's
position. See [3D model packs](model-packs.md). Reading needs **view** on
the module type, changing it **change**.

### Re-stamping a module

Each module interface, power port, rear and front port remembers the
template it was stamped from. On a bay move or type change (`PATCH
/api/modules/<id>/` with `module_bay_id` or `module_type_id`), every one is
matched to its successor (interfaces against interface templates, power
ports against power port templates, and so on):

- **Same type, new bay**: each template continues as itself. The interface
  is renamed to the template's new rendering (`Te1/1/1` → `Te1/2/1`).
- **Different type**: templates with the same name pattern pair first
  (`Te1/{module}/1` in both types), then the rest pair by position in
  template order where the media type matches. A paired interface takes
  the new type's media type.
- An interface you renamed keeps your name. One whose template can no
  longer be traced (renamed before 0.18, or its template deleted) is left
  as it is.

Removing an interface that carries a **cable or an IP address**, or a power,
rear or front port that carries a cable, needs `"confirm_remove": true` in
the request. Without it the change is refused
with a `confirm_remove` error naming those interfaces, and nothing changes.
With it, the usual interface delete rules apply. A name clash with a
component the module does not own refuses the change unless
`adopt_components` takes it over (see [Adopting existing
components](#adopting-existing-components)). Either way the module stays
as it was.

The response carries what happened under `interfaces`: `kept`, `renamed`
(`{"from", "to"}`), `created` and `removed` for the interfaces, the same
four under `interfaces.power_ports`, `interfaces.rear_ports` and
`interfaces.front_ports`, and `interfaces.adopted`. A kept front port
follows its successor's rear port; one whose rear port the change removes
is removed and made again on the new one.

A **default module** only decides what's *pre-seated* - it never locks a bay.
Sync-from-type fills empty matching bays with the default but **never
overwrites** a module you installed (or deliberately left out until the next
sync), so hand-placed hardware is safe.

### Suggested modules

A module bay template may list **Suggested modules**: the part numbers of
the module types that fit it, for a C9300's `PS-A` the three PSUs
`PWR-C1-350WAC-P, PWR-C1-715WAC-P, PWR-C1-1100WAC-P`. Set them in the bay
template's dialog, comma-separated (`suggested_modules` in the API, a list),
or from a YAML or [model pack](model-packs.md#suggested-modules) import.

- **Install picker.** Installing or replacing a module in the bay, from the
  Hardware tab, a photo face, the 3D viewer or the 3D room, lists the
  tenant's module types with those part numbers under **Suggested**, then
  every other type under **All module types**. Part numbers compare ignoring
  case. A bay with no suggestions (or none the tenant has) lists the
  chassis manufacturer's module types first, as before.
- **Devices.** A device's bay reads the list through its type's template
  (`suggested_modules` on `/api/module-bays/`, read-only), so a change on
  the type reaches every device of it at once, built before the change or
  after. A stack member's `Uplink {position}` template is its `Uplink 2`.
- **Not a rule.** Any module type can still be installed. One outside a
  non-empty list installs with a warning: the `POST /api/modules/` (and a
  `PATCH` changing the type or bay) response carries it under `warnings`,
  shown as a toast.

Module types have their own **Faceplate** tab - the same drag-and-drop
builder device types get, with the module's interface templates as the
palette. When a module with a saved faceplate is installed in a device, its
layout is **composed into the device's render** - at the bay's placeholder if
the device type's layout places that bay, otherwise appended (`{module}` in
slot names resolves to the bay position, so the cages light up with the real
interfaces' state). Editing a module type's faceplate refreshes every device
that has one of its modules installed.

A module type has a **Documents** tab too, after Faceplate: data sheets,
install guides and links attached to the model, as on a device type (see
[Documents](../features/documents.md)). A [model pack](model-packs.md#meta)
adds its `meta.links` there. RBAC: view on the module type to see them,
plus the document grant to add or change them.

Module-type YAMLs from the devicetype-library import through the same
**Import from library** dialog - they're auto-detected (no `u_height`), so
you can paste `module-types/...` links right next to device types. The Module
types page opens it too, from its own **Import from library**; a `/tree/` link to
`module-types/<Manufacturer>` imports that manufacturer's module types in the
background.

## Device roles

A **role** classifies what a device *does* - access switch, distribution, core,
firewall, load balancer. Roles carry a color so devices group visually in lists,
and an optional **icon** shown in the role's badge - in the device and role
lists, on the role's page and on maps. On a floor plan the role's icon is the
fallback for a device whose type and own record name none (see
[Icons when zoomed out](../features/floor-plans/equipment.md#icon-tiles)).
Roles also accept [custom fields](../features/tags-and-custom-fields.md) (target
**Device roles**) - for example a service tier or an escalation team.

With [enhanced site separation](../access/site-separation.md#local-vs-global-catalog-entries)
on, a role is **Global** or **Local - \<site\>** (`owning_site` in the API,
the **Scope** column and the badge on its page). A site editor sees global
roles and their own site's, creates local ones (their site is preselected
in the form), and changes only their own. A global role they can't change
offers **Make a local copy** instead. Head office promotes a local one with
**Promote to global** or re-homes it (`POST …/{id}/promote/`,
`POST …/{id}/assign-site/ {site_id}`). With separation off, roles
stay tenant-wide.

## Platforms

A **platform** is the operating system / NOS a device or virtual machine
runs - IOS-XE, JunOS, PAN-OS, Cumulus. Platforms are handy for filtering and
for configuration rendering.

A platform also carries a **Target version** and a **Version pattern** - the
regular expression that reads the running version out of SNMP `sysDescr`
and Oxidized configurations for devices and VMs on it; see [Software
target](../features/lifecycle.md#software-target) and [Version
pattern](../features/lifecycle.md#version-pattern). Its **License** is
the OS's SPDX licence expression (`license` in the API and import), reported
by the [SBOM](../features/sbom.md). Its **Package URL** and **CPE**
(`purl_template`, `cpe_template`) are templates for the OS component's
`purl` and `cpe`, filled in with the host's software version; see [Package
URLs and CPEs](../features/sbom.md#package-urls-and-cpes).

A platform's page has a **Devices** tab and a **Virtual machines** tab, each
listing what runs it; the API gives both counts (`device_count`, `vm_count`).
Like every catalog count, they count only the devices and virtual machines
you may view, so a site-limited user's tab number matches the table under it.

With [enhanced site separation](../access/site-separation.md#local-vs-global-catalog-entries)
on, a platform is **Global** or **Local - \<site\>** (`owning_site` in the API,
the **Scope** column and the badge on its page). A site editor sees global
platforms and their own site's, creates local ones (their site is preselected
in the form), and changes only their own. A global platform they can't change
offers **Make a local copy** instead. Head office promotes a local one with
**Promote to global** or re-homes it (`POST …/{id}/promote/`,
`POST …/{id}/assign-site/ {site_id}`). With separation off, platforms
stay tenant-wide.
A local platform's copy leaves out another site's local manufacturer.

### Editing and deleting platforms in bulk {#platforms-bulk}

Tick rows in the **Platforms** list and a bar floats up with **Edit** and
**Delete** (each shown only with the *change* or *delete* permission on
platforms).

- **Edit** sets the **Group**, **Manufacturer**, **Config template**,
  **Target version** and **Description** of every ticked platform, and adds
  or removes tags. Only the fields you tick are written; each platform gets
  its own [change log](../features/change-log.md) entry. The version pattern
  stays a one-at-a-time edit.
- **Delete** asks first. The dialog says how many platforms go, what goes
  with them (an end-of-life mapping, a monitoring policy scoped to the
  platform), and which are **kept** because something still uses them: a
  platform any device or virtual machine runs (counted across the whole
  tenant, not only what you can see), or one a
  [device profile](../features/device-profiles.md) names. Only the free
  platforms are deleted, the same rule a single delete follows.

The endpoints are `POST /api/platforms/bulk-delete/` (`{"ids": [...]}`, add
`"dry_run": true` for the preview; needs *delete*), `POST
/api/platforms/bulk-update/` (`{"ids": [...], "fields": {...}}` with
`group_id`, `manufacturer_id`, `config_template_id`, `target_version`,
`description`, `add_tag_ids`, `remove_tag_ids`; needs *change*) and `GET
/api/platforms/bulk-edit-fields/` - see [Bulk
calls](../reference/api.md#bulk-calls). Ids from another tenant, or outside your
permissions, are left out; a group, manufacturer or template from another
tenant is a `400`.

### Platform groups and the effective platform

**Platform groups** (their own sidebar page) organise platforms into families -
"Windows", "Linux", "Others" - and can **nest** via an optional parent group
(e.g. "Debian family" under "Linux"). A platform optionally points at one
group. Groups are catalog objects like the rest: tenant-scoped, empty until
you define them, and deletable only once no platform references them.

A **device type** can also carry an optional **platform** - the OS the
hardware generically runs. That gives every device an **effective platform**:

- the device's **own** platform, when set - e.g. the type says *Windows*
  (generic) but this box runs *Windows 11 22H2*;
- otherwise the **type's** platform (the fallback).

The device's stored platform field is untouched - the fallback is derived and
read-only (`effective_platform` on the device API). The device Overview shows
the inherited value with a *(from type)* hint, so you can tell an explicit
platform from an inherited one at a glance.

## Lifecycle (EoS / EoL)

Device types and platforms both carry optional vendor lifecycle dates -
released, end of sale, end of security updates, end of support - which drive
a lifetime progress bar and an at-risk badge across the catalog, the devices
table, and each device's overview. See
[Hardware & OS lifecycle](../features/lifecycle.md).

A [model pack](model-packs.md#meta) fills a device type's dates and vendor
notice URL from its `meta.lifecycle`, and adds its vendor links to the type's
**Documents** tab. A month-only date (`2017-06`) is stored as the first of the
month for the release date and the month's last day for an end date, since
the fields hold whole dates. A re-import never overwrites a date you changed
on the type; see [What a re-import changes](model-packs.md#what-a-re-import-changes).

---

All five are **yours to define** - Danbyte ships none of them, so your catalog
contains exactly the vendors, models, roles, platforms, and platform groups
your network uses.
