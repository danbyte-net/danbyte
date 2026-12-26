---
icon: lucide/network
---

# Virtual switches

A virtual switch connects VMs to the ports of their hosts. With it, Danbyte can follow a VM out to the cable. A [sync](external-sync.md) adds them
when **Sync virtual switches & networks** is on, or you add them under **Virtualization → Virtual switches**.

## What a switch has {#virtual-switches}

| | |
|---|---|
| **Kind** | Standard or distributed switch, Linux bridge, Open vSwitch, bond or SDN zone |
| **Networks** tab | The port groups or bridges on it, the VLAN of each, and the VMs on them |
| **Uplinks** | The ports of the hosts it uses |

### Uplinks {#uplinks-physical-adapters}

An uplink is a physical interface of a host, which is a [device](../dcim/devices.md). Assign them on the switch's **Overview**. A cluster-wide bridge
has ports of several hosts.

- **Proxmox** fills them in, when the host is a device in Danbyte with interfaces of the same names. **Create hosts as devices** on the source adds the
  devices. An uplink you added stays.
- **vCenter** doesn't tell them for standard switches. Assign them yourself.

## Networks and VLANs {#networks}

A sync makes a VLAN for each tagged network, in a VLAN group with the name of the source. Interfaces without a VLAN get it. One that you set stays.

To use your own VLANs, turn on **Match existing VLANs by ID** on the source. A network is then linked to a VLAN you have with that ID, and only gets a new one
if there is none. If you turn it on later, the VLANs that were made before stay in the group. Delete them yourself.

## In which VRF addresses are {#routing-context-vrf}

An address from a sync is put in a prefix of the right VRF. Say which one with **Address VRF**:

| Set on | Counts for |
|---|---|
| The interface of the VM | That interface |
| A network, on the **Networks** tab | The network |
| The switch | All its networks |

The first one that is set is used, then the [source](external-sync.md#where-synced-addresses-land). Empty means *not set*, and not Global. A change is used at the
next sync.

To set it for several switches, tick them and press **Edit**. You need *change* on virtual switches. Switches of a sync can't be deleted in the list.

## See it as a map {#network-topology}

**Maps → Virtual topology** draws all of it: the host ports, the switches, the networks as colored lines, and the VMs on them. A VM is drawn once, with a line
to each of its networks.

![Three networks on two bridges, with the VMs on each. db-01 is on two of them](../assets/virtual/topology.png)

- The color of a line is that of the [VLAN](../ipam/vlans.md), or of its zone.
- Pick a source at the top to see one cluster. The address of the page then keeps it.
- Click anything to open it. **Export** saves it as PNG, SVG, PDF or draw.io.

A VM has the same drawing for its own networks on its **Overview**.
