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
  below. Where every module is on one rail in slot order, the real offsets
  are kept, so a gap on the rail is a gap here. Otherwise the modules are
  packed side by side, with a missing slot number drawn as a gap.
- **Schematic** - one block per slot, coloured by the module's role, with its
  I/O summary (for example `16 DI 24 V DC`).
- **3D** - the cabinet in 3D, cut to the station's modules, without its door.
  A station that hangs in no cabinet, or across several, has no 3D view.

Hover a module for its type, order number, serial, firmware and I/O. Click it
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
  modules apart. See [PLC stations](../features/topology.md#plc-stations).
- **Search** finds stations by name, description and controller, and a
  device by its station's name.

## I/O on device types

A device type has an **I/O** section (shown for DIN-rail types): the counts of
digital inputs (**DI**), digital outputs (**DQ**), analog inputs (**AI**) and
analog outputs (**AQ**), 0 to 1024 each, and the **Voltage** as text. A type
without its own falls back to its model pack's `meta.io` (see
[model packs](model-packs.md#meta)), which shows faintly in the form.

## Deleting

Deleting a station leaves its modules as plain devices, without a station or
slot; each release is in the device's change log. Deleting the controller
leaves the station without one until you pick another.

## Permissions

Stations are an object type of their own (`station`). A permission limited
to sites limits stations by their controller's site. Moving, adding or
taking out modules changes devices, so it also needs the right to change
(or add) those devices.

## API

| Endpoint | What |
|---|---|
| `/api/stations/` | Stations. Filters: `site`, `controller`, `search` (name, description, controller name, custom fields). |
| `POST /api/stations/{id}/add-module/` | Create a module: `device_type_id`, `name`, optional `role_id`, `status_id`, `slot`. Answers `{device: {id, name, slot}, placed, note}`. |
| `POST /api/stations/{id}/reorder/` | `{order: [device ids]}`, every member once: the slots in this order. |
| `POST /api/stations/{id}/match-rail/` | Renumber the slots in rail order. |
| `POST /api/stations/{id}/rearrange-rail/` | Move the modules on the rail into slot order. |
| `/api/devices/?station={id}` | A station's devices. |
| `/api/topology/?collapse_stations=0` | The map with each station's modules as their own cards; by default they are folded into the controller's (`station.module_count`, `modules`, `inner`). |
| `/api/device-types/?din_profile=ts35` | Types that mount on a rail profile. |

A station is written with `name`, `controller_id`, `controller_slot`,
`first_slot`, `description`, `comments`, `tag_ids` and `custom_fields`, and
read back with `controller` (`{id, name, slot}`), `site`, `member_count` and,
on the detail, `members` and `layout` (`placed`, `rails`, `cabinets`,
`loose`, `order`, `rail`). A device is moved into a station with
`station_id` and `station_slot`, and reads back `station`
(`{id, name, slot, is_controller}`). A device type's `io` is
`{di, dq, ai, aq, voltage}`; `io_effective` adds the pack's fallback and a
`summary`.
