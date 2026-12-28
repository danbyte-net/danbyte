---
icon: lucide/shield-check
---

# Discovery: scope and safety

Discovery only reads what a profile names, only after somebody has written down who allowed it, and never what you have
marked to leave alone.

It never changes anything on a host, never tries passwords, and uses no exploits.

## What a profile reads {#scope}

Under **Scope** you pick what it covers. All that you pick is added together. A profile without a scope reads nothing.

| Pick | Reads installed software on | Scans open ports on |
|---|---|---|
| Devices, virtual machines | These | All their addresses |
| Sites | Hosts at the site | Addresses at the site |
| Prefixes | Hosts whose primary address is in it | All addresses in it that Danbyte has |
| Regions, VRFs, platforms, device types, device roles | The hosts that a [monitoring policy](../monitoring/checks.md#where-checks-apply) on it would cover | Their addresses |
| Everything in this tenant | All, also those you add later | The same |

- A host is read at its primary address, else at a device's OOB address. With **Use the public address** it is read at
  the [public address](discovery-credentials.md#public-address) of its primary one, if it has one.
- **Use a monitoring policy's scope** copies a policy's scope. A later change of the policy doesn't change the profile.
- The tab **Hosts** or **Addresses** shows what would be read, without contacting anything.

### Who may choose what {#who-may-name-what}

You can only pick what you may view. A user limited to some sites can't pick the whole tenant, a VRF, a platform, a
device type or a role, since these reach further.

!!! warning "A scheduled run reads the whole scope"
    With **Run now**, a user limited to some sites reads only their hosts. A scheduled run of the same profile reads all
    of it. Give *change* on profiles only to users you trust with that.

## Say who allowed it {#authorisation}

Reading hosts and scanning ports can be against a policy, a contract or the law. So a profile never runs before
**Authorisation** is filled in: who allowed it, and the ticket or change. Your name and the time are saved with it.

These changes need it again:

- the scope, or **Runs on**;
- the ports or the engine of a scan, or more nmap probes or a faster timing;
- one more thing under **What it does**, such as *Installed software*, which signs in;
- turning on **Use the public address** or **Follow neighbours**;
- letting **Accept automatically** or **Map software to its product** do more.

Tick **Authorise again with this statement** if the text still holds. To write one, you need *scan* on the profile.

## What is left alone {#what-is-left-alone}

Danbyte makes no connection to these, and the run says why:

| Result | Why |
|---|---|
| **Exempt** | It is marked **Do not scan** |
| **Deny subnet** | It is in a prefix that must never be scanned |
| **In maintenance** | It is in an open [maintenance](maintenance.md) window |
| **Blocked target** | Its address is never allowed, see below |
| **No address**, **No credential**, **Host key not accepted** | There is nothing to read it with |

### Do not scan {#do-not-scan}

Tick **Do not scan** on a device, VM, address or prefix. A prefix covers all in it. For many hosts, use **Exempt** on
the profile's tab **Hosts** or **Addresses**.

Use it for old printers, and for equipment in factories and buildings (OT, ICS). Some of it stops working when it is
scanned.

### Never scan these prefixes {#deny-subnets}

An administrator of the tenant lists up to 500 prefixes under
**Settings → Monitoring → Discovery → Host discovery → Never scan these prefixes**. They count in all VRFs. The
[monitoring policies'](../monitoring/checks.md) prefixes that are denied are left alone too.

### Addresses that are never allowed {#the-target-policy}

Link-local addresses, such as `169.254.169.254` of cloud providers, are never read. With `DANBYTE_CHECK_BLOCK_INTERNAL`
the server also refuses internal addresses, except those in `DANBYTE_SSRF_ALLOWLIST`.

## Limits {#schedules-and-limits}

| | |
|---|---|
| Hosts or addresses in a run | 4,096. The run says if there were more |
| **Hosts at once** | 1 to 16 |
| **Per-host timeout** for packages | 10 to 600 seconds |
| Logins tried for each host | 3 |
| **Connects per second** in a scan | 200 at most, or `DANBYTE_DISCOVERY_SCAN_MAX_RATE` |
| Ports in a profile | 1,024 |
| How long a run may take | 6 hours |

Tick several profiles and press **Run now** to start them together. One that can't run stays ticked and says why.

A schedule is looked at every 15 minutes. A run only starts between **Window from** and **Window to**, also with
**Run now**.

## What leaves your network {#privacy}

Discovery itself asks nobody outside. When [vulnerability data](vulnerabilities/data.md#what-is-contacted) comes from
the internet, the names of packages with the release of the distribution are sent to OSV, and the names of months to
Microsoft. Versions, host names, addresses and logins never are.

## Permissions {#permissions}

No built-in group has *scan*. Give it to those who may start runs.

| To | You need |
|---|---|
| See profiles and runs | *view* on **Discovery profiles**, and on the hosts |
| Make or change one | *add* or *change* on it, and *view* on all in the scope |
| Authorise one, turn it on or set its schedule | *scan* on it as well |
| **Run now** | *scan*. For packages also *view* on device logins |
| **Run now** with **Accept new host keys** | *change* on SSH host keys as well |
| Accept host keys | *view* and *change* on SSH host keys |
| See packages, and CVEs from them | *view* on the host and on installed software |
| See open ports | *view* on IP addresses |
| Accept findings | What it adds, see [Findings](discovery-findings.md#permissions) |
| Mark **Do not scan** | *change* on the object |
| Change the settings of the tenant | Administrator of the tenant |
| Turn Discovery on for all tenants | Administrator of all tenants |

## What is recorded {#what-is-recorded}

The change log has every change of a profile with its authorisation, who started each run, accepted keys, and all that
was added from findings. Packages, open ports and results are not in it. No log ever has a password.

How it works inside: [Discovery: how it works](../architecture/discovery.md).
