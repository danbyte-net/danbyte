---
icon: lucide/circuit-board
---

# Stacks and stations API

The endpoints behind [virtual chassis](../../dcim/virtual-chassis.md) and [stations](../../dcim/stations.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page
has the rules that one can't say.

## Stacks

| Call | What it does |
|---|---|
| `/api/virtual-chassis/` | The stacks. `bulk-update/` takes `domain`, `description` and tags |
| `GET /api/devices/<id>/stack-links/` | The stack ports of a device whose cable is only drawn, with the far end |

- A device joins a stack with `virtual_chassis_id`, `vc_position` (0–255) and `vc_priority`. The answer has `vc_renamed_interfaces`, the number of ports that were renamed.
- The master must be a member.

## Stations {#stations}

| Call | What it does |
|---|---|
| `/api/stations/` | `name`, `controller_id`, `controller_slot`, `first_slot`. Filters `site`, `controller` |
| `POST /api/stations/<id>/add-module/` | `{"device_type_id", "name", "role_id", "status_id", "slot"}`. `placed` says whether it got a place on the rail, and `note` why not |
| `POST /api/stations/<id>/reorder/` | `{"order": [device ids]}`, with every module once |
| `POST /api/stations/<id>/match-rail/`, `rearrange-rail/` | Slots after the rail, or the rail after the slots |
| `GET /api/stations/<id>/models/` | The 3D models of its modules |
| `/api/io-systems/` | `name`, `controller_id`, `protocol`, `number` |
| `/api/io-devices/` | `io_system_id`, `device_id`, `device_number`, `device_name` |

- A device joins a station with `station_id` and `station_slot`, 0 to 999.
- `protocol` is `profinet`, `profibus`, `ethernet_ip`, `modbus_tcp` or `other`.
- `controller` is `null` with `controller_hidden: true` when you may not view it.
- The `io` of a device type is its own. `io_effective` also uses that of its model pack.
