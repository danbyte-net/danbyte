---
icon: lucide/boxes
---

# Proxmox VE

Danbyte reads clusters, VMs and containers from Proxmox® Virtual Environment. It never changes anything there. How syncs, reviews and sites work is on [Integrations](external-sync.md).

## Connect it {#the-connection}

1. In Proxmox, make an API token under **Datacenter → Permissions → API Tokens** and give it the role `PVEAuditor` on `/`.
2. In Danbyte, open **Integrations → Virtualization sources** and press **Add source**.
3. Fill in the address of any node of the cluster, the token id, such as `danbyte@pam!sync`, and the secret.
4. Save, and press **Test connection**.

## What you get {#what-syncs-in}

| In Proxmox | In Danbyte |
|---|---|
| Cluster | Cluster |
| VM or container | VM, with vCPUs, memory, status and notes |
| Network card | Interface with its MAC address |
| Address from the guest agent | IP address on the interface. The first private IPv4 is made the primary one, if there was none |
| Tag | Tag. Added, never removed |
| Node | The device with the same name |
| Disk | Virtual disk |
| Pool | [VM group](clusters.md#vm-groups) |
| Bridge, OVS switch, SDN zone | [Virtual switch](virtual-switches.md), if you turn it on |
| VLAN tag, VNet | VLAN or network on the switch, if you turn it on |

Templates are left out. Addresses are only known for VMs that are running and have the guest agent.

## Choose what to read {#disks-switches-networks-and-hosts-opt-in}

| Switch on the source | At first | What it does |
|---|---|---|
| **Sync disks** | On | Disks with size and storage |
| **Sync virtual switches & networks** | Off | Bridges, networks and VLANs. See them under **Maps → Virtual topology** |
| **Match existing VLANs by ID** | Off | Uses a VLAN you have, instead of a new one in the source's own group |
| **Create hosts as devices** | Off | Adds each node as a device. You set its device type |
| **Sync interface MTU** | On | Fills an empty MTU and tells you of a different one |
| **Sync pools as VM groups** | On | |
| **Set platform from the guest OS** | Off | Fills an empty platform, and makes it if you don't have it |
| **Skip powered-off VMs** | Off | Doesn't read them. They aren't taken for deleted |
| **Delete VMs removed from the hypervisor** | Off | See below {: #what-the-sync-is-allowed-to-overwrite-and-what-it-removes } |
| **Allowed networks** | Empty | Only takes addresses in these. Use it when Docker hosts report many bridges {: #allowed-networks-keeping-container-noise-out } |

To ignore the addresses of one card only, tick **Ignore IPs from sync** on the VM's interface.

When a VM is gone in Proxmox, Danbyte marks it as missing and keeps it. With **Delete VMs removed from the hypervisor** it is deleted after the days in **Remove after**, 7 for a new source. In Review it is only suggested, after the same days.

## How a network card is found {#matching-nics-to-vm-interfaces}

By MAC address first, then by name, such as `net0`. So you can call an interface `gi1`, and it keeps that name. If two interfaces of a VM have the same MAC, the sync warns you and deletes neither. Delete the one too many yourself.

## SDN {#sdn-zones-and-vnets}

With networks on, a zone becomes a virtual switch and each VNet a network in it. The token needs `SDN.Audit` on `/sdn`, which `PVEAuditor` on `/` has. Without it the rest is still read, and the **Skipped** tab says so.

**Cables from VNets** makes a cable when a VNet joins exactly two VMs that are [devices themselves](virtual-machines.md). Cables you already have are never changed. What didn't fit is on the **Skipped** tab.
{ #cables-from-vnets }

## Plan SDN from your cables {#network-plan}

If you draw a lab of virtual routers in Danbyte, the **Network plan** tab lists what SDN should look like: VNets to create, cards on the wrong VNet, and VNets nobody uses. Danbyte doesn't build it. Take the plan as JSON for your own script.

Each cable names its VNet in the field [Proxmox VNet](../dcim/cabling.md#proxmox-vnet). For those without, **VNet name pattern** suggests one: `c{n:04}` gives `c0042` for cable 42. **VNet zone** and **VNet tag range** are for the new ones.

## VMs that Danbyte has the plan for {#intended-vms}

Mark a VM [**Intended**](virtual-machines.md#intended-vms) if Danbyte says how it should be, and something else builds it:

- The new VM is found by its VMID, then by its name, also after it was built again.
- Differences are only shown, never taken by themselves.
- The VM, its interfaces and its disks are never deleted. If it is gone, its page says **Not on any hypervisor**.

To build it, a script or runner reads `GET /api/virtual-machines/<id>/`, or gets it from [Provision](automation-targets.md#provisioning-an-intended-vm).
{ #the-rebuild-flow }

How it works inside: [Integrations: how it works](../architecture/integrations.md#hypervisors).

---

Proxmox® is a registered trademark of Proxmox Server Solutions GmbH. Danbyte is not affiliated with or endorsed by them.
