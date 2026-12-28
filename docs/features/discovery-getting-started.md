---
icon: lucide/play
---

# Discovery: getting started

First turn Discovery on. Then read the [packages](#a-a-first-package-inventory-linux) of some Linux hosts, or
[scan](#b-a-first-service-scan) the open ports of some addresses.

Find out first who may allow this in your organization. A profile doesn't run without it.

## Turn it on {#1-allow-discovery-on-the-deployment}

1. An administrator of all tenants opens **Settings → Monitoring → Discovery** and turns on **All tenants**, under
    **Host discovery**.
2. An administrator of the tenant opens **Settings → Integrations** and turns on **Discovery**.

If the first switch can't be changed, it is [set on the server](discovery-settings.md#environment-variables).

## Read the packages {#a-a-first-package-inventory-linux}

### 1. Give the hosts a login {#a2-give-each-host-a-login}

Make an ordinary user on the hosts, with an SSH key and without `sudo`. Add its key in Danbyte, on each host or as
[one shared login](discovery-credentials.md) for many.

### 2. Make a profile {#profile-fields}

Open **Monitoring → Discovery → Profiles** and press **Add profile**.

| Field | |
|---|---|
| **What it does** | Tick *Installed software*. *Open ports* as well, if you also want [those](#b-a-first-service-scan). Both are ticked when Danbyte has a login for hosts |
| **Enabled** | Tick it. A new profile is off |
| **Runs on** | *Server*, or an [Outpost](discovery-outposts.md) for hosts it can't reach |
| **Use the public address** | For cloud VMs [behind a 1:1 NAT rule](discovery-credentials.md#public-address). Else leave it off |
| **Scope** | [What it reads](discovery-safety.md#scope). Empty reads nothing |
| **Every** | Hours between runs. 0 runs only by hand |
| **Window from**, **Window to** | When a run may start, in the server's time |
| **Hosts at once**, **Per-host timeout** | 4 hosts and 60 seconds, unless you change it |
| **Credential** | A shared login to try first. Else leave it |
| **Accept automatically** | [Which findings](discovery-findings.md#accept-automatically) need nobody to accept them |
| **Map software to its product** | [Which applications](discovery-findings.md#map-software) it maps for vulnerabilities |
| **Authorisation** | Who allowed it, and the ticket. Your name and the time are saved with it |

The tab **Hosts** then shows what it would read. It contacts nothing. A host with *No credential* needs a login.

### 3. Accept the host keys {#a5-accept-the-hosts-ssh-keys}

Danbyte only signs in to a host whose key you have accepted.

1. Press **Run now**. This first run collects the keys and ends as *Nothing read*.
2. Open **Host keys**, [compare the keys](discovery-credentials.md#reviewing-host-keys), tick them and press
    **Accept N keys**.
3. Press **Run now** again.

To start several profiles, tick them in the list and press **Run now**. One that can't start says why.

### 4. See the result {#a8-find-the-packages-and-cves}

- The run says how many hosts were read, and why others weren't. See
  [When it doesn't work](discovery-troubleshooting.md).
- Each host has its packages under **Software → Packages**, and the CVEs under **Software → Vulnerabilities**.
- **Findings** has what you can [accept](discovery-findings.md).

CVEs need [vulnerability data](vulnerabilities.md#turn-it-on). If it comes from the server, all goes by itself. If it
comes through a browser or from files, somebody must fetch the data of the distribution. The tab **Packages** says so.

## Scan open ports {#b-a-first-service-scan}

!!! warning "Scan only what you may scan"
    Old printers and equipment in factories and buildings (OT, ICS) can stop working when they are scanned. Mark them
    [Do not scan](discovery-safety.md#do-not-scan) first.

1. Press **Add profile**. Under **What it does** tick *Open ports*. Tick **Enabled**.
2. Under **Scope** pick a prefix, a site, devices or VMs. Only addresses that are in Danbyte are scanned.
3. Leave **Ports** empty for the [usual ones](service-discovery.md#the-default-port-list).
4. Start with a low number under **Connects per second**. 20 is filled in.
5. Fill in **Authorisation** and press **Create**.
6. Look at the tab **Addresses**, which shows what is left alone.
7. Press **Run now**.

The run then has the tabs **Addresses**, **Findings** and **Open ports**. Go through the
[findings](discovery-findings.md) and accept what you want to keep.

### Read the software of the same hosts too {#both-in-one-profile}

Open ports show few versions, and no packages. To read those as well, open the profile and press
**Also read installed software**. The hosts need a [login](#a2-give-each-host-a-login), and the profile a new
authorisation, since Danbyte now signs in.
