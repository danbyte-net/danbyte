---
icon: lucide/layers-3
---

# VMware vCenter

Danbyte reads clusters, hosts and VMs from vCenter. It never changes anything there. How syncs, reviews and sites work is on [Integrations](external-sync.md).

## Connect it {#the-connection}

1. Take a vCenter account with the role *Read-only*.
2. In Danbyte, open **Integrations → Virtualization sources**, press **Add source** and pick **VMware vCenter**.
3. Fill in the address of vCenter, the user, such as `danbyte@vsphere.local`, and the password.
4. Save, and press **Test connection**.

## What you get {#what-syncs-in}

| In vCenter | In Danbyte |
|---|---|
| Cluster | Cluster. A VM in none is in one named after the source |
| VM | VM, with vCPUs, memory, disk, status and notes |
| Network adapter | Interface with its MAC address |
| Address from VMware Tools | IP address on the interface. The first private IPv4 is made the primary one, if there was none |
| ESXi host | The device with the same name |
| Disk | Virtual disk |
| Folder | [VM group](clusters.md#vm-groups), with its whole path, such as *Prod / Linux* |
| Standard or distributed switch | [Virtual switch](virtual-switches.md), if you turn it on |
| VLAN of a port group | VLAN, if you turn it on |

Templates are left out. Addresses are only known for VMs that are running and have VMware Tools.

## Choose what to read {#disks-switches-networks-and-hosts-opt-in}

| Switch on the source | At first | What it does |
|---|---|---|
| **Sync disks** | On | Disks with size and datastore |
| **Sync virtual switches & networks** | Off | Switches, port groups and VLANs. See them under **Maps → Virtual topology** |
| **Match existing VLANs by ID** | Off | Uses a VLAN you have, instead of a new one in the source's own group |
| **Create hosts as devices** | Off | Adds each host as a device, with its physical cards as interfaces and as uplinks of the switches {: #host-pnics-and-uplinks-filled-automatically } |
| **Read host hardware** | Off | Fills in model, vendor, serial number and ESXi version. Makes the device type if you don't have it |
| **Sync folders as VM groups** | On | |
| **Set platform from the guest OS** | Off | Fills an empty platform, and makes it if you don't have it |
| **Skip powered-off VMs** | Off | Doesn't read them. They aren't taken for deleted |
| **Delete VMs removed from the hypervisor** | Off | See below {: #what-the-sync-is-allowed-to-overwrite-and-what-it-removes } |
| **Allowed networks** | Empty | Only takes addresses in these. Use it when Docker hosts report many bridges {: #allowed-networks-keeping-container-noise-out } |

To ignore the addresses of one card only, tick **Ignore IPs from sync** on the VM's interface.

When a VM is gone in vCenter, Danbyte marks it as missing and keeps it. With **Delete VMs removed from the hypervisor** it is deleted after the days in **Remove after**, 7 for a new source. In Review it is only suggested, after the same days.

!!! note "The operating system can look too old"
    When a VM is off or has no Tools, the platform is the one chosen when it was made. vCenter calls Windows Server 2022 *2021*.

## An interface differs {#interface-drift}

When MAC or VLAN is another one than in vCenter, the VM's **Components** tab has a **drift** badge with both values, and the change is under [**Review**](external-sync.md#reviewing-changes). In Automatic, interfaces that the sync made are corrected by itself.

An MTU isn't compared: vCenter has it on the switch, not on the VM.

How it works inside: [Integrations: how it works](../architecture/integrations.md#hypervisors).
