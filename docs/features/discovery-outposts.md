---
icon: lucide/radio-tower
---

# Discovery on an Outpost

If the Danbyte server can't reach a host, let an [Outpost](../monitoring/outposts.md) at that site read it. Both reading
packages and scanning for services work there.

You need Outpost version 0.10 or later, of the kind that dials out over HTTPS.

## Choose who reads {#runs-on}

Set **Runs on** in the discovery profile:

| Choice | Who reads the hosts |
|---|---|
| *Server* | The Danbyte server |
| An Outpost | That one, for all hosts of the profile |
| *The host's Outpost* | The one that [checks the host](../monitoring/outposts.md#how-an-engine-is-chosen-for-a-target) |

A change here needs a new [authorisation](discovery-safety.md#authorisation), because an Outpost reaches other networks.

The server never reads a host in place of its Outpost.

An Outpost always uses the private address of a host. For a cloud VM with a public address you can also let the server
read it [there](discovery-credentials.md#public-address).

## When a host isn't read {#what-a-host-row-says}

| You see | Do this |
|---|---|
| **No Outpost** | The host belongs to the server or to Zabbix, or the Outpost was deleted. Set an Outpost on its site |
| **Outpost offline** | It hasn't answered, or didn't pick up the work within 30 minutes. Look at the Outpost, then run again. It can take 45 minutes before you see this |
| **Outpost cannot run it** | Its version is too old, it is of the kind that Danbyte dials in to, or it has no nmap. The row says which |
| **Timed out** | It began but didn't finish. Look at its log |
| **Failed**, *The Outpost's answer was refused* | Update the Outpost |

## What is different from the server {#what-an-outpost-does-not-do}

- It signs in over SSH only, never over WinRM.
- It may reach internal addresses, since it is there for that. Addresses such as `169.254.169.254` are never read.
- **Connects per second** counts for each Outpost.

### Logins {#credentials-on-an-outpost}

The Outpost gets the login of a host when it is about to read it, over its encrypted connection. It keeps it in memory
and forgets it afterwards. It gets only logins of its own tenant.

### nmap {#nmap-on-an-outpost}

An Outpost uses the nmap on its own host. Install it there. If it isn't found, name it with `OUTPOST_NMAP_BINARY`.

An Outpost that runs as root refuses to use nmap. Outposts installed before 0.10 do, and have the mark **root** in the
list. [Move them](../monitoring/outposts.md#service-account) once.
