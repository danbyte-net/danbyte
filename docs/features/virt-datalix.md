---
icon: lucide/server-cog
---

# Datalix sync

Danbyte reads the servers you rent at [Datalix](https://datalix.de): KVM
servers become virtual machines, dedicated servers become devices, both with
their addresses and networks. Turn on **Settings → Integrations → Datalix
sync** and add a source under **Integrations → Virtualization sources**; see
[External sync](external-sync.md) for the shared ground rules.

!!! warning "Preview"
    This integration has read one real account with KVM servers. Dedicated
    servers were only tried against a stand-in built from the API description
    Datalix publishes. Start with one server, and keep the review mode until
    you have seen what it finds.

## Setting it up

1. Make a **read-only** API key in the Datalix customer area. If you limit the
   key to single routes, it needs `GET /service/list`, `GET /service/{id}` and
   `GET /service/{id}/ip`.
2. **Add source**, type *Datalix*, and enter the key. **Where the servers are**
   is *Ask per data center*, or *All servers at one site* if you know it is one.
3. The **Services** tab lists the account. Switch on the servers you want **In
   Danbyte**, then **Save and sync**.
4. Danbyte opens the **Review** tab, or the virtual machines in the automatic
   mode. The line on top says what is going on: *Waiting to start…*, *Reading 1
   of 2…*, then the result.
5. If it asks **Where is Frankfurt am Main?**, answer with a site; see
   [Which site](#which-site).

One source is one account; add another for a second one. The key is encrypted
at rest and never shown again. The address is fixed, so the key only ever goes
to Datalix.

## Only what you choose

Nothing is switched on at first. For a service that is off Danbyte sees what
the account's own list says (name, product, paid until) and asks nothing more
about it; its power reads *Not read*. A server you rent later shows as **New**
and waits for the same answer, in every mode.

For a server that is on, the list shows its power and what it became: a link
to the virtual machine or device, *In review*, or *Waits for a site*. Changes
can be saved while a sync waits or runs; another sync then follows it.

Switching a server off lets go of it on the next sync: its virtual machine
or device stays as it is, and is no longer updated.

Game servers, web hosting, Nextcloud and the rest are listed but not imported.

## It can't change anything at Datalix

The client sends `GET` requests to five addresses and refuses to send anything
else: the account's list, a service, its addresses, and the two package
descriptions that name the data center. Calls that start, stop or reset a
server or open a console are not among them.

Datalix' answer about a service holds the server's root password. Danbyte
drops that, and every other field that looks like a login, key or console
link, while it reads the answer. It is not logged, stored or shown.

## What syncs in

| At Datalix | In Danbyte |
| --- | --- |
| KVM server | **Virtual machine** (vCPUs, memory, disk, status *Active*) in a cluster named after the source |
| Its network card | **VM interface** `eth0` with its MAC address and speed |
| Dedicated server | **Device** (name, site, status) |
| IPv4 address | **IP address** on the VM or device; the first is its primary |
| Network of an IPv4 address | **Prefix**, when none you have contains the address |
| IPv6 network | **Prefix**, and its first address on the server |

- The network an IPv4 address is in is usually shared with other customers.
  Its prefix therefore has **Allocate only from ranges** on, so Danbyte does
  not offer the other addresses as free. Turn that off if the network is all
  yours.
- Prefixes and addresses go into the source's **Address VRF**.
- Datalix gives no serial number and no model, so a device has neither.
- A server that is stopped or whose time has run out is imported too, with that
  power state.

## The provider's facts

The page of a rented virtual machine or device has an **At Datalix** card: paid
until, data center, host, cluster, operating system, CPU type, uplink, DDoS
protection, the SSH port and whether it renews by itself, with the time they
were read. *Paid until* gets an amber pill in the last 14 days, since Datalix
deletes a server that is not paid. These facts are not in the change log.

- The host and the cluster belong to Datalix, so they are names on the card and
  not a device or cluster of yours.
- The operating system fills an empty **Platform** when you have one of that
  name. No platform is made.
- An SSH port other than 22 is used by the [Connect](device-access.md) menu.
- The root user and password are on Datalix' own page. Danbyte never reads,
  keeps or shows them.

## Which site

1. A [placement rule](external-sync.md#placement-rules-when-the-names-dont-line-up)
   of the source that matches. Rules can use the city or the data center as
   *Datacenter* (`Frankfurt*`, `Cogent DC`), Datalix' *Cluster* (`Old Xeon v2`)
   and *Host* (`vhost16`), or an *IP address*.
2. The site of the source, when it is set to *All servers at one site*.
3. A site with the city's own name, such as *Frankfurt am Main*.
4. Otherwise the page asks **Where is Frankfurt am Main?** The servers there
   wait for the answer, in every mode: they are not added without a site, and
   nothing is guessed. Pick a site, and a location if you like, or press
   **Create site**. A site that sounds like the place is offered first.

The answer is kept as a placement rule, so it also holds for later servers and
can be changed under **Placement**. The waiting servers go on by themselves.

A site you set on a server yourself is never changed.

## Sync mode

- **Review** (default) - looks on a schedule and lists what it found under
  **Review**. Accepting a server adds it with its networks and addresses.
- **Automatic** - adds and updates by itself, and still asks about anything
  unclear.
- **Manual** - like Review, but only when you press **Sync now**.

The schedule is every 10 minutes unless you change it.

## Servers you already have

- A **virtual machine** of the same name is linked. Empty fields are filled;
  a different value shows up under **Review**.
- A **device** is linked by itself when its name matches, and it has one of the
  server's addresses or is at the same site. A device that only shares an
  address, only a name, or several that could be meant give a **Which device is
  it?** row: pick the device, or add the server as a new one. **Link…** on a
  new server does the same.

Linking changes nothing you entered on the device. Later on, only addresses
are added to it.

## Cancelled servers

A server that is no longer in the account is listed as **No longer at the
provider**, in every mode. Nothing is deleted. **Mark offline** sets its status
and lets go of it; delete the record yourself if you don't need it. If the
server comes back, the row goes away.

## Limits

Datalix allows 30 requests a minute for each kind of call and 240 in all.
Danbyte stays below that, so it reads about 28 servers a minute. When Datalix says it is too much, the sync waits and goes on.

An answer that is wrong or incomplete, for a single server too, fails the sync
and changes nothing. The error names the server.

## Reporting a problem

**Download diagnostics** on the source gives a file that shows how Datalix
answered: the calls, their status, and the names and types of the fields. It
holds no values: no names, addresses, ids or keys. Please attach it to your
report.

## Rights

Accepting needs *change* on virtualization changes, and the right to add or
change what it writes: virtual machines or devices, prefixes and IP addresses,
within your sites. Choosing services, testing, syncing and the diagnostics need
*change* on virtualization sources. Answering where a data center is also needs
*add* on placement rules, and creating the site *add* on sites.
