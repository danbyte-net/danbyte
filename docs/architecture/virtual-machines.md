---
icon: lucide/monitor-smartphone
---

# Virtual machines: how it works

What a sync may change on a [virtual machine](../features/virtual-machines.md), and why. For developers of Danbyte. The connectors are in `integrations/virt/`; the common rules are on [How syncs work](../features/external-sync.md).

## Two owners

- The hypervisor owns that a VM exists, its host and its power state. In *Automatic* mode it also owns the size.
- The user owns everything else. A sync never writes it, in any mode.
- What a user made is linked and gets only its empty fields filled in.

**Power and status are two fields.** A VM that is shut down each night would otherwise look as if it was taken out of use. A VM that no sync follows shows no power state at all.

**A site isn't taken from the cluster by default.** The machines are often in one data center while the VMs belong to a branch, and that is what users want to record. The option fills only empty fields, and emptying the site of the cluster later doesn't empty the VMs'.

## Intended VMs

- The VM is found by its VMID, then by its name.
- Differences in size, VMID and interfaces are always drift, also in *Automatic* mode and when the sync made the VM.
- It is never deleted or proposed for it, and its interfaces and disks are never removed.
- Built again with a new VMID, the new one is linked once the old one is gone.

Danbyte has no code that writes to a hypervisor. **Provision** hands the VM to a runner.

## Networks

- A VLAN that the sync made is the only kind it may delete. With *Match existing VLANs by ID* turned on later, networks and interfaces on such a VLAN move to the real one, and the empty copy is left for the user, because something may still point to it. A VLAN that a user set on a network is never moved.
- An ungrouped VLAN is found first, then by the name of the group.
- `Address VRF` is read at each sync and never written, so that a change needs no backfill. See `api/vrf_placement.py` and [Tenants and VRFs](tenant-vrf.md#placing-addresses-that-arrive-from-outside).
- Uplinks on Proxmox are read from the ports of each bridge and matched by name on the device of that node. Nothing is guessed, and links are only added.

A VM group is found by cluster and name, so the name in Danbyte must stay the hypervisor's. A folder of vCenter that covers two clusters becomes two groups.
