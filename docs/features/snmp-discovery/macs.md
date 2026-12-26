---
icon: lucide/fingerprint
---

# SNMP: MAC tables

A switch knows which MAC addresses are behind each port. Danbyte reads that table with every poll, and keeps when each
address was first and last seen.

To find one address, use the [search](../../ipam/mac-addresses.md#where-is-this-mac).

## See the addresses on a port {#learned-macs-ui}

Open the switch's **Monitoring → SNMP** tab, or **Components → Interfaces**. The column **Learned MACs** has them, with
IP address and name when Danbyte knows them. **+N more** shows all of a port.

An uplink shows only a number. Click it to see the addresses and where each really is.

### Read the whole table {#refresh-macs}

**Refresh MACs** reads the whole table now. Use it on large switches: **Poll now** stops after 15 seconds. You need
*change* on the device.

If the line under the table says **partial**, the reading stopped early. New addresses are added, but none are marked as
gone. Point at the mark for the reason.

## Uplinks {#uplinks}

An uplink has the addresses of the whole network behind it, so a device is never placed there while another port reports
it. A port is an uplink when:

1. **Uplink** on the interface says **Always**.
2. Its neighbour is a switch or router. An IP phone doesn't count.
3. It is a LAG, or a member of one.
4. It has more addresses than **Uplink if more than**, 4 from the start.

With **Never** on the interface it isn't one, whatever the rest says. Point at **Uplink** to see why a port is one.

## Where an address is {#mac-location}

The **Location** of an address is a port that isn't an uplink. If several switches report it, the newest sighting and
the port with the fewest addresses win.

*Behind uplink* means that no switch Danbyte reads has it on a normal port. There is probably a switch behind that port
that Danbyte doesn't read.

## Settings {#mac-settings}

An administrator of the tenant changes these under **Settings → Monitoring → SNMP → MAC tracking**.

| Setting | Default | |
|---|---|---|
| **MAC addresses shown per port** | 4 | 0 shows all |
| **Uplink if more than** | 4 | 0 turns this rule off |
| **Ports with a switch as LLDP neighbour are uplinks** | On | |
| **Delete MACs not seen for** | 30 days | 1 to 365 days. Also for ARP entries |
| **Poll devices every** | Off | 15, 30 or 60 minutes |

!!! note "Privacy"
    A month of which address was on which port, with its IP address, is close to personal data in an office. Set
    **Delete MACs not seen for** as low as you can. Users only see switches they may view.

## A VLAN is missing {#mac-vlans}

Some switches, such as Cisco, have one table for each VLAN. The SNMP profile's **MAC table per VLAN** decides:

| Choice | Reads |
|---|---|
| **Auto** | The tables, when the switch lists them |
| **Always** | The tables, also when it doesn't list them. It uses the VLANs on the device's ports in Danbyte |
| **Off** | Only the normal table |

With SNMPv3, the switch must allow it: give the group `context vlan- match prefix`. A reading takes at most 128 VLANs
and 120 seconds. The [API](../../reference/api/snmp.md#profiles) can change both.

## What is kept {#mac-history}

- The switch's own addresses, multicast and broadcast are left out.
- When an address moves, the old port keeps a row marked *Gone* until it is deleted.
- Learned addresses aren't in the change log, and make no MAC objects.
