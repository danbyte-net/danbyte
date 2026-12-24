---
icon: lucide/globe
---

# Windows DNS

Danbyte reads zones and records from Windows DNS and compares them with the names of your IP addresses. You choose per zone. Connect the server as for [Windows DHCP](windows-sync.md#the-connection), with **Sync DNS** ticked. With several servers that copy each other, connect one.

The zones are on the server's **DNS** tab and under **IPAM → DNS**. Click a zone to see its records.

## Compare a zone {#reconciliation-opt-in-per-zone}

Turn on **Reconcile** for the zone. Each sync then compares its A, AAAA and PTR records with your addresses:

| In Danbyte | In DNS | What happens |
|---|---|---|
| Address without a DNS name | Has a name | The name is filled in |
| The same name | The same name | Nothing |
| Another name | Has a name | It is listed as **Name differs** |
| Has a name | No record | It is listed as **No record on server** |

For each in the list, press **Accept** to take the name of the server, or **Push ours** to change the record there. Nothing is changed in DNS without that.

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
- Zones from a server can't be deleted here. They would come back.
- DNSSEC isn't handled.

How it works inside: [Integrations: how it works](../architecture/integrations.md#windows).
