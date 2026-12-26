---
icon: lucide/server-cog
---

# Datalix

Danbyte reads the servers you rent at [Datalix](https://datalix.de). KVM servers become VMs and dedicated servers become devices, with their addresses and networks. It can't change, start or stop anything there. How syncs and reviews work is on [Integrations](external-sync.md).

## Connect it {#setting-it-up}

1. Make a **read-only** API key in the customer area of Datalix. If you limit it to some calls, it needs `GET /service/list`, `GET /service/{id}` and `GET /service/{id}/ip`.
2. In Danbyte, open **Integrations → Virtualization sources**, press **Add source**, pick **Datalix** and enter the key.
3. Under **Where the servers are**, choose **Ask per data center**, or **All servers at one site**.
4. On the **Services** tab, turn on the servers you want, and press **Save and sync**.
5. If it asks **Where is Frankfurt am Main?**, pick a site or make one. Your answer counts for later servers too.
6. Accept the servers under **Review**.
{ #which-site }

Nothing is taken that you didn't turn on. A server you rent later shows as **New** and waits. To stop updating one, turn it off again. It stays in Danbyte.
{ #only-what-you-choose }

!!! note "Check the first dedicated server"
    KVM servers are in use from real accounts. Dedicated servers were only tested with a copy made from the description of the API.

## What you get {#what-syncs-in}

| At Datalix | In Danbyte |
|---|---|
| KVM server | VM with its interface `eth0`, in a cluster named after the source |
| Dedicated server | Device, without model and serial number: Datalix doesn't give them |
| IPv4 address | IP address, and a prefix for its network if you have none |
| IPv6 network | Prefix, with the first address on the server |

The network of an IPv4 address is shared with other customers. Its prefix has **Allocate only from ranges** on, so Danbyte doesn't offer the other addresses as free. Turn that off if the network is all yours.

The card **At Datalix** on the VM or device shows until when it is paid, the data center, the host and more. *Paid until* is amber in the last 14 days, because Datalix deletes servers that aren't paid.
{ #the-providers-facts }

Datalix also sends the root password. Danbyte drops it at once and never stores it.
{ #it-cant-change-anything-at-datalix }

## Servers you already have {#servers-you-already-have}

A VM of the same name is linked. A device is linked if its name fits, and an address or the site too. If it isn't clear, the review asks **Which device is it?** Nothing you typed is changed.

## A cancelled server {#cancelled-servers}

It is listed as **No longer at the provider**. Danbyte deletes nothing. **Mark offline** changes its status.

## Good to know

- It is read every 10 minutes unless you change that. Datalix limits the calls, so Danbyte reads about 28 servers a minute.
- For a report, **Download diagnostics** on the source gives a file without names, addresses or keys.

## Permissions {#rights}

| To | You need |
|---|---|
| Choose servers, test, sync | *change* on virtualization sources |
| Accept | *change* on virtualization changes, and the right to add VMs or devices, prefixes and IP addresses at the site |
| Say where a data center is | *add* on placement rules, and *add* on sites to make one |

How it works inside: [Integrations: how it works](../architecture/integrations.md#datalix).
