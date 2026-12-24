---
icon: lucide/cloud
---

# VMware Cloud Director

Danbyte reads the VMs of a Cloud Director organization. It never changes anything there. How syncs, reviews and sites work is on [Integrations](external-sync.md).

## Connect it {#the-connection}

1. Take an account of the organization with a role that can only read.
2. In Danbyte, open **Integrations → Virtualization sources**, press **Add source** and pick **VMware Cloud Director**.
3. Fill in the address of the portal, the user **with the organization**, such as `sync@my-org`, and the password.
4. Leave **API version** empty, save, and press **Test connection**.

One source is one organization. Add another for each. A login that sees all organizations isn't supported.
{ #several-organizations }

## What you get {#what-syncs-in}

| In Cloud Director | In Danbyte |
|---|---|
| Organization | Cluster group |
| Org VDC | Cluster |
| vApp | [VM group](clusters.md#vm-groups) {: #vapps-and-vm-groups } |
| VM | VM, with vCPUs, memory, disk and description |
| Network connection | Interface with its MAC address |
| Address | IP address on the interface |
| Org VDC network | [Virtual switch](virtual-switches.md) and network, if you turn it on |
| External address | [NAT rule](../ipam/nat.md#nat-rules), if you turn it on |

Set the VLAN of a network yourself: an account of the organization can't see it. The switches for disks, platforms, powered-off and deleted VMs are the same as for [vCenter](virt-vcenter.md#disks-switches-networks-and-hosts-opt-in).

**Record external addresses as NAT rules** needs a prefix for the outside address and for the inside one. The rule has no device, since the account can't see the edge gateway. When you turn it off, the rules stay.
{ #external-addresses-and-nat-opt-in }

**Import vApp templates** also takes templates, which are left out otherwise.
{ #vapp-templates }

## Limits

- **Two VMs with the same name** in different vApps: Danbyte can have a name once in a tenant. The second is skipped, and **Last sync** names it. Rename one.
- **API version:** 36.0 or later. Tested with 38.1. With a newer Cloud Director, Danbyte uses the newest version it was tested with, and the source page says which.
- **A slow sync:** Danbyte needs one call for each vApp. Raise the **Poll interval** if a sync takes longer than that.

How it works inside: [Integrations: how it works](../architecture/integrations.md#cloud-director).
