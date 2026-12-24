---
icon: lucide/radio-tower
---

# Engines and Outposts

Checks run on the Danbyte server. A site that the server can't reach needs an **Outpost**: a small program that you
install on a host there. It checks the site from inside and sends the results to Danbyte.

An Outpost does all that the server does for its site: checks, [SNMP](../features/snmp-discovery.md), finding new
addresses and [Discovery](../features/discovery-outposts.md).

## Install an Outpost {#installing-an-outpost}

You need an administrator of the tenant for steps 2 to 5, an administrator of all tenants for step 1, and root on a
Linux host at the site.

1. Open **Monitoring → Engines**. Under **Outpost versions**, add a version. See [below](#versions). You do this once
    for all Outposts.
2. Press **Add Outpost**. Give it a name and choose the **Connection**:

    | Connection | Choose it when |
    |---|---|
    | **Outpost dials out (HTTPS)** | The site can reach Danbyte on port 443. Nothing needs to be opened into the site |
    | **Danbyte dials in (SSH)** | Only Danbyte may start connections, to port 22 of the host |

3. Copy the command. It has a token that is shown only once.
4. Run it as root on the host at the site:

    ```sh
    curl -fsSL https://<danbyte>/api/outpost/install.sh | sudo sh -s -- --token=<TOKEN>
    ```

5. Set the Outpost under **Monitoring engine** on the site, a location or a device.

It is ready when the engine's row says when it was last seen. New devices at the site are checked without doing anything
more.

!!! warning "An Outpost gets the logins it needs"
    Danbyte sends it the SNMP communities and logins of what it checks. Only install one on a host you trust. Danbyte
    asks you to [prove it's you](../access/prove-its-you.md) before you add one. If it keeps no logins yet, it says so
    when the first one is saved.

An Outpost belongs to one tenant. Two tenants at one site need two.

### When Danbyte dials in {#ssh}

Open the engine and fill in **Host**, **Port**, **User** and **Private key** under **SSH connection**. Use an ordinary
user, nothing needs root. Danbyte then installs and runs it.

!!! warning "Enter the host key"
    Paste the output of `ssh-keyscan -t ed25519 <host>` under **Host key**, and compare it with the host. Without it,
    Danbyte trusts whatever answers the first time.

This kind can't run Discovery.

## Versions of the program {#versions}

Hosts get the program from your Danbyte, never from the internet. So it also works at a site without internet access.

| Add it with | |
|---|---|
| **From your repo** | Enter the **Outpost repo** once, and pick a version from the list. The easiest way |
| **Fetch built binary** | The address of a release on GitHub. The Danbyte server gets it |
| **Upload** | A file you have. For a Danbyte without internet access |
| **Source install** | Runs `pip install` from git on the host. It needs Python and access to git there |

### Update Outposts {#update}

Turn on **Auto-update** on each Outpost. Then add the new version and mark it as the golden image. The Outposts change
to it by themselves.

The server and the Outposts don't have to be the same version. An old Outpost goes on working, and only lacks what is
new:

| Version | Adds |
|---|---|
| 0.8 | [Checks under a minute](checks.md#fast-lane) |
| 0.9 | [MAC tables](../features/snmp-discovery/macs.md) with VLANs |
| 0.10 | [Discovery](../features/discovery-outposts.md), and running without root |
| 0.22 | Comparing [SSH host keys](ssh-host-keys.md#ssh-checks) itself |

### It still runs as root {#service-account}

Outposts installed before 0.10 run as root, and have the mark **root** in the list. They stay that way when they update.
Move each one once, on its host:

```sh
sudo /opt/danbyte-outpost/danbyte-outpost migrate-service-user --dry-run
sudo /opt/danbyte-outpost/danbyte-outpost migrate-service-user
```

It then runs as the user `danbyte-outpost`, without any special rights. If it doesn't start, the old setup comes back.
After this, never run the program with `sudo` again, because that user can change the file. Run the install command
again instead.

nmap is only used by Outposts that don't run as root.

## Who checks what {#how-an-engine-is-chosen-for-a-target}

For each address the first engine that is set is used:

1. On the device
2. On its location, or a location above it
3. On the prefix
4. On the site
5. The **Default engine** of the tenant
6. **Local**, the Danbyte server

On a form, *Inherit* means that the next one decides. [Zabbix](zabbix.md) and [PRTG](../features/prtg.md) are engines
too. They only answer their own checks, and are passed over while they are turned off.

A VM is read over SNMP by the engine of its site, or of its cluster's site.

## Names from DNS at the site {#reverse-dns-from-an-outpost}

A site often has its own DNS that the Danbyte server can't ask. Turn on **Resolve reverse DNS here** on the Outpost.
Leave **Nameservers** empty to use the DNS of its host.

## If it doesn't work

| You see | Do this |
|---|---|
| **engine unreachable** on the monitoring pages | The Outpost hasn't answered. Look at the host and its connection to Danbyte |
| Ping is *Unknown* on all addresses | `net.ipv4.ping_group_range` on the host must include the group of `danbyte-outpost`. `0 2147483647` allows all |
| A check says *Unknown* on one Outpost only | Its version doesn't know this type of check. Update it |
| It gets a 401 | The token was replaced with **Rotate**, or the tenant was deactivated |

While an Outpost is away, its checks keep the status of their last answer. The time counts as
[not measured](../features/monitoring.md#not-measured) until it is back. An Outpost that runs but is cut off from its
own site reports everything as down. Danbyte can't see the difference, so mark that time with **Not measured** on the
engine, with a reason.

The alarm comes when an Outpost has been silent for three times its interval, at least three minutes. Change that with
**Outpost offline after** under
[**Settings → Monitoring → Checks → Schedule**](../reference/app-settings.md#monitoring-schedule). It also goes to the
notification channels. An Outpost without checks raises none.

## Permissions

| To | You need |
|---|---|
| See the engines | To be in the tenant |
| Add, change or delete one, and set the default | Administrator of the tenant |
| Outpost versions | Administrator of all tenants |

How it works inside: [Outposts: how it works](../architecture/outposts.md).
