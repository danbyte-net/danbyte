---
icon: lucide/globe
---

# DNS

Danbyte reads zones and records from Windows DNS and Azure DNS and compares them with the names of your IP addresses. You choose per zone.

| Source | How to turn it on | Can Danbyte change records there? |
|---|---|---|
| Windows DNS | Connect the server as for [Windows DHCP](windows-sync.md#the-connection), with **Sync DNS** ticked. With several servers that copy each other, connect one | Yes, when you press **Push ours** |
| Azure DNS | **Read DNS zones** on the [Azure source](virt-azure.md#dns) | No, never |

All zones are under **IPAM → DNS**, where **Source** says where each is from. They are also on the **DNS** tab of the server and the **DNS zones** tab of the Azure source. Click a zone to see its records.

## Compare a zone {#reconciliation-opt-in-per-zone}

**Reconcile** means that Danbyte compares the zone with your IP addresses at every sync. It is off for a new zone.

| Reconcile | What Danbyte does |
|---|---|
| Off | Lists the zone and shows its records under **Live records**. It stores no records and changes no address |
| On | Also stores the A, AAAA and PTR records, links them to your IP addresses, fills in empty DNS names and lists what differs |

It never replaces a name that an address has already, and it changes nothing in DNS.

To turn it on, open the zone and use the switch at the top right. Then press **Sync now** on the server or the Azure source, or wait for the next sync. The result:

| In Danbyte | In DNS | What happens |
|---|---|---|
| Address without a DNS name | Has a name | The name is filled in |
| The same name | The same name | Nothing |
| Another name | Has a name | It is listed as **Name differs** |
| Has a name | No record | It is listed as **No record on server** or **No record in Azure** |

For each in the list, press **Accept** to take the name from DNS. For a Windows server you can press **Push ours** instead, to change the record there. Nothing is changed in DNS without that.

A prefix then has a **DNS** tab with its records, and an address shows its own. Turn **Reconcile** off, and the stored records are removed.

## Add addresses from DNS {#bringing-records-into-ipam}

A record whose address you don't have says **not in IPAM**. Press **Add to IPAM** on it, or **Add all unmatched to IPAM** for the zone. A [prefix](prefix-crud.md) that contains the address must exist first.

**Auto-add to IPAM** on a zone does it with every sync. It is off unless you turn it on.

## The page of a name {#the-page-for-a-name}

Click a DNS name anywhere. You see every address and record with that name, also when it isn't in a zone here. **Split horizon** means that it is in several zones, so the answer depends on the server that is asked. **Assign IPs** gives the name to more addresses.

## Zones and records of your own {#authoring-records}

**Add zone** and **Add record** keep them in Danbyte only. They aren't written to a DNS server, and a sync never changes them. A record can be A, AAAA, CNAME, MX, TXT, NS, SRV, PTR or CAA.

## Limits

- Only A, AAAA and PTR are compared and written. Of the others, a zone shows the live content on its tab **Live records**. A zone you made in Danbyte has no server and no such tab.
- Zones from a server or from Azure can't be deleted here. They would come back. A zone that Azure no longer has can be.
- DNSSEC isn't handled.

How it works inside: [Windows](../architecture/integrations.md#windows) and [Azure DNS](../architecture/integrations.md#azure-dns).
