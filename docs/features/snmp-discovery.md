---
icon: lucide/radar
---

# SNMP

Danbyte can read your switches, routers and servers over SNMP: name, interfaces, VLANs, neighbours and MAC addresses. It
shows what it read beside what you have documented. Nothing you wrote is changed until you accept it.

| To | See |
|---|---|
| Accept what is different, or import all interfaces | [Compare and accept](snmp-discovery/drift.md) |
| See which MAC address is on which port | [MAC tables](snmp-discovery/macs.md) |
| Follow the health of disks, fans and power supplies | [Hardware health](snmp-discovery/hardware.md) |
| Find switches that aren't in Danbyte | [Neighbours](neighbours.md) |
| Use the API | [SNMP API](../reference/api/snmp.md) |

## Read your first device {#poll-a-device}

1. Open **Monitoring → SNMP** and press **Add profile**. Only administrators of the tenant can.
2. Give it a name, choose the **Version** and enter the **Community**, or for v3 the username and keys. Turn on
    **Default profile**.
3. Open a device that has a primary IP, go to **Monitoring → SNMP** and press **Poll now**.

You now see its system details, interfaces, neighbours and ARP table. What differs from Danbyte is in a list on the same
tab.

If it says *Unreachable*, check the community, and that the device allows SNMP from the Danbyte server.

!!! warning "Use SNMPv3, or a community that can only read"
    SNMP v1 and v2c send the community over the network in clear text. Danbyte sends the community, or the v3 login, to
    the address written on the device, and can't check which device answers there. So whoever may change that address
    decides where it goes, an API token included. Danbyte only reads, and never needs a login that can write.

## Profiles {#snmp-profiles}

A profile is a login for SNMP that many devices can use. The community and the keys are stored encrypted and never shown
again. When you edit a profile, leave a field empty to keep the saved value.

A new v3 profile starts with SHA-256 and AES. The device must use the same. Choose `sha` only for a device that can't do
SHA-256.

!!! warning "Don't use MD5 or DES"
    Both are old and weak. Choose them only for a device that has nothing better.

### Which profile a device uses {#credential-hierarchy}

Set a profile where it fits. The first one that exists is used:

1. The device
2. Its role
3. Its device type
4. Its location, or a location above it
5. Its site
6. The default profile

If the tenant has only one profile, that one is used. Else Danbyte doesn't guess, and the device isn't read. The
device's **SNMP** tab says where its profile comes from.

## Read all devices regularly {#scheduled-polling}

An administrator of the tenant sets **Poll devices every** under **Settings → Monitoring → SNMP → MAC tracking**, to 15,
30 or 60 minutes. It is off from the start.

This keeps MAC tables up to date, and gives the graphs of traffic on interfaces and on the
[site map](site-map.md#utilization). The measurements for the graphs are kept for 3 days
(`MONITORING_SNMP_SAMPLE_RETENTION_DAYS`).

- The first round is spread over the whole interval.
- Devices behind an [Outpost](../monitoring/outposts.md) are read by the Outpost, at its own interval. **Poll now** then
  asks the Outpost, and the answer comes with its next round.
- To read all devices once, run `manage.py poll_snmp` on the server.

## Virtual machines {#virtual-machines}

A VM that runs a router or firewall can be read too. Open its **SNMP** tab and press **Poll now**. Its profile comes
from the VM, its platform, its cluster, its site or the default.

VMs are only read regularly when you have set a profile on the VM, its platform or its cluster, or have pressed
**Poll now** once. A default profile doesn't make Danbyte read all your VMs.

## Stacks {#polling-a-stack}

A [stack](../dcim/virtual-chassis.md) answers as one device. Danbyte reads it once, through the master, and puts each
port on the right member. `Gi2/0/1` belongs to member 2. Port channels, VLAN interfaces and the management port belong
to the master.

If a port lands on the wrong member, open it and change **Stack member**. Cables and addresses follow.

The stack's page has its own **SNMP** tab for all members.

## Permissions {#permissions}

| To | You need |
|---|---|
| See what was read | *view* on the device |
| **Poll now**, **Refresh MACs**, accept, **Sync from SNMP**, sensors and BMC | *change* on the device |
| Say whether a port is an uplink | *change* on the interface |
| See the list of all learned MAC addresses | *view* on MAC addresses |
| Profiles and settings | Administrator of the tenant |

How it works inside: [SNMP: how it works](../architecture/snmp.md).
