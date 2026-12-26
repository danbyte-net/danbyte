---
icon: lucide/git-compare
---

# SNMP: compare and accept

After each reading, Danbyte compares the device with what you documented. A difference is called *drift*. You decide for
each one.

## Go through the differences {#drift-and-reconciliation}

Open the device's **Monitoring → SNMP** tab. The differences are under **Drift**. Press the check mark to accept one, or
the cross to hide it until the next reading.

![The SNMP tab of a switch: its interfaces with the learned MAC addresses, and two differences under Drift](../../assets/monitoring/snmp-differences.png)

| Difference | Accepting it does this |
|---|---|
| Device name | Takes the name the device reports |
| Serial number | Takes the serial number. Only [Zabbix](../../monitoring/zabbix.md) and [PRTG](../prtg/matching.md#inventory-drift) report one |
| New interface | Adds it |
| An interface is different | Takes its MAC address, status, VLAN or speed |
| LAG member | Puts the port in the LAG, or takes it out |
| Discovered IP | Adds the address to the interface |
| Not seen on the device | Nothing to accept. The device doesn't report this interface any more |

You need *change* on the device. Only accepting writes anything. Danbyte never deletes an interface by itself.

`1G` and `1 Gbps` are the same to Danbyte, and so are `00:11:22:33:44:55` and `0011.2233.4455`.

### All at once {#sync-from-snmp}

**Sync all** on this tab, or **Sync from SNMP** above the interfaces, accepts everything on the device: new interfaces,
their VLANs, speeds and MAC addresses, LAGs, and all addresses that fit in a prefix. It leaves the device's name alone.
It tells you how many addresses were left out because no prefix has them.

### All devices {#fleet-wide-drift-view}

**Config drift** in the menu has a tab **SNMP drift** with every device that was read.

1. Tick the devices, or press **All devices**.
2. Press **Poll**, **Refresh MACs** or **Sync from SNMP**.

It runs in the background, for up to 5,000 devices at a time. *Sync* uses the last reading and asks first. Devices you
may not change are left out.

## Where you see a difference {#drift-markers}

A difference has an amber mark: on the interface in the lists, on the device in the list of devices, on the photo
faceplate and in 3D.

Prefixes and addresses have no mark. An address that is missing shows on its interface.

## Two names for one port {#interface-linking}

You wrote `Ethernet 1`, but the switch calls it `eth0`. Danbyte then shows one new and one missing interface.

1. On the row of the new interface, press **Link to…**.
2. Choose your port.

Both rows are gone after the next reading, and the port has a mark `↔ eth0`. Click the mark and choose **Unlink** to
undo it.

If `eth0` is also an interface in Danbyte, delete or rename that one first.

## A port that is never reported {#drift-exclude}

Some ports are real but never in SNMP, for example a server's network cards behind its BMC. Press **Exclude** on the
row. The port is then never compared and never changed by a sync. Undo it on the interface's form.

## Link aggregation {#lag-discovery}

A new LAG has the mark `LAG` and gets the right type when you accept it. Accept the LAG before its members. If the LAG
in Danbyte has the type of a physical port, correct that first.

## What is imported {#what-is-imported}

An administrator of the tenant sets these under **Settings → Monitoring → SNMP → SNMP discovery**. All are off from the
start.

| Setting | Turn it on when |
|---|---|
| **Never add interfaces** | You make all interfaces yourself. SNMP then only updates them |
| **Skip VLANs without routing** | A Cisco switch lists every VLAN as an interface. SVIs still come in |
| **Import ports of missing stack members** | You want ports of stack members that aren't installed |
| **Use the MAC address of the connected device** | The MAC on a port should be the one of the device behind it. Only when the port has learned exactly one |

- Loopbacks, tunnels and VLAN interfaces come in as virtual, so they don't count as ports.
- The VLAN of a port is looked up by its number. If there is none, it is made.
- Loopback, link-local and multicast addresses are never imported.

### Which VRF an address goes in {#discovered-ip-vrf}

The first one that is set is used:

1. The VRF of the interface
2. **Discovered-IP VRF** on the device
3. The same on its role, its device type or its site
4. **Default VRF for discovered IPs** in the settings

The address then goes in the smallest prefix of that VRF that holds it. If there is none, it isn't added. An address in
another VRF is left alone.

## Find the switch port of an address {#switch-link-suggestions}

Danbyte also suggests which switch port each IP address is behind. It combines the switches' MAC tables with the ARP
tables of routers. Accept a suggestion as any other difference.

If your switches don't route, name your routers and firewalls under
**Settings → Monitoring → SNMP → Switch port suggestions**. [Uplinks](macs.md#uplinks) never get a suggestion.
