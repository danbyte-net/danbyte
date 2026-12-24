---
icon: lucide/circuit-board
---

# Stations

A station is a PLC and its modules in the order of their slots: the CPU, the power supply and the I/O modules. Each module stays a [device](devices.md) with its own serial number, firmware and place in a
[cabinet](cabinets.md). Find stations under **DCIM → Devices → Stations**.

![A station: a power supply, the controller and four I/O modules in slots 0 to 5](../assets/cabinets/station.png)

## Create a station

1. Press **Add**, or **New station** on the page of the CPU.
2. Pick the **Controller**, the CPU or the interface module.
3. Check **First slot**. S7-1500 and ET 200SP start at 0, and S7-300 at 1.
4. Press **Create**.
5. On the station's page, press **Add module**. Choose **New device** or **Existing device**, then the **Type** and the **Slot**.

You need *add* on stations. Adding a module also needs *add* or *change* on devices.

A new module is named after the station, such as *Line-2-PLC-S3*, and hangs right of the last one on the rail if there is room. All modules are at the controller's site.
{ #add-modules }

## The station's page {#the-station-page}

**Front** draws the modules as they hang, **Schematic** shows a block for each slot with its inputs and outputs, and **3D** shows them in 3D.

- Drag a module to another slot, or select it and press ++alt+left++ or ++alt+right++.
- Click a module for its facts. **Take out** makes it a normal device again. The controller can't be taken out: pick another first.

### When the rail and the slots differ {#when-the-rail-disagrees}

| You see | Do this |
|---|---|
| Split across 2 rails | Nothing, if it is so in the cabinet |
| N not on the rail | [Mount](cabinets.md#mounting-devices) the modules |
| Rail order differs | **Match rail** changes the slot numbers. **Rearrange rail** moves the modules |

### Inputs and outputs {#io-on-device-types}

The number of digital and analog inputs and outputs, and the voltage, are on the device type under **I/O**. It is shown for types with a DIN rail profile.

## I/O systems {#io-systems}

An I/O system lists the devices that a controller talks to over one bus, such as PROFINET, PROFIBUS, EtherNet/IP or Modbus TCP.

1. On the station's page, open **I/O systems** and press **Add I/O system**. On a device, choose **More → I/O systems**.
2. Fill in **Name**, **Protocol** and **Number**, as in the PLC project.
3. Press **Add I/O device**, and pick the device. For a remote station, pick its interface module.
4. Fill in its number and name. **Add another** goes on with the next number.

| Number | PROFINET name | Device | Station |
|---|---|---|---|
| 1 | `et200sp-line2-a` | ET200-A-IM | Remote A |
| 2 | `g120-conveyor` | DRV-07 | |

- A device, a number and a name can each be used once in an I/O system.
- A PROFIBUS address is 0 to 126.
- A PROFINET name has lowercase letters, digits, hyphens and dots. It has at most 240 characters, and 63 between two dots. It can't look like an IP address or like `port-001`.
- All devices must be at the controller's site.

**Remove** takes a device off the list. The device stays.

## Where else you see it {#elsewhere}

A module says **Slot 3 of Line-2-PLC** on its page. The devices list has the columns **Station** and **Slot**. The modules have a frame in the [cabinet](cabinets.md#the-plate), and are one card on the
[topology map](../features/topology/diagram.md#plc-stations).

## Move or delete {#deleting}

A station moves with its controller. A rack or a delivery that would take only some of its modules to another site is refused.
{ #moving-to-another-site }

Deleting a station or an I/O system keeps all devices. When the controller is deleted, the station stays without one until you pick another.

## Permissions

| To | You need |
|---|---|
| Add, change or delete a station | *add*, *change* or *delete* on stations |
| Add, move or take out modules | also *add* or *change* on the devices |
| Change an I/O system and its devices | *change* on I/O systems |

What you may not view reads **Hidden**.

Use the API: [Stacks and stations API](../reference/api/stacks-and-stations.md#stations). How it works inside: [Stacks and stations: how it works](../architecture/stacks-and-stations.md#stations).
