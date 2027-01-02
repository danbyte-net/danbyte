---
icon: lucide/rows-4
---

# Cabinets

A cabinet holds devices on DIN rails: a control cabinet with a PLC, a distribution board, a small switch box on a wall. Its places are measured in
millimetres and not in rack units. Find cabinets under **DCIM → Racks & cabinets → Cabinets**.

![A cabinet with three rails, and a PLC and its modules on the first](../assets/cabinets/plate.png)

## Add a cabinet

1. Press **Add cabinet**. Fill in **Name** and **Site**.
2. Pick a **Cabinet type** if you have one. It fills in the sizes, the rails, the wiring ducts and the cable holes.
3. Otherwise fill in the size of the mounting plate. The outer size isn't needed, but it can't be smaller than the plate.
4. Save, then add the [rails](#rails), [wiring ducts](#ducts) and [cable holes](#holes).

You need *add* on cabinets at that site. A name can be used once at a site.

### Cabinet types {#cabinet-types}

A cabinet type is a model of cabinet, with its sizes, rails, wiring ducts and cable holes. Add them under **DCIM → Racks & cabinets → Cabinet types**. New cabinets of the type get them.

### Cabinet roles {#cabinet-roles}

A cabinet role says what a cabinet is for and gives it a color. A type or role that a cabinet uses can't be deleted.

## Rails {#rails}

1. On the cabinet's **Overview**, press **Edit plate**.
2. Under **Rails**, press **Add rail** and give it a label, a profile and a length.
3. Drag it to its place. The arrow keys move it 1 mm, and ++shift++ makes it 10.
4. Press **Save changes**.

| Profile | Height on the plate |
|---|---|
| **TS 35** | 35 mm |
| **TS 15** | 15 mm |
| **G 32** | 32 mm |
| **S7-1500** | 155 mm |
| **S7-300** | 122 mm |

A rail must lie on the plate, and two can't overlap. A rail with devices on it can't be deleted or made shorter than they need. When you move a rail, its devices move with it.

## Wiring ducts {#ducts}

A wiring duct is the channel that the cables lie in between the rails.

1. Press **Edit plate** and open **Ducts**.
2. Press **Add duct**. It goes in the first free strip between the rails.
3. Drag it to its place. Near an edge, a rail or another duct it lines up by itself.
4. Press **Save changes**.

| Field | |
|---|---|
| **Direction** | **Horizontal** or **Vertical** |
| **Left** and **Top** | The top left corner of the duct, from the top left corner of the plate |
| **Length** | Along the duct |
| **Width** and **Depth** | Across it on the plate, and how far it stands out |
| **Slotted** | Slots in the walls. Off for a duct with solid walls |
| **Lid** | The duct has a lid |

A duct can't lie over a rail or a device. Two ducts can cross. A device can't be mounted where a duct is in the way.

## Cable holes {#holes}

A cable hole is where cables come into the cabinet.

1. Press **Edit plate** and open **Holes**.
2. Press **Add hole**. The first one is in the middle of the top, and the next ones go beside the last.
3. Pick the **Side** and the **Shape**, and drag the hole to its place.
4. Press **Save changes**.

**Along** and **Across** go to the middle of the hole, on the outside of the cabinet. Left and right are as you see them from the front.

| Side | Along | Across |
|---|---|---|
| **Top** and **Bottom** | From the left | From the back |
| **Left** and **Right** | From the top | From the back |
| **Rear** | From the left | From the top |

A round hole has its diameter in **Width**. A hole must be inside its side, and two can't overlap. Give the cabinet its outer size first, because without it the size of the plate is used.

On the plate, a hole is a dark notch in the edge of the cabinet. One at the rear is dashed.

## Sync from type {#sync-from-type}

When the cabinet type changes, choose **More → Sync from type** on the cabinet. It shows the sizes, rails, ducts and holes that differ. It adds and moves them, but never deletes one. A rail whose devices wouldn't fit any more, or a duct
that would lie over a device, is listed as *blocked* and left alone.

## Mount a device {#mounting-devices}

The [device type](device-catalog.md#device-types) needs its **Width**, **Height** and **DIN rail profiles**.

1. On the device's form, set **Mounting** to **Cabinet**.
2. Pick the **Cabinet** and the rail. The device goes in the first gap that it fits.
3. Drag it to another place, or use the slider under the plate. Red means that it doesn't fit.
4. Save.

On the cabinet's page you can also use **Add device** for a new one, or **Assign** for one that exists.

- The device must be at the cabinet's site. It can't be in a rack at the same time.
- Devices on one rail can touch, but not overlap.
- Without an offset, it takes the first gap from the left.

### Move several devices {#arranging-a-cabinet}

Press **Arrange**, drag the devices where you want them, and press **Save**. All of them move at once, so two devices can change places.

## The plate {#the-plate}

| Shows | |
|---|---|
| **Names** | Boxes in the color of the device's role |
| **Images** | The photos. A [calibrated](device-catalog/panel.md#photo-ports) photo is in its true size |
| **Render** | The panels with their ports |

With **Ports** on, you can click and right-click ports as on the [device's panel](device-panel.md#right-click-menus). **Labels** hides the names.

**3D** opens the cabinet with its door open. **Close door** closes it. A device has its 3D model, or a box with its photo.
{ #the-plate-in-3d }

### Cables in 3D {#cables-in-3d}

The open cabinet shows the cables of its devices. They follow the wiring ducts, or the gaps between the rails where there is no duct. A cable to another place leaves through the nearest cable hole. Without holes it leaves through the top.

Click a cable to light it and see its ends. Under **Display**:

| | |
|---|---|
| **Cables** (++k++) | Shows or hides the cables |
| **Lids** (++l++) | Shows or hides the lids of the wiring ducts. Off shows the cables inside them |
| **Pluggables**, **Port labels** | The plugs in the ports, and the names of the ports |

The keys work while the pointer is over the picture.

### Export {#export}

**Export** saves the plate as **PNG**, **SVG** or **PDF…**, or opens it to print. Print it at **Actual size**. **Render** has no drawing for paper, so the PDF and SVG have the photos.

## On a floor plan {#floor-plans}

Place the cabinet on a [floor plan](../features/floor-plans/equipment.md) like a rack. **Show on floor plan** on its page [opens the plan there](../features/floor-plans/equipment.md#show-on-floor-plan).

## Permissions

| To | You need |
|---|---|
| Add, change or delete a cabinet and its rails, ducts and holes | *add*, *change* or *delete* on cabinets |
| Mount or move devices | *change* on the devices |
| Change types and roles | The same on cabinet types and cabinet roles. They are for the whole tenant |

A cabinet with devices on its rails can't be deleted, and can't move to another site.

Use the API: [Racks and cabinets API](../reference/api/racks.md#cabinets). How it works inside: [Racks: how it works](../architecture/racks.md#cabinets).
