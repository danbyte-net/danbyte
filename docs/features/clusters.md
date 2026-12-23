---
icon: lucide/boxes
---

# Clusters and VM groups

A cluster is where [virtual machines](virtual-machines.md) run, such as a Proxmox or vSphere cluster. A VM group is a part of a cluster, such as a
folder or a resource pool.

## Add a cluster {#clusters}

1. Add the type under **Virtualization → Cluster types**, for example *Proxmox VE*. A [sync](external-sync.md) adds the one it needs.
2. Open **Virtualization → Clusters** and press **Add cluster**.
3. Type the **Name**, and pick the **Type** and the **Site**.
4. Save.

You need *add* on clusters. **Group** puts clusters in a cluster group, such as *Production* {: #cluster-groups }. A type or group with clusters can't
be deleted.

The cluster's page lists its VMs, VM groups and hosts. A host is a device whose **Cluster** is this one, or that one of its VMs runs on.

On the [topology](topology.md#grouped-clusters), **Group clusters** draws the hosts as one card.

### The site of the VMs {#site-and-the-vms-on-it}

A VM has a site of its own, because a VM in your data center often belongs to a branch office. If yours are the same, tick **Give VMs on this cluster its
site**. VMs without a site then get the cluster's, now and when they are added. A site that is set is never changed.

!!! warning
    Users with permissions for that site can then see those VMs.

The page of a site has both: **Placed here** and **Hosted by clusters here**.

## VM groups {#vm-groups}

They are under **Virtualization → VM groups**, and on the **VM groups** tab of the cluster.

| Kind | From |
|---|---|
| *vApp* | [Cloud Director](virt-vcloud.md#vapps-and-vm-groups) |
| *Resource pool* | [Proxmox VE](virt-proxmox.md) |
| *Folder* | [vCenter](virt-vcenter.md) |
| *Group* | You |

- A VM can be in a group of its own cluster only. Moving it to another cluster takes it out.
- A name can be used once in a cluster.
- Deleting a group keeps its VMs.

### Groups from a sync {#groups-a-sync-writes}

You can edit their description, tags and custom fields.

!!! warning "Don't rename them in Danbyte"
    The sync finds a group by its name. If you rename or delete it, the next sync adds it again. Rename it on the hypervisor.

A VM that you put in a group yourself stays there. To stop importing groups, turn off **Sync … as VM groups** on the source.

## Files for a cluster {#rendering-a-clusters-files}

An [export template](export-templates.md#rendering-one-object-of-any-type) for *cluster* can make a file from its hosts, VMs and groups, such as the
`multinode` inventory of Kolla.
