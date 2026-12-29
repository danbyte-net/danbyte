---
icon: lucide/refresh-cw
---

# Integrations

Danbyte can read devices, VMs and addresses from other systems and keep them up to date. This page has what is the same for all of them.

| System | What it gives |
|---|---|
| [Proxmox VE](virt-proxmox.md), [VMware vCenter](virt-vcenter.md), [VMware Cloud Director](virt-vcloud.md) | Clusters, VMs, interfaces, addresses |
| [Datalix](virt-datalix.md) | Rented servers |
| [Microsoft Azure](virt-azure.md) | Virtual networks, VMs, public addresses, DNS zones |
| [Windows DHCP](windows-sync.md) and [DNS](windows-dns.md) | Scopes, reservations, leases, zones and records |
| [ServiceNow](servicenow.md) | Devices and sites from the CMDB |
| [Cisco Catalyst Center](catalyst-center.md) | Switches, routers, access points |
| [Zabbix](../monitoring/zabbix.md), [PRTG](prtg.md), [Oxidized](oxidized.md) | Status, sensors, configs |

Nothing is installed on the other system.

## Connect a system {#turning-it-on}

1. Turn it on under [**Settings → Integrations → Integrations**](../reference/app-settings.md#integrations). It then shows in the menu under **Integrations**.
2. If it has an internal address, an administrator of the installation adds that under [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed).
3. Open its page and add a connection.
4. Press **Test connection**, then **Sync now**.

The settings page also says how each is doing, such as *Working* or *Failed*, and when it was last read. When you turn one off, its pages are hidden and nothing is read. What was imported stays.

Passwords and keys are stored encrypted and never shown again.
{ #internal-hosts-and-the-outbound-allowlist }

### A certificate from your own CA {#own-ca}

Turn on **Verify TLS certificate** where you can. It is off at first for hypervisors, which mostly have a certificate they signed themselves. For a CA of your own, install its root on the server with `update-ca-certificates`, put this in `.env` and restart Danbyte:

```ini
REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
```

## What a sync does with your data {#shared-rules-of-engagement}

| | |
|---|---|
| Something you already have | It is linked. Empty fields are filled, and what you typed stays |
| Something new | It is added, or waits for your answer, by the [mode](#modes) |
| Something that is gone there | What the sync itself made can go too. What you made is never deleted without asking |
| An address without a prefix | It isn't added. [Make the prefix](#when-an-address-cant-be-placed) first |
| The other system | Nothing is changed there. Only Windows DHCP and DNS, and monitoring, can be written to, and their pages say what |

### Modes {#modes}

| **Sync mode** | What happens |
|---|---|
| **Review** | It looks on schedule and lists what it found. You accept or ignore each. The default |
| **Automatic** | It adds and changes by itself |
| **Manual** | Like Review, but only when you press **Sync now** |

## Review what was found {#reviewing-changes}

Open the **Review** tab of the source.

| Row | What accepting does |
|---|---|
| New VM on hypervisor | Adds the VM. Interfaces and addresses come with the next sync |
| Specs changed | Takes vCPUs, memory and disk |
| Interface fields differ | Takes MAC, MTU and VLAN |
| Interface not on hypervisor | **Deletes** the interfaces in Danbyte |
| VM removed from hypervisor | **Deletes** the VM in Danbyte |

The last two ask first. **Ignore** hides a row until the difference changes again. For a VM that you made yourself, changes always wait here, in every mode.

## Which site a machine gets {#where-synced-hosts-and-vms-land}

A site with the same name as the datacenter, or as the cluster in Proxmox, is used by itself. For anything else, make a rule under **Placement** on the source.
{ #placement-rules-when-the-names-dont-line-up }

| Match on | Example |
|---|---|
| **IP address** | `10.0.9.0/24` or `192.168.110.*` |
| **Host** | `regex:^esxi-0[12]$` |
| **Folder** | `Test site`, with all folders in it |
| **Cluster** | `*-DR` |
| **Datacenter** | `Lab*` |

The higher line in this table wins, and for folders the nearest one. **Weight** decides between rules of the same kind. The form shows which machines a pattern fits.

- A machine with a site keeps it.
- A sync never makes a site. If it doesn't know one, the source asks **Where is …?**, and your answer becomes a rule.
- Rules on VM addresses need the guest tools in the VM.

## Which VRF an address gets {#where-synced-addresses-land}

**Address VRF** on the connection says where to look for the prefix. *Global* means the addresses without a VRF. If no prefix there has the address, it is skipped, or searched for in other VRFs if you choose **Look in other VRFs**.

For VMs, a VRF can also be set closer. The first that is set counts:

1. the VM's interface,
2. the network of the [virtual switch](virtual-switches.md#routing-context-vrf),
3. the virtual switch,
4. the connection.

If two VRFs fit equally well, the address is skipped, and the sync says so.

### An address isn't there {#when-an-address-cant-be-placed}

Point at **Last sync**. It lists each address that was skipped, with the reason. Mostly the prefix is missing. Make it in the right VRF, and the next sync adds the address.

## Groups of VMs {#vm-groups-pools-folders-and-vapps}

Pools in Proxmox, folders in vCenter and vApps in Cloud Director become [VM groups](clusters.md#vm-groups). A VM that you put in a group yourself stays there. Turn it off with **Sync … as VM groups** on the source.

## If it doesn't work {#the-sync-log}

| You see | Do this |
|---|---|
| The address isn't allowed | Add it under [**Allowed internal addresses**](../reference/app-settings.md#network-allowed) |
| *The server's answer isn't from a … API* | A proxy or gateway answers instead. Check host and port |
| It answers with another address | Danbyte doesn't follow it. Use that address in the connection |
| A sync waits long | A connection that failed twice is tried less often, up to once an hour. **Sync now** tries at once |
| You don't know what a sync did | The source of a hypervisor or cloud says how many changes the last one made. The **Sync log** tab names each, up to 50 |
| Something else | Read the **Sync log** tab. **Copy log** copies it for a report |

A wrong answer never counts as an empty system, so it deletes nothing.

## Permissions

A tenant administrator turns integrations on. Adding and changing connections needs *add* and *change* on their type, such as virtualization sources. Accepting changes needs *change* on what was found, and the right to what it writes.

How it works inside: [Integrations: how it works](../architecture/integrations.md).
