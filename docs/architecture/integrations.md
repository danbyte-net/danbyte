---
icon: lucide/refresh-cw
---

# Integrations: how it works

The code behind [integrations](../features/external-sync.md) is in `integrations/`. [Zabbix](external-monitors.md) and [PRTG](prtg.md) have their own pages.

| File | What it does |
|---|---|
| `sync_tasks.py` | Finds the connections that are due, and queues them |
| `virt_client.py`, `virt_sync.py` | Proxmox VE and vCenter: read, then compare |
| `virt_sdn.py`, `network_plan.py` | SDN of Proxmox VE, and the network plan |
| `vsphere_soap.py` | Hardware and cards of ESXi hosts |
| `vcloud_client.py`, `datalix_client.py` | The two others |
| `azure_client.py`, `azure_sync.py`, `azure_diagnostics.py` | Azure: read, compare and accept, the report without values |
| `placement.py` | Which site a machine gets |
| `dhcp_sync.py`, `dns_sync.py`, `winrm_client.py` | Windows |
| `servicenow_*.py`, `catalyst_*.py` | Read, plan, apply, each in its own file |

## Rules for every sync

- **Read first, then write.** All of it is read before a transaction begins. An answer that is wrong or incomplete fails the run and changes nothing. It never counts as an empty system, since that would delete everything.
- **Only fill what is empty**, in things that a person made. A row that the sync made is marked, and only such a row can be changed or deleted by it.
- **An address needs a prefix.** Only Azure's own networks bring theirs. A sync that made up address space would put one mistake of a guest in the IPAM of everybody.
- **Skipped is not absent.** A VM that is off, or one the sync couldn't read, still counts as seen.
- **Gone needs time.** `missing_since` is set when something isn't in a run and emptied when it is back. The days in between protect against one bad answer.
- **Differences are compared after normalizing.** `AA-BB-CC` and `aa:bb:cc` are the same MAC. A field the other system doesn't have isn't a difference.

### Turning one off

The switch is per tenant and only stops the sync and hides its pages. DHCP and DNS stay usable, since scopes and zones can also be made by hand. A job checks the switch and the tenant again when it runs.

### Queue

Scheduled syncs use the queue `low`. One that a person starts goes first. A connection has at most one waiting. After two failures in a row the wait is 5, 10, 20 minutes, up to an hour.

### Going out

Every client goes through `core/ssrf.py`: an internal address must be on the list, the connection is made to the address that was checked, and redirects aren't followed. A redirect could otherwise lead to an address that nobody allowed. When the address or the certificate check of a connection changes, its password must be typed again. Otherwise it could be sent to a new place.

## Hypervisors {#hypervisors}

Each client turns its answer into the same list of guests, and `_run_pass()` does the rest for all.

- A guest is known by the VMID in Proxmox, the number in the MoRef in vCenter and the URN in Cloud Director. Names can change.
- A network card is found by MAC, then by the hypervisor's name. If two interfaces have the MAC, the sync warns and falls back to the name.
- The VRF is looked up on the interface, the network, the switch and the connection. Empty means *no opinion*, and none is ever written by a sync. A VRF that somebody chose is never replaced by *Global*, because a setting that quietly does something else is worse than an address that is missing.
- On an [intended VM](../features/virtual-machines.md#intended-vms) every difference is a proposal, and nothing is deleted.

**vCenter.** The REST API gives four fields for a host, so model, serial number and cards come from the older SOAP API with `pyvmomi`. It is loaded only when it is needed, and if it fails the rest still syncs. A folder that can't be read never means that its VMs left it. The platform comes from the guest tools when they run, else from the type in the VM's settings.

**Proxmox VE.** `cluster/resources` has the pools, so groups cost no extra call. VNets come from `cluster/sdn`. The plan is `GET /api/virtualization-sources/<id>/network-plan/`, with `?device=<id>` and `?format=json`. It uses what the last sync saw and calls nothing.

### Placement

The nearest rule wins: address, host, folder, cluster, datacenter. An address is first because it names one machine. The weight only counts within a level, so one exception never means putting all the others in a new order. Host addresses in vCenter are only in the SOAP API.

### Cloud Director {#cloud-director}

It publishes the versions it speaks, and Danbyte takes the newest it was tested with. It refuses one that is older than 36.0, rather than reading an answer it doesn't know.

The list of VMs has only the first network card. The cards are read per vApp, one call for all its VMs: 5,000 VMs in 400 vApps take 400 calls. If a vApp can't be read, its VMs are read one by one, and after three in a row all of them are.

### Datalix {#datalix}

The client can only send `GET`, to five addresses. The answer about a server has its root password, so every field that looks like a login, key or console link is dropped while it is read. It keeps to 30 calls a minute for each kind and 240 in all.

### Azure {#azure}

For users: [Microsoft Azure](../features/virt-azure.md). Written from Microsoft's documentation, read on 2026-12-26, and tried on a real subscription on 2026-12-28 with virtual machines, networks, addresses, tags and private DNS zones. The rest, such as scale sets, more than one subscription and a very large one, is only tried against the stand-in in `tests_azure_fake.py`.

**Only reading.** `CALLS` lists the calls: a query to Resource Graph, the list of subscriptions, Resource SKUs for the CPUs and memory of a size, kept for a day, and two for [public DNS zones](#azure-dns). `allowed()` refuses any other method, path or body, and a query that isn't one of `QUERIES` or `zone_query()`. The sign-in is `core/entra.py` with the scope `https://management.azure.com/.default`. The address is fixed, so only the directory and the application can change, and then the secret must be typed again.

**A part never looks like the whole.**

- Resource Graph leaves out a subscription that the application can't read, without an error. So each run asks for the subscriptions themselves, before and after the rest. If one is missing, the run fails.
- A page has up to 1,000 rows, ordered by `id`. The total must be the same on every page, and no row may come twice. Otherwise the list is read again, up to three times.
- On a 429 it waits as long as `Retry-After` or `x-ms-user-quota-resets-after` says, at most five times and five minutes each.
- An answer is limited to 32 MB and a kind to 100,000 rows.

**Overlapping ranges.** A range is linked to its prefix by a `VirtPrefixLink`, with the subnet's name and the range as its key. An address is put in the prefix linked to its subnet, not in the one that contains it. A network goes in the VRF of its linked prefixes. Before a new range is added:

| In the VRF there is | Then |
|---|---|
| A prefix linked to another virtual network that is equal, larger or smaller | A VRF of its own. If the network is in this VRF already, a question |
| An unlinked prefix that is equal or smaller, or an address in the range | A question, in every mode |
| An unlinked prefix that is larger | Nothing. It is a summary |

The check is done again when somebody accepts. A new VRF never takes the name of one that is there.

**Keys.** A VM is known by its `vmId`. A network or public address has a UUID made from its lowercase resource id, since that id can be longer than the column. A resource that is moved to another group therefore looks like a new one.

**Public addresses** are linked to a `VirtNetwork` with the key `public`. One that no prefix contains gets a prefix of its own, `/32` or `/128`: Azure gave the address, so it is no mistake of a guest.

**DNS names of public addresses.** `VirtNetwork.dns_names` on the row `public` keeps the name that the sync set last on each address, by the id of the address. It isn't on the link, because an address that somebody had already has no link: a link would let *No longer in Azure* mark it deprecated.

| The name in Danbyte | Then |
|---|---|
| Empty, and Azure has a name that the sync hasn't set yet | It is filled in |
| The one the sync set last | It follows Azure, also to empty |
| Emptied since the sync set it | It stays empty until Azure has another name. A DNS check can clear names, and the two would undo each other at every run |
| Any other | It stays, and the sync forgets its own |

An address that 0.23.0-dev1 synced has nothing kept, so only an empty name is filled in. The kept name goes when the address is deleted.

**Regions.** Azure's answers only have the code, such as `denmarkeast`. It is the key in `facts`, in the questions and in placement rules. The names come from a fixed list, `azure_regions.py`. Azure's own list would be one more call in `CALLS`, once for each subscription, for names that hardly ever change. A region that isn't in the list is shown by its code.

A cluster is found by its name. The first version used the code in it. So `_clusters` looks for that name first and only makes a cluster with the region's name if there is none. The same holds for a region that is added to the list later. A placement rule may have either name, and so may a site.

**Operating system.** `instanceView.osName` and `osVersion` are only there while a VM runs. Without both, the last ones are kept as long as the image, the type of the system and the name of the system disk are the same. Otherwise the VM was rebuilt.

**Scale sets.** VMs in flexible mode are in the list of VMs and left out by their `virtualMachineScaleSet`. Those in uniform mode aren't in it at all, so only the scale sets are counted.

**Power** comes from `properties.extended.instanceView`, which Microsoft calls a preview. When it is missing, the power is unknown.

The documentation doesn't say whether pages are one snapshot, whether a role on a resource group shows the subscription, and whether `vmId` survives a move. The checks above don't rely on it.

### Azure DNS {#azure-dns}

`azure_dns.py` reads the zones and says which address a record means. The comparing itself is `dns_compare.py`, the same as for Windows. Written from Microsoft's documentation, read on 2026-12-27, and tried with private zones on a real subscription.

**Two ways of reading.** Private zones, their links and their records are in Resource Graph, the records in the table `dnsresources`. Records of public zones are not there, so each public zone is asked by itself, 500 record sets a page. The names of a group and a zone in the address are checked and encoded: a reverse zone for part of a /24 has a `/` in its name. Records are only read for zones with **Reconcile** on. The page of a zone asks Azure directly for all types.

**A zone** is known by its Azure id, since two private zones can have one name. It has a `source` and its tenant, and no `connection`. `is_local` is only true for a zone with neither, and `azure_state` says whether it is still read. The record sets that Azure counts are of every type.

**The VRF.** A record that a virtual network registered by itself means an address in that network. The record has the network's `resourceGuid`, not its resource ID as Microsoft's documentation shows, so the sync keeps a key of both. For another record, the linked networks whose ranges hold the address decide. An address in none of them, such as one at the other end of a VPN, is matched when exactly one VRF of the linked networks has a prefix for it, and not when a linked network isn't known here. In a public zone only a public address counts, in the VRF of the source, and not when a virtual network there has it in its range. More than one VRF means that nothing is matched.

**Not read is not gone.** A zone is marked as gone only when the whole list was read and the application can still see each subscription. A zone that says it has record sets but gives none is left as it is. DNS has ten minutes, gives up after three zones in a row that fail, and an error in it never stops the networks and VMs.

**Two sources for one name.** The label of a public address is set first and follows Azure. The zones are compared after that and only fill in an empty name, so the two never undo each other. A name taken with **Accept** is no longer the one the sync set, so the label leaves it alone.

### What a sync changed {#sync-changes}

`sync_changes.py` puts each change of a run in the sync log of a virtualization source, for all kinds. It listens to the change log (`audit.context.listening`), so a new write is covered by itself, secrets are masked, and what was rolled back isn't told. What isn't in the change log, the power of a VM and DNS records, is told with `say()`. The log gets 50 lines for a run, and `last_sync_counts["changes"]` the full number.

## Windows {#windows}

It runs PowerShell over WinRM, with the server's own modules. A reservation is written with `Add-`, `Set-` or `Remove-DhcpServerv4Reservation`, and saved here only when the server accepted it. A record is changed with `Remove-` and `Add-DnsServerResourceRecord`.

A reservation that Danbyte made is compared with what was written. One that was made in Windows is only copied.

Not every client id is a MAC address. A longer one (RFC 4361, DUID) is kept on the lease, and the address has no MAC. One bad row is skipped with its name.

The key of a DNS record is zone, name, type and value, so a changed address is a new row. The page of a name therefore has the name in its address, not the id. Records are only stored for zones that are compared.

Import from DNS: `POST /api/dns-records/import_unmatched/` with `{"zone": id}` or up to 5,000 `{"ids": […]}`.

## ServiceNow {#servicenow}

- **Rows can be hidden.** ServiceNow applies its limit before its access rules, and its count includes rows the user can't see. So pages are counted by the size that was asked for. *Gone* is only decided in a complete run, and never when rows were hidden or the table was empty.
- **What is read.** Only changed records in a normal run. Everything once a night after 02:00, and with **Sync now**.
- **Matching** is by link, serial number, asset tag, then exact name at the site. Values such as `N/A`, `0000` and `To be filled by O.E.M.` match nothing.
- **An accept has a version.** If a side changed while the row was open, it answers 409 with the new one.
- **The script adds a rule only beside one with the same name.** In ServiceNow, the rule with the most exact name can decide alone, so a first rule on a table could lock others out.

## Catalyst Center {#catalyst-center}

- It tries the newer call and falls back to the older one. The release number decides nothing.
- **An address alone isn't a match**, since private ones are used again elsewhere. It counts when the name or a MAC address fits too. If only the type fits, it is a renamed device, but not for a member of a stack: a whole closet has the same type.
- **Modules** cost one or two calls per device, since there is no call for all. So only devices with bays are asked: new and changed ones first, then those not read for a week, 300 in a run.
- The ports prove a module only if exactly one of the device's own family has all of them and no others.
- What was read is kept for 12 hours, so that a run that hit the limit goes on where it stopped.

## Accepting many {#accepting}

More than ten go to a background run, one at a time for each connection. A sync may read meanwhile but waits with comparing, because it would otherwise suggest again what is just being accepted.

## NetBox {#netbox}

Types are copied in the order in which they need each other. What makes a circle, such as the primary address of a device, is set at the end. Each object has its own savepoint, so a bad row doesn't stop the rest. A dry run is a real run that is rolled back, which is why it can't include pictures.

An object is found again by its natural key, not by its NetBox id.

## Names and logos of others {#vendor-names-and-logos}

`frontend/src/lib/vendors.ts` has the full name, with its mark, and the short one. The full name is on the most visible place, the short one in a sentence. Write "for Proxmox Virtual Environment", never as if the product were ours.

A logo needs the written permission of its owner. Proxmox Server Solutions GmbH gave it for theirs. Others have none, unless somebody puts a file in `frontend/public/branding/vendors/` for their own installation.
