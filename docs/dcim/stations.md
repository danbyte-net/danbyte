---
icon: lucide/circuit-board
---

# Stations

A **station** is a PLC and its modules in slot order: a controller (a CPU, or
an interface module heading remote I/O), the power supply in front of it and
the I/O, communication and technology modules after it. Each module stays an
ordinary [device](devices.md) with its own serial number, firmware, ports and
place in a [cabinet](cabinets.md); the station records which modules belong
together and in which slot each sits. Stations are vendor-neutral: S7-1500,
ET 200, CompactLogix, Modicon and the rest are all a controller and numbered
slots.

## Create a station

1. Open **DCIM → Devices → Stations** and click **Add**, or open the
   controller's device page and click **New station** in its **Station** card
   (shown for a device on a DIN rail).
2. Pick the **Controller**. The name fills in from it until you type your own.
   A controller that already heads another station is flagged before you
   save.
3. **First slot** is where numbering starts: `0` (the default, where the
   power supply takes slot 0) or `1`.
4. **Controller slot** follows the first slot (first slot + 1, after the power
   supply) until you change it.
5. Add notes, tags and custom fields as on any object, then **Create**.

The controller joins the station in its slot. Every module must be at the
controller's site; a module with no site takes the controller's.

## Add modules

On the station page, click **Add module** (in the toolbar, or the dashed slot
at the end of the strip). Everything is prefilled; pressing Enter is enough:

- **New device** creates the module. The **Type** list offers only types that
  mount on the station's rail profile (when its modules share one rail), and
  starts at the type of the last module. The **Name** is `<station>-S<slot>`,
  the **Slot** is the next one after the last module, and the **Role** is the
  last module's. A name that is taken is flagged as you type. The device is
  made at the controller's site and location and, when the modules hang on one
  rail, placed on it right of the last module. If it does not fit there, it is
  created off the rail and the toast says why.
- **Existing device** adds a device from the controller's site in the slot
  given.

A device's edit form also has a **Station** section (shown where the site has
stations) with the station and the slot; a blank slot takes the next free
one.

## The station page

The **Overview** draws the station three ways:

- **Front** - the modules as they hang, at true scale, with their photos and
  live ports as the cabinet plate draws them. Slot numbers sit above each
  module; its name, a **Controller** badge for the controller, and its status
  below. When one of them is wider than its module, none are written: hover a
  module, or read the **Slots** table. Where every module is on one rail in slot order, the real offsets
  are kept, so a gap on the rail is a gap here. Otherwise the modules are
  packed side by side, with a missing slot number drawn as a gap.
- **Schematic** - one block per slot, coloured by the module's role, with its
  I/O summary (for example `16 DI 24 V DC`).
- **3D** - a station whose modules all hang in one cabinet shows that cabinet,
  cut to them, without its door. Any other station is drawn by itself: its
  modules side by side in slot order on a mounting rail, true to size, an
  empty slot as a gap. Each module is its type's
  [3D model](device-catalog/3d.md#3d-models), or a plain body with its front photo. Drag
  to turn it, scroll to zoom; **Front** and **Rear** look straight at it, and
  **PNG** saves the view.

Hover a module for its status, type, order number, serial, firmware and I/O. Click it
for a panel with the same facts, **Open device** and **Take out**.

**Drag** a module sideways to move it to another slot; the slots are
renumbered in the new order, keeping the numbers already used (gaps stay
gaps). **Undo** is on the toast. From the keyboard, focus a module and press
Alt+Left or Alt+Right.

The **Slots** table below lists every module with its slot, type, order
number, serial, firmware, status, role, I/O and rail position, with **Edit**
and **Take out** per row. The controller cannot be taken out: give the
station another controller first.

### When the rail disagrees

Above the drawing, notices say where slot order and placement differ:

| Notice | Meaning |
|---|---|
| Split across 2 rails (or cabinets) | The modules hang on more than one rail. |
| N not on the rail | Some modules are not placed on the station's rail. |
| Rail order differs | On one rail, but left to right is not slot order. |

With **Rail order differs**, two buttons fix it either way:

- **Match rail** renumbers the slots left to right as the modules hang.
- **Rearrange rail** moves the modules on the rail into slot order, packed
  from the leftmost module. It is refused, with the reason, when they do not
  fit.

## Elsewhere

- **Device page.** The header shows **Slot 3 of Line-2-PLC** (or
  **Controller of …**), linking to the station, and the Overview has a
  **Station** card with the station, slot and role.
- **Devices list.** **Station** and **Slot** columns (hidden until ticked in
  Columns) and a **Station** filter.
- **Cabinet plate.** Each station's modules are outlined on the plate, in
  2D and in 3D, with the station's name on a tab that opens it.
- **Topology.** A station is one card, its controller's, with a
  *Line-2-PLC · 6 modules* line; **Display ▸ Station modules** draws the
  modules apart. See [PLC stations](../features/topology/diagram.md#plc-stations).
- **Search** finds stations by name, description and controller, and a
  device by its station's name.

## I/O systems

An **I/O system** lists the I/O devices a controller talks to over one bus: a
PROFINET IO system, a PROFIBUS DP network, an EtherNet/IP or Modbus TCP scan
list. Each I/O device is an ordinary device with the number and name the
controller knows it by. A remote station joins by its interface module; its
other modules come with the station.

The **I/O systems** tab is on the station page, for the systems its modules
control, and on the device page of a controller. For a device that controls
none yet, open it with **More ▸ I/O systems**.

For example, *Line-2-PLC* runs a PROFINET line with two remote stations and a
drive:

1. On the station page, open **I/O systems** and click **Add I/O system**.
   The controller is filled in. Name it `Line 2`, leave **Protocol** at
   PROFINET, set **Number** to `100` and click **Create I/O system**.
2. Click **Add I/O device**. Pick the interface module `ET200-A-IM`, keep the
   suggested **Device number** `1`, and type `et200sp-line2-a` as its
   **PROFINET name**. **Add another** saves it and goes on with number 2.
3. Add `ET200-B-IM` as `et200sp-line2-b` and the drive `DRV-07` as
   `g120-conveyor`, then click **Add**.

| Number | PROFINET name | Device | Type | Station | Status | Primary IP |
|---|---|---|---|---|---|---|
| 1 | `et200sp-line2-a` | ET200-A-IM | IM 155-6 PN HF | Remote A | Active | 10.20.2.11 |
| 2 | `et200sp-line2-b` | ET200-B-IM | IM 155-6 PN HF | Remote B | Active | 10.20.2.12 |
| 3 | `g120-conveyor` | DRV-07 | CU240E-2 PN | - | Active | 10.20.2.21 |

The Overview of `DRV-07` now has an **I/O** card: *I/O device 3 on Line 2*,
linking to the controller's I/O systems tab.

The rules:

- A device is in an I/O system once, and a number or a name is used once in
  it. Names are compared without case. Number and name may both be blank.
- The I/O system is at its controller's site, and its I/O devices must be
  too. While they share an I/O system, neither the controller nor an I/O
  device moves to another site: not on its form, with its rack or by a
  delivery. A controller with no I/O devices takes the I/O system along.
- A **PROFIBUS address** is 0 to 126.
- A **PROFINET name** has lowercase letters, digits, hyphens and dots, at most
  240 characters and 63 between dots. No part starts or ends with a hyphen,
  and the name can't look like an IP address or a port (`port-001`).

**Remove** takes a device out of the I/O system, and deleting the I/O system
drops the whole list; the devices stay. Deleting a device removes it from its
I/O systems. Deleting the controller leaves the I/O system at its site
without one: open it from search, or from one of its I/O devices, and pick a
new controller at that site under **Edit**. The change log of the I/O system
has each I/O device added, changed or removed.

## I/O on device types

A device type has an **I/O** section (shown for DIN-rail types): the counts of
digital inputs (**DI**), digital outputs (**DQ**), analog inputs (**AI**) and
analog outputs (**AQ**), 0 to 1024 each, and the **Voltage** as text. A type
without its own falls back to its model pack's `meta.io` (see
[model packs](model-packs/format.md#meta)), which shows faintly in the form.

## Deleting

Deleting a station leaves its modules as plain devices, without a station or
slot; each release is in the device's change log. Deleting the controller
leaves the station at its site without one until you pick another there.

## Moving to another site

A station and an I/O system are always at their controller's site and move
with it. A rack move or a delivery that would leave some of a station's
modules behind is refused: send all of them, or take the module out first.

Cancelling or declining a delivery puts devices back where they came from,
except one that has joined a station or an I/O system at the new site since.
It stays there, and the dialog says so.

## Permissions

Stations are an object type of their own (`station`). A permission limited
to sites limits stations by their site, which they keep when the controller is
deleted. Moving, adding or
taking out modules changes devices, so it also needs the right to change
(or add) those devices.

I/O systems are a type of their own too (`iosystem`), limited by their site
in the same way. Adding, changing and removing I/O devices
needs the right to change the I/O system. The site roles hold it where they
hold stations.

A controller, module or I/O device you may not view is not named: it reads
**Hidden**, also in the change log and search. A hidden controller can't be
replaced; **None** means there is none.

## API

| Endpoint | What |
|---|---|
| `/api/stations/` | Stations. Filters: `site`, `controller`, `search` (name, description, controller name, custom fields). |
| `POST /api/stations/{id}/add-module/` | Create a module: `device_type_id`, `name`, optional `role_id`, `status_id`, `slot`. Answers `{device: {id, name, slot}, placed, note}`. |
| `GET /api/stations/{id}/models/` | `{devices: {id: model}}`: the 3D model of each module that has one, as `/api/cabinets/{id}/models/` answers for a cabinet. |
| `POST /api/stations/{id}/reorder/` | `{order: [device ids]}`, every member once: the slots in this order. |
| `POST /api/stations/{id}/match-rail/` | Renumber the slots in rail order. |
| `POST /api/stations/{id}/rearrange-rail/` | Move the modules on the rail into slot order. |
| `/api/io-systems/` | I/O systems. Filters: `controller`, `station` (its controller's), `site`, `protocol`, `search` (name, description, controller name, custom fields). |
| `/api/io-devices/` | The devices in I/O systems. Filters: `io_system`, `device`, `controller`, `search` (names and description). |
| `/api/devices/?station={id}` | A station's devices. |
| `/api/topology/?collapse_stations=0` | The map with each station's modules as their own cards; by default they are folded into the controller's (`station.module_count`, `modules`, `inner`). |
| `/api/device-types/?din_profile=ts35` | Types that mount on a rail profile. |

A station is written with `name`, `controller_id`, `controller_slot`,
`first_slot`, `description`, `comments`, `tag_ids` and `custom_fields`, and
read back with `controller` (`{id, name, slot}`, null without one, or when you
may not view it: then `controller_hidden` is true), `site`, `member_count` and,
on the detail, `members` and `layout` (`placed`, `rails`, `cabinets`,
`loose`, `order`, `rail`). A device is moved into a station with
`station_id` and `station_slot`, and reads back `station`
(`{id, name, slot, is_controller}`). A device type's `io` is
`{di, dq, ai, aq, voltage}`; `io_effective` adds the pack's fallback and a
`summary`.

An I/O system is written with `name`, `controller_id`, `protocol` (`profinet`,
`profibus`, `ethernet_ip`, `modbus_tcp` or `other`), `number`, `description`,
`tag_ids` and `custom_fields`, and read back with `controller` (`{id, name}`),
`controller_hidden`, `site`, `protocol_display` and `device_count`. An I/O
device is written with `io_system_id`, `device_id`, `device_number`,
`device_name` and `description`, and read back with `io_system` (`{id, name, protocol, controller}`) and
`device` (`{id, name, device_type, station, status, primary_ip}`, null when
you may not view it). Both have `bulk-delete/`.
