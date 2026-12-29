---
icon: lucide/monitor-smartphone
---

# Virtual machines

A virtual machine (VM) has interfaces, addresses, disks and services, and is monitored as a device is. Find them under
**Virtualization → Virtual machines**.

| To | See |
|---|---|
| Import them from your hypervisor | [How syncs work](external-sync.md) |
| Add the cluster they run on | [Clusters and VM groups](clusters.md) |
| See the networks they are on | [Virtual switches](virtual-switches.md) |
| Sign in to one | [Device access](device-access.md) |
| Use the API | [Virtual machines API](../reference/api/virtual-machines.md) |

## Add a VM {#fields}

1. Open **Virtualization → Virtual machines** and press **Add VM**.
2. Type the **Name** and pick the **Cluster**.
3. Fill in the **Role**, **Platform** and size.
4. Save, and add its interfaces on the **Components** tab.

You need *add* on virtual machines.

| Field | Worth knowing |
|---|---|
| **Site** | The VM's own site. It can be another one than that of its cluster. A cluster can [give its VMs its site](clusters.md#site-and-the-vms-on-it) |
| **Host device** | The [device](../dcim/devices.md) it runs on. A sync fills it in when a device has the name of the host |
| **Group** | A [VM group](clusters.md#vm-groups) in the same cluster |
| **Primary IP** | Monitoring and logins use it |
| **Memory**, **Disk** | In MB and GB |
| **Local context data** | JSON for templates, for this VM only. See [Config contexts](config-contexts.md#local-context-data) |
| **PRTG** | While PRTG is on: follow the policies, always monitor, or never. See [PRTG](prtg/register.md#registering-devices-and-vms) |

## The VM's page {#the-detail-page}

The tabs are those of a [device](../dcim/devices.md#the-device-page): **Overview**, **IPs** and **Components**, then groups for
monitoring, connections, software and records. A virtual router has its [routing](routing.md#routing-on-virtual-machines) there. The header shows the
status, the power state and what monitoring says. **Connect** opens a session, for users with *connect* on virtual machines.

### Power {#power-state}

A VM from a sync shows **Powered on**, **Powered off** or **Suspended**, as the hypervisor said at the last sync.

This isn't its **Status**, which is yours and says where it is in its life. When the two don't fit, such as *Active* but powered off, the mark turns
amber.

A VM that its source no longer lists shows **Not present** instead. It stays in Danbyte until you decide.

## Interfaces and addresses {#interfaces-and-ip-addresses}

On the **Components** tab:

- Add an interface. Its **Type** is *Virtual*, *Tunnel*, *Bridge* or *Loopback*. With a **Parent interface** it is shown below that one.
- **+** on an interface adds a new address to it. **Assign IP** takes one that exists.

A VM without a primary address gets its first private IPv4 address as the primary one. To change it, tick **Make this the VM's primary IP** on another
address.

If a VM has a public address that a cloud or firewall translates, the page shows it as **Public IP**. See
[NAT rules](../ipam/nat.md#one-to-one).

!!! note "Addresses from a hypervisor"
    An address from a sync is added only when a prefix in Danbyte holds it. Add the prefix and run the sync again. The result of the sync says how
    many addresses had no prefix. The hypervisor knows them only while the VM runs with its guest agent (VMware Tools or QEMU guest agent). See
    [where addresses land](external-sync.md#where-synced-addresses-land).

If the VM names an interface differently from the hypervisor, type that name under **SNMP name**. [SNMP](snmp-discovery.md) then finds the right one.

## Disks {#disks}

The disks are on the **Overview**, with their size, storage and controller. Add and change them there. A sync can import them. The size of the VM
itself isn't added up from them.

## Who changes what: you or the sync {#what-a-sync-owns-and-what-you-own}

| The sync changes | Only you change |
|---|---|
| Whether the VM exists, its host and its power state | Role, platform, site, description, primary address |
| Its size, in **Automatic** mode | Tags and custom fields |

VMs, interfaces and addresses that you made yourself are linked, and only their empty fields are filled in. A sync never deletes them.

### When the two differ

The header shows how many differences there are. The **Drift** card has each one with two buttons:

- **Use hypervisor's** takes the value into Danbyte.
- **Keep Danbyte's** hides it until the hypervisor's value changes again.

Neither changes anything on the hypervisor.

## VMs that Danbyte decides {#intended-vms}

Tick **Intended** on a VM that you build from Danbyte, such as a virtual router. A sync then never overwrites or deletes it. It shows every
difference as drift.

| Field under **Build** | Worth knowing |
|---|---|
| **Is router** | The device this VM is. That device shows it as **Backing VM** |
| **VMID** | The number on the hypervisor. Once in a cluster |
| **CPU type**, **Sockets**, **Image**, **Storage** | How to build it. An image is a template or a cloud image, such as `local:import/debian-13.qcow2` |

**Provision** sends it to an [automation target](automation-targets.md#provisioning-an-intended-vm), which builds it. Danbyte doesn't change the hypervisor
itself. You need *provision* on virtual machines.

If the VM is gone from the hypervisor, its page says **Not on any hypervisor**. The exact rules are on
[Proxmox VE](virt-proxmox.md#intended-vms).

## Many at once {#editing-several-at-once}

Tick VMs in the list. **Edit** can set the status, role, platform, cluster, group, host device, site, description, PRTG, tags and custom fields.
**Keep current** leaves a field as it is, and **Clear** empties it. If one value doesn't fit, nothing changes.

A VM that moves to another cluster leaves its group.

**Delete** first shows what goes. With PRTG on, it can [remove the VM there too](prtg/retire.md).

How it works inside: [Virtual machines: how it works](../architecture/virtual-machines.md).
