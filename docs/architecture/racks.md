---
icon: lucide/container
---

# Racks and cabinets: how it works

How [racks](../dcim/racks.md) and [cabinets](../dcim/cabinets.md) are built, with the numbers and the reasons. For developers of Danbyte. Names in parentheses are modules, in `api/` unless another place is given.

## Placing devices

`rack_units.py` has the rules. They are checked on every write: the form, the API, dragging and imports.

- Placing, changing the rack's units and changing the size of a device type all lock the rack. Two at the same time can't both pass.
- A record from before a rule can still be read and edited. The rule applies when the place, site or location itself changes. `manage.py check_dcim_integrity` lists such records.
- A device without a type counts as full depth, because that is how it is drawn.
- A vertical PDU without a face is drawn on both sides. Its side isn't known, and showing one would claim something.
- Accessories are made when a rack is added and never again. A sync copies sizes and adds what is missing, but never deletes a PDU: it is real and probably has cables. It also leaves the device's ports alone, because only the device's
  own sync knows what cables depend on them.

A rack with devices can't change site by an ordinary edit. `rack_move.py` first makes a plan of all that is tied to the old site, and refuses with the whole list. The names of things that the user may not see are left out.

## Capacity {#capacity}

`capacity.py` is the only place that works out the figures. The rack's page, the floor plan, the racks list and the site all read from it, so that they show the same.

### Power

Supply is volts × amperes × the feed's highest use in percent, and × √3 for three phases. Only primary feeds count.

Without a feed, the PDUs count by the maximum draw of their inlets:

- Two inlets on one PDU feed the same outlets, so the smaller one counts. Only when the outlets name different inlets are they added, because each inlet then has its own outlets.
- Several PDUs are split in an A and a B side, as evenly as possible, and the smaller side counts. Each side must carry the rack alone. A pair of 3.7 kW and 7.4 kW is 3.7 kW.

A power budget wins over both. It is a limit of the cooling or of a contract, whatever the feeds could give.

A device with outlets doesn't count as a load. Its draw is that of the devices behind it, and would be counted twice.

The number of queries for a page of racks doesn't grow with what is in them. The list works out power, cooling and ports only for the racks on the page, so it can't sort by them.

## The drawing {#elevation}

- The size of a rack's front is that of its rails, 10, 19, 21 or 23 inches, and a unit is 44.45 mm high. Photos aren't stretched.
- The ports of all devices come in one call (`port-state/`), and each device type is loaded once. SNMP is only asked for devices that a poll may have seen, and not at all under **Names**.
- A full-depth device without a picture of its rear is striped and never empty, because the space is taken.
- PNG and SVG are made in the browser from the data and not from the screen. The PDF is laid out by the server from the browser's SVG (`elevation_pdf.py`, `drawing_pdf.py`), with the same protection as
  [the topology's](topology.md#export). **Render** has no vector drawing, so paper uses the photos.

## The rack in 3D {#the-rack-in-3d}

It is the rack from the [3D room](floor-plans.md#the-3d-room), alone.

`rack_look.py` works out the look for each field: the rack's own, else its type's, else the default. An empty field in a rack follows the type also later. A rack can't say "no kit" against its type, because empty already
means the type's.

- Front devices stand on the front rail and rear devices on the rear rail. A 2-post frame has one rail in the middle for both.
- Doors are opened in the browser only and never stored.
- Blanking panels are only drawn. They aren't devices, so they can't change a figure. Two free units together get one panel of two units when the pack has one.
- A kit is assembled from named parts to each rack's own size. Frames and doors keep the thickness of their parts and only the space between grows.

### Connected racks {#connected-racks}

`GET /api/racks/{id}/connected/` (`scene_geo.connected_geo`) returns the racks with a cable straight to this one, the most cables first. A cable counts only when the reader may view the cable, the devices at both ends and the other rack. Hidden ones aren't counted, so no figure gives them away. `limit` is 4 by default and at most 24, and the number of queries doesn't grow with the racks.

- Each rack's geometry is its own `scene/`, asked for only while the switch is on.
- `connected-racks.ts` places the row and the bundles. It has no drawing code. A rack added later moves none of the others.
- A cable starts where its way leaves the rack, or at the port when it has none. Ways that leave both racks through the floor run below it.
- A connected rack is drawn plain until the camera is within 5 m or it is selected.

## Pathways {#pathways}

`rack_pathways.py`. The list is worked out each time from the kit or frame, then the type, then the rack. A row in the database exists only for what somebody changed, or what something points at. A new version of a kit then reaches every rack that
didn't change that part.

- A row with a `key` lies over the inherited pathway. Its empty fields inherit.
- What a kit no longer has stays in the list while the rack has changes on it. The user decides whether to delete them.
- A cabinet's kit has its front managers and rear corner channels from the start. Other frames have one for each side: rear, else full depth, else front. The rest are additions, and are hidden.
- The fill limit is 40 % of the cross-section, as in TIA-569.
- A kit's manager stands as far from the nearest side, front or rear as in the kit's own rack. It then looks right in a wider or deeper rack.

### Horizontal cable managers in 3D {#horizontal-managers}

- The `scene/` answers of a rack and of a floor plan have `managers`: each accessory type once, with its model, its channel (`run`) and its openings (`passes`). It is empty for a reader who may not view accessory types, and the managers are then plates. A pathway names its accessory type in `part`, or the device it is in `device`, which is then drawn as a device only.
- The channel and openings are read at import (`manager_pathway`) and kept on the accessory type. A pack that was imported before has to be imported again. They are in mm on the part: right of its middle seen from its front, behind the front of its ears, above its bottom.
- The front of the ears stands 2 mm before the rail, as for a device. The place of the pathway is then the channel of the model. A size that somebody typed counts instead, and the channel then starts at the rail.
- The models share the devices' loading, triangle budget and instances (`rack-managers-3d.tsx`, `useSlotModels`). They have no far copy, so a manager that isn't near is a plate.
- The elevations of a whole site don't draw them, because that would take one request for each rack.

## Ways of cables {#cable-ways}

`cable_way_engine.py` works out a proposal. It has no Django in it and always gives the same answer for the same rack.

1. For each end, the unit is the middle of the device. The face and the side come from the port's mark on the photo. Without a mark, the face is a guess from the kind of port: power and rear ports at the rear, the others at the front.
2. All ways that serve the ports get penalties, and the lowest wins. Then the shortest, then the key's name.
3. Up to three others are offered.

| Compromise | Penalty |
|---|---:|
| Leaves by the roof when the route is under the floor, or the other way | 6 |
| No vertical manager reaches the port | 5 |
| Manager on the other side | 4 |
| Crosses from front to rear | 3 |
| Leaves by a side panel | 2 |
| Uses a full-depth manager | 1 |

- A horizontal manager serves ports at most one unit from it.
- A power cord to a vertical PDU goes to the PDU's channel.
- The [route in the room](floor-plans.md) chooses the way out. A tray above half the rack's height means the roof, and below it the floor.

The way out of a horizontal manager (`way_out`) is a cost in the engine: a vertical manager on another side is taken only when nothing else is there. `rear` adds the rear vertical managers for a front port behind a brush. A save that changes `way_out` on a rack refreshes the automatic ways through that manager. One on a rack type does not, as that could be every cable of many racks.

Whether a model has a lid is read at import, from a mesh called `<part>:cover` (`has_lid`). A pack that was imported before has to be imported again. In 3D a lid is hidden per manager the way port covers are (`LID_COVER`).

What somebody chose per cable in a manager is in `RackPathway.arrangement` (`manager_cables.py`): only the choices, by cable id, never what is automatic. The way out chosen there is put over the manager's own before the engine runs, so a later refresh or a moved device keeps it. Openings and bundles don't change the way, only how it is drawn.

`cable_ways.py` stores them. Every hop also gets a row for its pathway, so that it points at something that stays. A manual way is never replaced. When a device moves, an automatic way is worked out again and a manual one is marked out of date.

### Length

Cables run square: across, back and up. A way's length is the sum of these.

```
length = route in the room + changes of level
       + way A + from entry A to the first tray
       + way B + from the last tray to entry B
       + 2 × service loop, then the extra length, rounded up
```

An end without a stored way uses the drop of the floor plan. Unit 1 starts 100 mm above the floor, unless the kit says otherwise.

### In 3D

- A cable starts at the end of its plug and runs below the row of ports, so that it doesn't cover them. Cables in one manager have a lane each. The lane comes from the cable's id and the oldest cable chooses first, so a new cable moves none of the others.
- Without a diameter of its own or of its cable type, Cat6 is 6.1 mm, fibre 3 mm, a DAC 4.5 mm and a power cord 8 mm (`floorplan3d/way-geometry.ts`).
- From far away, the cables of a manager are one bundle.
- A cable you follow is never thinner than about 6 pixels, and is drawn without shadow. Behind other equipment it shows faintly, so that you see that it is behind.

### Natural cables {#natural-cables}

With **Cable shape → Natural**, the default, the rack's own 3D view and the 3D room of a floor plan draw near patch cables as hanging loops (`floorplan3d/cable-loops.ts`, `loop-mesh.ts` and `cable-loops-3d.tsx`).

- The rack's `scene/` answer has them in `cords`: the cables with one port at each end, both in this rack. The floor plan's answer doesn't have them: the room asks `GET /api/racks/{id}/cords/` for each rack near the camera.
- Drawn are cables between two ports on the front, at most 3 units apart, without a stored way. Breakout, power and rear cables are left out. A proposed way is hidden while its cable is a loop.
- A loop is made of arcs and straight pieces from boot to boot, and then hangs. It never bends tighter than the smallest bend of the cable, else of its cable type, else of its connector's model. Without one that is 25 mm for copper, 30 for fibre and 35 for a DAC.
- Between ports closer than a half circle, the loop gets wider than the ports. Between ports side by side it also curls down.
- The cables of a bundle are placed in the order of their ports, all in one shape. A cable that would run through another one goes one cable width further out, up to nine. The same rack always looks the same. An added cable only moves the ones it would touch.
- What still touches is settled once (`cable-settle.ts`): 40 steps that part the cables and keep their length, their smallest bend and their ends. The start stays the same, so the result does too. It runs in a web worker (`settle-worker.ts`), one for the whole page, which takes one rack after another (`loop-queue.ts`). Nothing is drawn of them until it answers.
- The cables of a rack wait for the plugs at their ends (`ends-there.ts`), so that they don't move when a plug is loaded. They stop waiting when nothing has loaded for 1.5 seconds, as a port may never get a plug, and after 15 seconds at the latest. The rack's own view draws the devices with cables in full detail from the start for this, as far as the triangle budget allows.
- The placed loops stay when there are more than 1,500 cables, when it takes longer than 500 ms, or without a worker (`loop-solve.ts`). The last results of a rack are kept while its view is open.
- In a room only racks at full detail have loops, those within about 10 m. A rack keeps its other cables until its loops are settled, and then the loops fade in. `LoopStore` keeps the settled loops until the rack is far away, so coming back costs nothing. A cable that a rack draws as a loop is left out of the room's own cables.
- Behind a closed front door the loop stands out less, but only as far as its smallest bend allows.
- Plug models have a straight piece of cable after the boot. It is cut off in this view, so that the loop starts at the boot (`cord-tail.ts`).
- A plug fades with its cable (`cord-fade.ts`). The cable of the selected port is lit like a picked one. With **Pluggables → Ghost** the ports come first: every loop is faded, and the selected port's only a little less.
- `cord-mesh.ts` makes the mesh for loops and for cables with a route: points and a bend radius in, round tubes out. All loops of a rack are one mesh. A faded cable is only another draw group, so nothing is built again.
- A cable has 40 pieces, about 9 degrees each in its bends, and 14 sides close by, 8 further away. Thinner than about 2 pixels on the screen it has 20 pieces with 5 sides and no shadow.
- The pointer picks the cable whose surface it meets first (`cord-pick.ts`), and with none under it the nearest within 4 pixels. A cable keeps the pointer until that is clearly on another one. Nothing is picked while the camera moves. A port behind a faded cable goes first.

Two panels of 24 patched to the switch between them, the ports in a mixed order. "Through each other" counts the pairs that overlap by more than a third of a cable's radius.

| Cables | Place | Settle (worker) | Mesh, close by | Triangles, close by | Pairs through each other, placed | Settled |
|---:|---:|---:|---:|---:|---:|---:|
| 48 | 8 ms | 20 ms | 2 ms | 54,000 | 39 | 0 |
| 114 | 17 ms | 52 ms | 3 ms | 128,000 | 84 | 0 |
| 500 | 76 ms | 249 ms | 24 ms | 560,000 | 399 | 0 |

### Cables in managers {#cables-in-managers}

With **Cable shape → Natural**, the stored ways through horizontal managers are laid through the openings (`passes`) and the channel (`run`) of the manager's part. `way-lay.ts` turns a rack into millimetres seen from one face, and `manager-lay.ts` lays the cables. Only the drawing changes. The stored way, its length and the fill stay as they are.

- A cable keeps one depth (column) from opening to opening and one height (layer) along the channel. So only cables in the same column can meet.
- Cables are laid one after another. A place is taken when the whole line keeps the bend radius, has 0.35 mm to the metal of the manager and of the vertical manager, and 0.25 mm to every cable already laid. If not, the next layer, column or opening is tried. This is how rings, hooks and brushes are filled.
- **Fingers and their lid.** In the height of a finger manager no part of a cable lies ahead of the finger tips, so that a lid fits. Every cable goes in between two fingers and out between two fingers or at the end.
- The cables that share finger managers look for their places together (`settle`). Each has a list of ways, the shortest first. One that finds none free takes the way of as few others as it can, and those look again. The ways are made only when they are asked for, and each piece of a way is told of the cables laid near it. Trying another place is then a look at a short list.
- `settle` has a budget: 1.5 million steps for each cable and 48 million at most. A step is about one place looked at. It counts work and not time, so the same cables always lie the same. `layManagers` reports the steps in its second argument.
- Cables left over when the budget is used up, or when the duct is full, pass in front of the fingers and stay clear of each other (`inFront`). If a cable in the duct blocks the only way out of a port, that one comes in front as well.
- The cables that come from furthest away are first and lie deepest, so they leave first. In one opening the first lies behind the next ones.
- Between two ports at one manager a cable is nearly straight when they are close to above each other, and otherwise one drop, one run and one drop. It never goes back the way it came, except up to a bend radius to reach a finger opening. It takes a finger opening near its port, at most 28 mm to the side.
- Two cables with their ports in the same order at both ends don't change places, seen from the front. At rings and hooks, a cable that would have to passes in front of the manager instead, in the same shapes. Only when that is full too may they cross.
- The bend radius is the smallest bend of the cable or its type. Without one it is 4.1 times the diameter, at most 25 mm for copper, 30 for fibre and 35 for a DAC.
- D-rings and hooks hold no cable to one place between them. There a cable turns down right at its port, and the runs lie as one bundle in the rings.
- **Combed bundles** (`comb-lay.ts`): cables that go through D-rings, hooks or no horizontal manager, and up or down the same side between the same two rows of ports, are laid as one flat bundle before all others. They lie in columns behind each other and up to four rows on top of each other. The cable from the port furthest from the side lies deepest, and the rows turn inside each other at the corners. Bundles that share a manager or a stretch of the side get their own columns, the largest first. A bundle that finds no columns is laid cable by cable as above. From the port to its lane a cable may still touch another one where the ports are close.
- From a finger manager up (or down) to the way out of the rack a cable hangs: off level, then into the way out in one curve (`drape` in `manager-lay.ts`). It tries a few such curves, the one that hangs most first. A straight slant costs more than its shorter length saves, so it is left for a cable with no free curve.
- Without a free place in the channel, a cable passes in front of the manager. A cable whose plug is not drawn starts where the end of a plug would be. One for a vertical manager stays on its way there, and from a port at the side it goes straight across. Without a free place there either, it is drawn all the same and may touch other cables, but no metal. That happens when a full 24-port panel uses a 1U manager with a door close in front of it, or when 48 cables leave one end of a 2U finger manager.
- A brush takes the ways between a port on the front and one on the rear. The cable drops from its port and goes in at its own place, never below the opening. It moves sideways only behind the plate: in one long line when no cable of the brush has to cross it, and otherwise at one of two heights, by direction, and then lower to its rear port. So cables that cross pass over each other.
- Managers without openings in their model, and ways with other hops, keep the squared run.
- It runs in a web worker (`lay-worker.ts`, `laid-ways.ts`). Until it answers, these cables are not drawn. 24 patch cables in one finger manager take under 1 s, 32 cables through two of them about 3 s, and 144 cables in a full cabinet about 4 s. The last 12 results are kept while the page is open.
- Known to the solver are managers, vertical managers and the plugs of the cables it lays. Loops, cables without a horizontal manager and the rest of the gear are not.

## Cabinets {#cabinets}

`din.py`. A cabinet is a model of its own and not a rack of another height, because its places are millimetres on a rail and not units.

- A rail is placed by its left end and its middle line, in tenths of a millimetre from the top left corner of the plate. Its profile gives the height it takes. The heights of the Siemens rails are from their data sheets.
- Rails are written as one set with their cabinet and are one entry in its change log. Two rails can then change places in one save.
- Wiring ducts are written the same way (`cabinet_ducts.py`), from their top left corner. What a device on a rail covers is worked out from its type, so a duct, a rail, a placement and a new size of a type are all checked against the others.
- Cable holes are written the same way (`cabinet_holes.py`), and placed by their middle on the outside of the cabinet.
- An arrangement is also checked as a whole, so that devices can change places. At most 500 at a time.
- Placing a device, making a rail shorter and changing the size of a type lock the rail. The second of two at the same time is checked against the first.
- A sync never deletes a rail, and leaves one alone that its devices would no longer fit on.
- In 3D a rail is 7.5 mm deep for TS 35, 5.5 for TS 15, 15 for G 32 and 16 for the S7 rails. A device without a depth is drawn 90 mm deep. Models that Danbyte makes aren't drawn in a cabinet.
- On a floor plan, a cabinet without an outer size is the plate plus 50 mm, and 200 mm deep.
- The cables in an open cabinet are worked out in the browser (`cabinet-lay.ts`), each time it opens, and not stored. The ways are the ducts, the free strips between the rails and the two sides of the plate. A cable takes the shortest of them, goes into a slotted duct through a slot (12.5 mm apart), and has its own lane beside the others, as in a tray (`tray-lay.ts`).
- A port without a marker on the photo or the 3D model is drawn near the lower edge of its device.
- In a room the closed cabinet draws no cables. The room's run and the one inside meet in the same cable hole (`roomCabinetEntries`): the one nearest to the tray that the cable uses, or to its other end.
- Far off, the walls of a slotted duct are drawn whole.

## Tests

`api/tests_rack_*.py`, `api/tests_racktype_import.py`, `api/tests_elevation_pdf.py` and `api/tests_cable_ways.py`. For cabinets, `api/tests_cabinets.py` and `api/tests_din_*.py`.
