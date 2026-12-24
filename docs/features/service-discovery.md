---
icon: lucide/radar
---

# Discovery: open ports

A profile with *Open ports* looks at which ports are open on the addresses you have in Danbyte, and which program
answers. It signs in nowhere.

What it finds becomes [findings](discovery-findings.md) that you accept, and is listed under
**Monitoring → Discovery → Open ports**.

!!! warning "Scan only what you may scan"
    A scan can be against a policy, a contract or the law. Old printers and equipment in factories and buildings (OT,
    ICS) can stop working. Mark them [Do not scan](discovery-safety.md#do-not-scan) first, and start with a low rate.

To start your first scan, see [Getting started](discovery-getting-started.md#b-a-first-service-scan).

## What it does to a host {#what-is-sent-to-a-host}

1. It connects to each port of the list, as any program does.
2. On a web port it asks for the page `/` once. On a port with TLS it reads the certificate. On other ports it sends
    nothing and reads what the host says first.
3. It closes the connection.

It never signs in, never tries again, and never sends anything harmful. The requests come from the Danbyte server or the
Outpost, and name themselves as `Danbyte-Discovery/1.0 (service scan)`. Your security team can recognize them by that.

If an SSH server answers, its key is listed under [SSH host keys](../monitoring/ssh-host-keys.md), never accepted.

## Which ports {#the-default-port-list}

If **Ports** is empty, these 43 are scanned:

21, 22, 23, 25, 53, 80, 88, 110, 111, 135, 139, 143, 389, 443, 445, 465, 514, 587, 636, 873, 993, 995, 1433, 1521, 2049,
2375, 3000, 3306, 3389, 5432, 5672, 5900, 5985, 5986, 6379, 6443, 8000, 8080, 8443, 9090, 9200, 11211, 27017.

Your own list can have ports and ranges, such as `22, 80, 8000-8100`, 1,024 ports at most. UDP isn't scanned.

## Limits {#safety-limits}

| | |
|---|---|
| **Connects per second** | 20 unless you change it. At most 200, or `DANBYTE_DISCOVERY_SCAN_MAX_RATE` |
| **Hosts at once** | 1 to 16 |
| Ports at once on one address | 8 |
| Waiting for a connection | 1.5 seconds, once |

## Use nmap {#the-nmap-engine}

nmap recognizes more programs. You must install it yourself, because Danbyte doesn't come with it.

1. On the Danbyte server, install it: `apt install nmap`. Then restart Danbyte.
2. Turn on **Settings → Monitoring → Discovery → Host discovery → nmap**. The row says which version was found.
3. In the profile, set **Engine** to *nmap*. You can also set **Version probes** and **Timing**. The profile needs a new
    authorisation.

| The row says | Do this |
|---|---|
| *Not found* | Set `NMAP_BINARY` to its full path, and restart |
| *Forbidden by the deployment* | An administrator of the server has set `DANBYTE_DISCOVERY_NMAP_ALLOWED=False` |
| *Refusing to run nmap as root* | Danbyte's workers must run as an ordinary user |

nmap sends more to each open port than Danbyte's own scan. Danbyte never uses its scripts, SYN scan or OS detection. It
gives no certificates and no SSH host keys. On an Outpost, [install it there](discovery-outposts.md#nmap-on-an-outpost).

nmap has its own licence, the Nmap Public Source License.

How it works inside: [Discovery: how it works](../architecture/discovery.md#service-scan).
