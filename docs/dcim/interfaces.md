---
icon: lucide/workflow
---

# Interfaces

Interfaces are the network ports of a device. They have addresses, VLANs and cables. You find them on the **Interfaces** tab of a device, and all of them under **DCIM → Ports → Interfaces**.

## Add an interface

A new device already has the interfaces of its [type](device-catalog/components.md). To add one:

1. On the device's **Interfaces** tab, press **Add interface**.
2. Fill in **Name**, such as `Gi1/0/1`. It can be used once on the device.
3. Pick the **Type**, and set VLANs under **Switching** if you want.
4. Save.

You need *add* on interfaces.

### Add many interfaces at once {#add-many-interfaces-at-once}

Write a range in the name: `eth[0-47]`, or `Gi1/0/[01-48]` to keep the zero. On **Add interface** it makes at most 128, all with the same fields. **Bulk add** is for more: it only sets speed, MTU, VLAN and tags, and skips names that
exist.

## Fields worth knowing

| Field | |
|---|---|
| **Type** | A fixed port such as `1000BASE-T`, or the cage such as SFP+ for a port that takes transceivers. See [Types](type-taxonomy.md) {: #interface-type } |
| **Label** | What is printed on the device |
| **802.1Q mode** | **Access**, **Tagged (trunk)** or **Tagged (all VLANs)** |
| **Speed** | Pick one, or type your own. A number alone is read as kbit/s, so `1000000` becomes `1G` {: #speed } |
| **Status** | *Not present* and *Decommissioning* don't count as ports |
| **Management only** | For the management port |
| **Mark connected** | A cable is in it, but isn't in Danbyte yet |
| **Reserved** | [Keeps the port free](cabling.md#port-reservations) |
| **Uplink** | See below |
| **Stack port** | For a data port that a [stack](virtual-chassis.md#auto-connect) uses, as with VSF |
| **Combo group** | The same text on two connectors that share one port, such as RJ45 and SFP. Only one can be on {: #combo-shared-ports } |

LAGs, subinterfaces and bridges are on [Virtual interfaces and LAGs](virtual-interfaces.md).

### Uplink {#uplink}

An uplink goes to other network equipment. Danbyte doesn't place hosts on it. **Automatic** decides by the [rules for uplinks](../features/snmp-discovery/macs.md#uplinks). Choose **Always** or **Never** when it is wrong, for
example **Never** for a server with a bond. The interface's page says what was decided and why.

## Edit many at once

Tick the rows and press **Edit**. Fields on **Keep current** don't change. See [Ports and parts](components.md#edit-many-at-once).

## Reset an interface {#reset}

**Reset** puts an interface back to the values of the [device type](device-catalog/components.md), like `default interface` on a switch. On the interface's page it is under **More**. For several, tick them on the device's
**Interfaces** tab and press **Reset**. You first see what changes.

| | |
|---|---|
| **From the device type** | Type, description, enabled, management only, PoE, combo group, stack port |
| **Cleared** | Speed, duplex, MTU, 802.1Q mode, VLANs, VRF, LAG and its bond settings, bridge, LACP, MACsec, EVPN multihoming uplink |
| **Stays** | Cable, IP addresses, MAC address, name, label, status, tags, custom fields, uplink |

It only changes Danbyte, not the device. An interface that you added yourself isn't in the device type, so it can't be reset. The change log has the old values.

You need *change* on interfaces.

## The interface's page {#the-interface-detail-page}

| Tab | What it has |
|---|---|
| **Overview** | Facts, the connection to the far end, the transceiver |
| **IP addresses** | Its addresses. See [IP addresses on interfaces](ip-assignment.md) {: #attaching-ip-addresses } |
| **MACs** | What the switch learned on this port |
| **Trace** | The whole connection |
| **Sensors** | The [PRTG sensors](../features/prtg/sensors.md#where-sensors-show-up) of this port |

On a port for transceivers, **Set** records which one is in it. See [Transceivers](inventory.md#transceivers).

### MAC addresses on a port {#macs-tab}

The **MACs** tab is there when the device [reads its MAC table](../features/snmp-discovery/macs.md). It lists each address with its vendor, VLAN, IP address and name.

- **Present** is on the port now. **All** also has those that are gone, for as long as the tenant keeps them.
- **Stale** means that the switch hasn't been read for a day.
- On an uplink, the list has the addresses behind it, and **Location** says where each really is.
- **Refresh MACs** reads the whole table of the device again. It needs *change* on the device.

## Interfaces of a VM {#vm-interfaces}

A virtual machine has interfaces with a VLAN mode, VLANs and a VRF. They have no cable, LAG or parent. See [Virtual machines](../features/virtual-machines.md).

Use the API: [Cables and interfaces API](../reference/api/cabling.md#interfaces).
