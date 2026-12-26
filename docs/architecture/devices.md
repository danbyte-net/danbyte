---
icon: lucide/server
---

# Devices: how it works

How the [device](../dcim/devices.md) pages are built, with the numbers and the reasons. For developers of Danbyte.

## The page loads in steps

Opened from the list, the header and the facts come at once from the row that is already there. `GET /api/devices/<id>/` then adds the numbers on the tabs. The larger cards load each on their own, and a tab loads when it is opened.

All tab numbers come from the one query that reads the device. The list answers 0 for them. The compliance mark reads the status of this device and not of the whole tenant.

Tab and sub-tab are in the address (`?tab=components&sub=power`), so that a link opens the same place. An unknown value opens the default tab.

## Names with a range

`api/name_range.py` and `lib/name-range.ts` do the same. It is on the server so that a form, a script and an import mean the same by `Eth[1-4]`. A range that can't be used is refused. A name is never stored with its brackets.

- One range in a name, counting up, at most 128 (`RANGE_CAP`).
- A leading zero sets the width.
- `bulk-create` for devices makes all or none. Ports are made one at a time, and those before a failure stay.
- A front port in a range also steps its strand. Two may not share one.

## Fields that can be hidden

Common fields such as airflow are real fields and not custom fields, because other parts use them: airflow draws the cones in 3D, cooling decides which rack a device fits in. An administrator hides those that a team doesn't need. Hiding is
only for the form. A hidden value still counts.

A field left blank takes its value from the device type. The one in use is served as `effective_*`.

## Counting ports {#counting-ports}

`api/port_utilization.py` is the only place that counts. The card, the list, the cable picker, the spec sheets and the alert rules all read from it, so that they can't disagree.

- Physical interfaces and front ports count. Rear ports never do: they are the back of the ports the front already counts, so a panel with 24 ports would read 48.
- Virtual interfaces don't count unless the setting says so. A switch with 48 ports and 100 VLAN interfaces would otherwise look almost empty.
- Management and disabled ports count, because they are real ports.
- *Marked connected* counts as connected and is also reported alone, so that the number shows what isn't documented yet.

The page for all devices reads stored counts, one row for each device, so that it can sort and filter in SQL. How they are kept up to date is in [Data model: stored list summaries](data-model.md#stored-list-summaries).

## The panel

| Module (in `frontend/src/lib/`) | |
|---|---|
| `faceplate-geometry.ts`, `faceplate-layout.ts` | Sizes and places of the ports |
| `faceplate-colors.ts`, `speed.ts` | Colors |
| `port-label.ts` | The text on a port |

- The drawing uses real millimetres on a bar of one unit: an SFP cage is narrower than a QSFP, and an RJ45 is taller than both. Odd numbers are on top and there is a gap after twelve, as on most switches.
- **The speed scale is always complete**, from under 100M to 400G and more. It is a scale, and must mean the same on every page. A scale with only the speeds in use was tried. Two speeds then filled the bar and it looked like another
  control.
- The list of hardware statuses shows only those in use, because it is a list and not a scale.
- What SNMP reports is drawn over the port and never written to it. The record is the source of truth.
- A photo's markers name the templates of the device type. `api/face_ports.py` finds the real port: by its key, by its exact name, then without regard to case.
- The text on a port is made smaller until it fits. Five characters can still be read on a dense switch.
- **Show the interface prefix** is off by default, because it makes the panel of a dense switch wider than its card.

## The 3D model

The device's own model wins over the type's, and the type's over one made by Danbyte. A model made by Danbyte is offered but never shown first.

- **Front**, **Rear** and **Top** have no perspective, so that all ports in a row look the same. Turning away from them keeps it so: changing in the middle of a drag would make the picture jump.
- A free port draws nothing until you point at it. The model's own cage already shows it.
- A mapping of the device's own replaces the type's completely.
- Lights are read every 30 seconds in one call for all devices (`api/led_state.py`), at most 500. What a light shows is set on the type. A light that depends on SNMP goes out after three missed polls.
- Moving around works as in [the 3D room](floor-plans.md#the-3d-room).

**Locate** stores until when the light is on: 30 minutes, at most 480. Nothing is written when the time is up, it is only compared. It doesn't change `updated_at` and runs no save signals (`api/led_state.py`).

## Deleting

A shared step first lists what is deleted and what stops it (`bulk-delete/`). More than 1,000 rows run in the background.

## Tests

`api/tests_port_utilization.py`, `api/tests_led*.py` and `api/tests_device*.py`. In the frontend, the tests lie beside each module in `lib/`.
