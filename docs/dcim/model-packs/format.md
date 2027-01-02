---
icon: lucide/braces
---

# Format of a model pack

Everything Danbyte reads in a pack, for people who [make one](make.md). Sizes in YAML are millimetres, sizes in a model are metres.

## Files {#what-is-in-a-pack}

```text
pack.yaml                                   # name, id, version, license, requires, min_danbyte, types
device-types/Cisco/C9500-48Y4C.yaml
module-types/Cisco/C9K-PWR-650WAC-R.yaml
accessory-types/Generic/RJ45-PLUG.yaml      # plugs, transceivers, cords
rack-types/Generic/Generic-42U-600x1000.yaml
rack-kits/Generic/CABINET/kit.yaml          # one style of rack, in parts
port-parts/index.yaml                       # ports for models that Danbyte makes
models/Cisco/C9500-48Y4C.glb
models/Cisco/C9500-48Y4C.far.glb            # a simpler copy for far away
```

## The oldest Danbyte that can use a pack {#min-danbyte}

Put `min_danbyte: 0.24.0` in `pack.yaml` when the pack uses something that older versions don't have. An older Danbyte then refuses the pack and says which version it needs. Leave the key out when every version can use it.

- Write all three numbers. A test version, such as 0.24.0-dev1, counts as 0.24.0.
- Danbyte 0.23 and older don't know the key. The public library doesn't show them these packs, but they don't refuse a `.zip` that is uploaded.

## Extra keys on a type

Device types and module types have the keys of the public devicetype-library, and these:

| Key | |
|---|---|
| `model3d.file`, `model3d.far` | Paths in the pack |
| `model3d.empty` | An empty bay shows its cover (`filler`, the default), the hole (`hole`) or `nothing` |
| `model3d.leds` | [What each light shows](#status-leds) |
| `model3d.renders` | [Photos made in Blender](#rendered-photos) |
| `model3d.views` | [Views with parts that move](#views). Only on device types |
| `model3d.inside` | A model of what is inside, for a view with `needs: inside`. It is checked and stored, and not shown yet |
| `model3d.up`, `front`, `fit` | Only when the model isn't Y up and front +Z |
| `module-bays[].modules` | Part numbers that fit the bay, at most 100 {: #suggested-modules } |
| `module-bays[].label` | What is printed on the slot |
| `module-bays[].group` | Bays that only count together, such as one [battery string](#ups) |
| `ups` | [A UPS, a battery cabinet, or their modules](#ups) |
| `camera` | [The lenses of a camera](#cameras). Only on device types |
| `width_mm`, `height_mm`, `depth_mm`, `rack_width`, `rack_mount` | See [the YAML Danbyte reads](../../reference/api/device-catalog.md#yaml) |
| `aux-ports` | `name`, `type`, `description`. Not on module types {: #din-rail-and-aux-ports } |
| `din_profiles` | `ts35`, `ts15`, `g32`, `s7-1500`, `s7-300`. Needs the width and height |
| `din_rail_mm` | The middle of the rail, from the top of the body. The middle of the body when left out |
| `interfaces[].stack` | `true` for a data port that is used to stack |

### `meta` {#meta}

```yaml
meta:
  category: switch
  family: "Catalyst 9500"
  summary: "40-port 1/10G switch."
  stackable: true
  lifecycle:
    release_date: 2017-06
    end_of_sale: "2024-04-30"
    end_of_support: "2029-04-30"
    source: "https://vendor.example.com/eol"
  links:
    - { kind: datasheet, title: "Data sheet", url: "https://vendor.example.com/sheet" }
  io: { di: 16, dq: 16 }
```

| Key | Becomes |
|---|---|
| `lifecycle` | The dates of a device type. A date with only a month is its first day for `release_date`, and its last day for the others |
| `links` | Links on the **Documents** tab, at most 32. Links in `comments` are added too |
| `summary` | The description, when there is none |
| `stackable` | `true` or `false` says whether it can be in a stack. Left out, it follows from its ports |
| `io` | The inputs and outputs of a PLC module |

The kinds of links are `datasheet`, `install-guide`, `config-guide`, `product-page`, `eol-notice`, `eol-listing`, `support`, `software` and `white-paper`. Any other is *Other*. The rest of `meta` is stored and not shown.

## Names in a model {#names-the-models-carry}

| Node | |
|---|---|
| `bay:<bay>` | Where the module goes, with its direction |
| `empty:<bay>` | The cover of the empty bay. It is left off when a module sits in the bay, or covers it from a bay beside it (`bay_width`) |
| `port:<name>` | A port, at its opening and pointing out. Interfaces and all other ports |
| `led:<id>`, `led:port:<interface>` | A light: a mesh of its own with the material `LED` |
| `led:port:<interface>:<n>` | A lane of a breakout port, 1 to 8 |
| `cover:port:<name>` | A dust cap or blank. Hidden when the port is in use |
| `label:bay` | On a module: where the bay's number is printed |
| `label:serial` | On a device or module: where its serial number is printed |
| `part:<name>` | A part that [moves in a view](#views), with an empty `axis` under it |
| `view:<id>` | Where the camera is for a view without a `camera` |
| `joint:pan`, `joint:tilt`, `joint:roll` | What turns on a [camera](#cameras) |
| `fov`, `fov:<lens>` | Where a [camera's](#cameras) lens is and which way it looks |

- Names must be the same as in the YAML, letter for letter.
- On a device, a short name such as `Gi1/0/1` also matches `GigabitEthernet1/0/1`. The check compares exactly.
  { #short-interface-names }
- Nothing else may have a name with a `:`.

### Size of a port {#port-sizes}

Give the empty of a port these custom properties. Measure the mouth of the opening and not the housing.

| Property | |
|---|---|
| `danbyte_w`, `danbyte_h` | Width and height in metres, at most 0.5 |
| `danbyte_r` | Radius of the corners. Not needed |
| `danbyte_outline` | The corners of an opening that is no rectangle, such as an RJ45 with its latch: `[x1, y1, x2, y2, …]` in metres from the empty, 3 to 24 corners, counter-clockwise seen from the front. Not needed |

Without them, the usual size for the type of port is used. The check warns when the size belongs to another connector than the type, such as RJ45 on an SFP cage.

### Label of a bay {#bay-labels}

`label:bay` is an empty in the middle of the field, 0.1 to 0.25 mm in front of it, with `danbyte_w` and `danbyte_h`. Its +Z points out and its +X in the direction you read. Danbyte prints the bay's label there, else its position,
else its name.

### Serial number {#serial-labels}

`label:serial` is an empty like `label:bay`, on the sticker of a device or a module, with `danbyte_w` and `danbyte_h`. Danbyte prints the serial number there, from the left edge and as large as fits. Leave that part of the sticker empty in the model, and paint fixed text such as `SN:` beside it. Without a serial number, nothing is printed. The numbers show on the device's page, not in the 3D room.

### Loose rack brackets {#loose-brackets}

A small box whose long brackets come loose in the carton has `ears_loose: true` in `rack_mount`. Both brackets and their screws are then one node named `Rack_Ears_Loose`, in the full and in the distance copy, with no port, bay or lamp in it. `width_mm` and the photos are the box without the brackets. Danbyte shows the node only in a rack.

## UPS and batteries {#ups}

A UPS, in its device type's file:

```yaml
ups:
  kind: ups
  kw: 30
  kva: 30
  phases_in: 3          # 1 or 3
  phases_out: 3
  voltage_in: "400 V"
  voltage_out: "400 V"
  efficiency_pct: 97
  battery:              # only when it is built in
    { wh: 1100, chemistry: vrla, life_years: 5 }
  runtime:              # the maker's table: [load in kW, minutes]
    - { strings: 1, points: [[10, 16], [20, 6], [30, 3.5]] }
    - { strings: 2, points: [[10, 40], [20, 16], [30, 9]] }
module-bays:
  - { name: "Battery 1", group: "String 1" }
  - { name: "Battery 2", group: "String 1" }
```

A battery cabinet has `kind: battery` and, when its batteries are built in, `battery`. Its cable to the UPS goes between two `power-ports` of the type `dc-terminal`.

In a module type's file:

```yaml
ups: { kind: power, kw: 10, kva: 10 }
```

```yaml
ups: { kind: battery, wh: 1100, chemistry: vrla, life_years: 5 }
```

- All but `kind` can be left out. Leave out what the data sheet doesn't say.
- `chemistry` is `vrla`, `li-ion`, `nimh`, `nizn` or `supercap`.
- In `runtime`, a higher load can't have more minutes. Each number of strings is there once.
- Other keys are refused.

## Cameras {#cameras}

```yaml
camera:
  lenses:
    - { name: "1", fov_h: 101, fov_v: 52 }
```

Each lens has a `name`, `fov_h` and `fov_v`, in degrees. A zoom lens also has `fov_h_tele` and `fov_v_tele`. Other keys are refused. At most 8 lenses.

A `joint:` is a node with everything that it turns under it. They go in each other: tilt under pan, and roll under tilt. A joint may be in a [part](#parts), and a part in a
joint. Leave out the joints the camera doesn't have. A joint has these custom properties:

| Property | |
|---|---|
| `danbyte_axis` | `x`, `y` or `z` of the node itself, with a `-` for the other way round |
| `danbyte_min`, `danbyte_max` | How far it goes, in degrees from the saved model |
| `danbyte_rest` | Where it is when nobody has aimed it |
| `danbyte_endless` | `true` when it turns round and round |

`fov` is an empty at the lens, under the last joint. Its arrow points where the lens looks, and its −Z is up in the picture. With more lenses, name them `fov:<lens>`. `danbyte_fov_h` and
`danbyte_fov_v` on it are used when the YAML has no lenses.

Mark where the network cable goes in with an empty whose +Y (+Z in Blender) points out: `pass:cable:1` at the back, `pass:cable:2` at the side. They stay on the part that is fixed
to the wall. While the port is covered, the cable is drawn to there. Without them it goes to the back, behind the port.

The far copy needs the same joints with the same numbers, and no parts.

## Views with parts that move {#views}

A view opens a part of the device: a lid, a cage with drives, a fan tray. It is a button beside **Front**, **Rear**, **Top** and **3D**.

```yaml
model3d:
  file: models/Dell/R760XD2.glb
  views:
    - id: mid-bay
      name: Mid bay
      camera: front-high
      look_at: "part:Mid Bay"
      move:
        - { part: Lid, slide: 250, then: hide }
        - { part: Mid Bay, turn: 28, step: 2 }
```

| Key | |
|---|---|
| `id` | In the address of the page. `a-z`, `0-9` and `-`, at most 40 characters |
| `name` | The text on the button, at most 40 characters. Short, in plain words |
| `camera` | `front`, `rear`, `top`, `left`, `right`, `front-high` or `rear-high`. Left and right are seen from the front. Without it, the model needs an empty `view:<id>` |
| `look_at` | The part to look at. The whole device when left out. Danbyte finds the distance itself |
| `move` | What moves, see below |
| `play` | The name of an [animation](#animations), instead of `move` |
| `pull_out_mm` | How far the device comes out of a rack, at most 2,000. It is stored, and not used yet |
| `needs` | `inside`: the view needs `model3d.inside`. Such a view isn't offered yet |

A type can have 8 views.

| In `move` | |
|---|---|
| `part` | The name after `part:` |
| `turn` | Degrees around the axis, at most 360. Clockwise when you look along the arrow |
| `slide` | Millimetres along the axis, at most 3,000 |
| `then: hide` | The part goes away when it has moved |
| `hide: true` | The part goes away without moving |
| `step` | 1 to 4. Step 2 starts when step 1 has ended. Closing goes the other way round |

### Parts in the model {#parts}

- `part:Mid Bay` is a node with everything that moves under it: the metal, and its `bay:`, `empty:`, `port:` and `led:` nodes. The model is saved closed.
- Under it is an empty `axis`. It is on the line that the part turns around, and its arrow points along that line. In Blender that is the empty's local +Z. A negative number goes the other way.
- A part can be in another part. A model can have 24 parts.
- What is in a part can't be clicked before a view has opened it, and isn't on the photos. So leave out of a part what you can reach on the closed device.
- `view:<id>` is an empty where the camera is, with its arrow pointing where it looks.
- A far copy is always closed and has no parts.

### Animations {#animations}

When a part doesn't go straight or in a simple turn, make the movement in Blender and give its name:

```yaml
    - { id: mid-bay, name: Mid bay, camera: front-high, look_at: "part:Mid Bay", play: Mid Bay Open }
```

- The first frame is the closed device and the last is the open one. Danbyte plays it backwards to close.
- It lasts from 0.3 to 3 seconds.
- Only `part:` nodes move, or bones and empties that parts hang on. A bay or a port moves with its part, and not by itself.
- No skins and no shape keys. Bake them to the parts first.

[The check](make.md#checking-a-pack) has an error for each of these, for a part or an axis that isn't there, and for a view without a camera. It warns when no view uses a part or an animation, and when a part ends more than 1 m outside the device.

## Lights {#status-leds}

Keys are the id of the light, or a pattern such as `port:*`. An exact key wins. A light without a key stays off.

| `source` | Shows |
|---|---|
| `device.status` | Whether the device is up |
| `module.status` | The status of this module |
| `modules.status: PS-*` | The worst status of the modules in these bays |
| `interface.oper_status` | Whether the port is up |
| `device.locate` | The beacon |
| `device.stack_number` | One part of a digit with the member's number |
| `none` | Always off |

`only: [red]` lights it only in these states: `green`, `amber`, `red`, `blue`. Use it for a FAIL light.

A digit has seven lights, each with a `segment`: `a` top, `b` top right, `c` bottom right, `d` bottom, `e` bottom left, `f` top left, `g` middle. For two digits, add `digit: units` or `digit: tens`:

```yaml
leds:
  ID_a: { source: device.stack_number, segment: a }
  FAIL: { source: module.status, only: [red] }
```

## Photos made in Blender {#rendered-photos}

```yaml
model3d:
  renders:
    front: models/Cisco/C9500-48Y4C.front.webp
    rear: models/Cisco/C9500-48Y4C.rear.webp
    iso: models/Cisco/C9500-48Y4C.iso.webp
    model_sha256: <sha256 of the .glb>
    modules: { PS-0: C9K-PWR-650WAC-R }
```

| | |
|---|---|
| File | WebP or PNG with a transparent background |
| Front and rear | Without perspective, exactly the rack face: 482.6 mm wide, or 241.3 mm for half width, and 44.45 mm for each unit |
| Size | 2,000 pixels wide, and `round(2000 × height / width)` high. If that is over 4,096, make it 4,096 high instead |
| `iso` | 1,600 × 1,200, from the front right and a little above |
| `modules` | What is in the bays, by part number |

A photo with another size is left out. With a wrong `model_sha256` it is used and marked **Pending**. Danbyte puts the marks for ports and lights on the photos itself.

## Plugs, transceivers and cords {#accessory-types}

One file for each part:

```yaml
name: SFP-10G-SR
kind: transceiver
connector: lc
fits: [10gbase-x-sfpp]
parts: [SFP-10G-SR, SFP-10G-SR-S]
standard: 10GBASE-SR
wavelength_nm: 850
model3d:
  file: models/Cisco/SFP-10G-SR.glb
```

| Key | |
|---|---|
| `kind` | `transceiver`, `plug`, `cord` for a DAC or AOC in one piece, `blanking`, `cable-manager` or `shelf` |
| `connector` | `rj45`, `lc`, `mpo`, `dac`, `aoc`, `iec-c13`, `stack` and others |
| `fits` | Types of ports it goes in |
| `parts` | The real part numbers. Empty for a general one |
| `cable` | On a cord: how the cable is drawn |

The origin is where the part meets the port, with +Z out along the cable. A transceiver has an empty `port:<connector>` where the cord goes in. A cord has an empty `cable` at its end, with +Z along the cable.

### `cable`

| Key | |
|---|---|
| `profile` | `round`, `zipcord` (two beside each other) or `ribbon` |
| `jacket_mm` | The diameter of one. Needed, at most 50 |
| `pitch_mm` | From middle to middle, at most 100. Needed for a ribbon |
| `count` | For a ribbon, 2 to 8 |
| `min_bend_mm` | The tightest bend, at most 2,000 |
| `min_bend_by_part` | Another bend for some part numbers |

### Colors

| Material | Gets |
|---|---|
| `CABLE` | The color of the cable |
| `FIBRE` | The color of the cable, else that of the type: OS yellow, OM1 and OM2 orange, OM3 and OM4 aqua, OM5 lime |
| `LC_BODY` | Blue for single mode, green for APC, beige for OM1 and OM2, aqua for OM3 and OM4, lime for OM5 |
| `END_BAND` | Yellow at the A end, green at the B end |

### Heads of stack cables {#stack-cable-heads}

A cord with `connector: stack`, and in `fits` the type of stack port, such as `cisco-stackwise-480` or `cisco-stackpower`. `parts` has each length. A part number that ends in a length, such as `-50CM` or `-1M`, also sets the length
of the cable.

### Parts for racks {#rack-accessories}

`blanking`, `cable-manager` and `shelf` have `u_height` instead of `fits`. A vertical cable manager has 0. The origin is the front of the ears. A `path` empty with `danbyte_inner_w`, `danbyte_inner_d` and `danbyte_kind` gives the space for
cables. `model3d.renders` with `front` and `rear` gives the pictures for the [elevation](../racks/elevation.md), 2000 px across.

A horizontal cable manager also says where its openings are:

| Empty | |
|---|---|
| `path` | The middle of the channel. `danbyte_inner_w` is its height, `danbyte_inner_d` its depth and `danbyte_len_mm` its length |
| `pass:top:<n>`, `pass:bottom:<n>` | A slot up or down |
| `pass:rear:<n>` | A hole to the back |
| `pass:end:left`, `pass:end:right` | The way out at a side |
| `pass:ring:<n>` | A ring that the cables run through |
| `pass:brush:<n>` | A brush |
| `<name>:cover` | Its lid: a mesh of its own, not an empty, drawn closed. Danbyte can [take it off](../racks/cables.md#lid) |

The empty stands in the middle of the opening, and its +Y (+Z in Blender) points out. These are in mm:

| Field | |
|---|---|
| `danbyte_kind` | `finger`, `d-ring`, `brush` or `hole` |
| `danbyte_w`, `danbyte_h`, `danbyte_d` | The opening along the empty's X and Z, and the thickness of the metal |
| `danbyte_r`, `danbyte_corner` | The radius of the metal's edge and of the opening's corners |
| `danbyte_open` | The side it is open to: `front`, `rear`, `top` or `bottom` |
| `danbyte_gap`, `danbyte_gap_x` | The width of the slit there, and its place along X |

## Ports for models that Danbyte makes {#port-parts}

```yaml
# port-parts/index.yaml
version: 1
parts:
  - name: rj45
    file: port-parts/rj45.glb
    opening_mm: [14.1, 13.7]   # 1 to 100
    depth_mm: 15.3             # at most 200
    pitch_mm: [14.1, 13.7]     # at most 200
    port_types: [1000base-t, 10gbase-t]
    seat_mm: [-1.8, 0.09]      # where a plug sits: out, up
    sha256: <sha256 of the .glb>
```

The origin is the middle of the opening, with +Z out. Leave out the front plate, because Danbyte cuts the hole. A `cover:<name>` in it is a dust cap.

## Rack types {#rack-types-from-a-pack}

A rack type of the public library, with `outer_width_mm`, `outer_depth_mm`, `rail_depth_mm` and a `look:`:

```yaml
manufacturer: Generic
model: Generic 42U 600x1000 cabinet
u_height: 42
width: 19
outer_width_mm: 600
outer_depth_mm: 1000
rail_depth_mm: 740
look:
  kit: CABINET
  front_door: perforated
  rear_door: split-perforated
```

The values are in [Look](../../reference/api/racks.md#look). For posts that can be moved, add `rail_front_mm` and the limits you know:

```yaml
rail_front_mm: 80
rail_limits: {front_min: 51, front_max: 800, depth_min: 190.5, depth_max: 914.9}
```

## Rack kits {#rack-kits}

A kit is one style of rack in named parts. Danbyte builds every size from it. Model it in place for a rack of 600 × 1,000 mm with 42 units.

```yaml
name: CABINET
frame: cabinet          # cabinet, 4-post, 2-post, wall-cabinet
model3d:
  file: models/Generic/CABINET.kit.glb
  far: models/Generic/CABINET.far.glb
widths_mm: [600, 800]
depths_mm: [1000, 1200]
colours: { black: "#1b1c1e", grey: "#c9ccce" }
pathways:
  installed: [path:vertical:left:front, path:vertical:right:front]
```

| Part | |
|---|---|
| `post:segment` | One unit of a post. Needed |
| `post:top`, `post:bottom` | The ends of a post |
| `beam:width`, `beam:depth`, `corner:top`, `corner:bottom` | The frame, one of each |
| `top:vented`, `top:solid`, `top:fans`, `top:brush` | The roofs |
| `base:plinth`, `base:casters`, `base:feet`, `base:plate`, `base:panel` | The bases. `panel` is the bottom of a wall cabinet |
| `side:panel`, or `side:panel:edge` and `side:panel:infill` | The side. With the last two, the edge keeps its size |
| `door:<kind>`, or `door:<kind>:stile`, `:rail` and `:infill` | A door: `perforated`, `glass` or `solid`. It needs an empty `hinge` |
| `door:handle`, `door:hinge`, `door:lock` | Move with the door |
| `wall:bracket` | The plate of a wall cabinet |
| `label:u` | One unit of the strip with unit numbers |
| `channel:0u:<side>:<face>` | An empty where a vertical PDU hangs, with `danbyte_depth` and `danbyte_len_u`. A `pdu:bracket` can be under it |
| `path:vertical:<side>:<face>` | A cable manager. Its empty `path` has `danbyte_inner_w`, `danbyte_inner_d` and `danbyte_kind`. A `front` one moves with the front posts. A `rear` one stays with the frame, unless `path` has `danbyte_on_rail: true` |
| `path:vertical:<side>:<face>:cover` | Its cover |
| `entry:<top, bottom or side>:<name>` | An opening for cables, with `danbyte_w`, `danbyte_h` and `danbyte_kind` |

| Property | |
|---|---|
| `danbyte_stretch` | The part is stretched along `x`, `y`, `z` or a mix, in Blender's axes |
| `danbyte_ref_mm` | How long the part is modelled, 1,000 by default. Its holes then keep their size |
| `danbyte_tile_mm` | One tile of the texture |
| `danbyte_open` | The side cables enter: `front`, `rear`, `inner`, `outer` or `ends` |
| `danbyte_pitch_mm` | The distance between fingers |

- `danbyte_kind` is `finger`, `d-ring`, `channel` or `lacing` for a manager, and `open`, `brush`, `gland` or `sealed` for an entry. In a kit, all `danbyte_` sizes are in millimetres.
- The material `FRAME` gets the color of the rack.
- Put the depth you modelled first in `depths_mm`.
- Managers that aren't under `installed` are there but hidden, until a rack shows them.
