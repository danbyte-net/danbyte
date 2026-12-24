---
icon: lucide/server
---

# Devices

A device is one physical box: a switch, a router, a server, a PDU. It has interfaces and other ports, addresses and a place in a rack,
a cabinet or a room. Find them under **DCIM → Devices**.

| To | See |
|---|---|
| Make the models you pick from | [Device catalog](device-catalog.md) |
| Add ports and parts, many at once | [Ports and parts](components.md) |
| Use the front panel and the 3D model | [Panel and 3D model](device-panel.md) |
| Connect cables | [Cabling](cabling.md) |
| Import a list | [Import & export](../features/import-export.md) |
| Use the API | [Devices API](../reference/api/devices.md) |

## Add a device

1. Open **DCIM → Devices → Devices** and press **Add device**.
2. Give it a **Name**. It can be used once in the tenant.
3. Pick the **device type**, its model. **Search** also finds it by part number. If it isn't there, add it to the
   [device catalog](device-catalog.md) first.
4. Pick the **Site**, and fill in what else you know. The name, type and site are enough.
5. Save. The device gets the ports of its type.

You need *add* on devices at that site.

| Field | Worth knowing |
|---|---|
| **Role**, **Platform**, **Status** | Come from your own catalogs. **Software version** can also be [read from the device](../features/lifecycle.md#where-the-running-version-comes-from) |
| **Location**, [**Room**](rooms.md), **Rack**, **Cabinet** | Where it stands. See [Mount a device in a rack](racks.md#mount-a-device-in-a-rack) |
| **Order reference**, **Expected on** | For equipment on order. The **Arrival** filter in the list shows what is due or late, while the status is [Planned](../features/catalogs-and-settings.md#statuses) {: #equipment-on-order } |
| **Warranty end** | See [Support & warranty coverage](../features/support-coverage.md) |
| **Width**, **Height**, **Depth (mm)** | Only when it differs from the type. Used on floor plans and in 3D {: #size } |
| **Icon**, **Topology card** | How it looks on [floor plans](../features/floor-plans/equipment.md#icon-tiles) and the [topology map](../features/topology/diagram.md#card-lines) |
| **Local context data** | JSON for templates, for this device only. It wins over every [config context](../features/config-contexts.md#local-context-data) and isn't copied with a clone {: #local-context-data } |
| **PRTG** | While PRTG is on: follow the policies, always monitor, or never. See [PRTG](../features/prtg/register.md#registering-devices-and-vms) |

### Many devices at once {#adding-many-devices-at-once}

Write a range in the name. `sw-[1-10]` makes sw-1 to sw-10, and `sw-[01-10]` makes sw-01 to sw-10. The button shows how many you will make, at
most 128.

All other fields are the same for all of them. Leave out what belongs to one device: rack position, serial number, asset tag and
addresses. If one can't be made, none are.

### Which fields the form has {#built-in-fields}

An administrator chooses this under **Settings → Devices & maps → Devices → Device fields**.

| Shown from the start | Hidden from the start |
|---|---|
| Comments, location and room, latitude and longitude | Cluster, airflow, cooling |

Hiding a field keeps what is filled in. For something else, add a
[custom field](../features/tags-and-custom-fields.md).

## Pick a device {#picking-a-device}

Where a form asks for a device, type a part of its name, serial number, asset tag or description. The sliders button opens a search by tag,
type, role, status, site and region. A region includes the regions in it.

## The device's page {#the-device-page}

![The page of a switch: facts on the left, its panel, port use and cables on the right](../assets/devices/device.png)

| Tab | What it has |
|---|---|
| **Overview** | Facts, the panel, port use, software and place in the rack. Problems from monitoring come first |
| **IPs** | Every address the device uses. **Assign IP** adds one that exists, **Add IP** a new one |
| **Components** | [Ports and parts](components.md) |
| **Monitoring** | Checks, sensors, SNMP and services |
| **Connections** | Routing, [dependencies](dependencies.md), [flows](../features/application-flows.md) and [I/O systems](stations.md#io-systems) |
| **Software** | Installed [applications](../features/applications.md), packages, vulnerabilities and config |
| **Access** | [Logins](../features/device-access.md), [certificates](../monitoring/certificates.md) and host keys |
| **Records** | Contacts, documents, planning, journal and change log |

Tabs with nothing in them can be hidden. [Pin the ones you use](../features/detail-tabs.md#pin).

A member of a switch stack shows its [virtual chassis](virtual-chassis.md) in the header, and a module of a PLC its
[station](stations.md).

### Addresses while you edit {#edit-ips}

The edit form also has the addresses. **Add IP** opens the address form and brings you back to what you were typing.

### Images {#images}

**Documents** also holds photos. **Add image** uploads one. It needs *change* on the device. Racks, sites and locations have the same.

### Port use {#port-utilization}

The **Port utilization** card shows how many ports are connected, reserved and free. All devices are under **DCIM → Connections → Port
utilization**, and an [alert rule](../monitoring/alerts.md#alert-rules) can tell you when one runs out.

#### What counts as a port {#what-counts-as-a-port}

| Counted | Not counted |
|---|---|
| Physical interfaces, also management, disabled and wireless ones | Virtual interfaces, LAGs, loopbacks and tunnels, unless **Count virtual interfaces as ports** is on under **Settings → Devices & maps → Devices** |
| Front ports of a patch panel | Rear ports |
| | Interfaces with the status *Not present* or *Decommissioning* |

A port is reserved when it has a planned cable or a [reservation](cabling.md#port-reservations). When a cable is in it but isn't in
Danbyte, choose **Mark connected**. It counts as connected until the cable is added.

## Print or export {#spec-sheet}

**Export** on the device's page has:

- **Spec sheet**: a datasheet, a list of the hardware, or both. See [Spec sheets](../features/reports.md#spec-sheets).
- **PDF report…**: the sections you choose. See [PDF reports](../features/reports.md).

## Delete a device {#deleting-a-device}

Press **Delete** on its page, or tick several in the list. A list first shows what goes and what is kept because it is in use.

!!! warning
    The device's interfaces are deleted with it, and its addresses are no longer assigned to anything.

With PRTG on, you can also remove it there. See
[Deleting and retiring](../features/prtg/retire.md).

How it works inside: [Devices: how it works](../architecture/devices.md).
