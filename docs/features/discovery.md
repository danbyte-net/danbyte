---
icon: lucide/scan-search
---

# Discovery

Discovery finds out what runs on the hosts you have in Danbyte: the system, its packages and its open ports. With that,
Danbyte knows the [vulnerabilities](vulnerabilities.md) and the [end of life](end-of-life-data.md) from facts.

It is off until you turn it on, and reads nothing until somebody has written down who allowed it.
[Start here](discovery-getting-started.md).

## What a profile reads {#the-two-kinds-of-profile}

A profile says which hosts are read, when, and which of these two it does. One profile can do both.

| | Open ports | Installed software |
|---|---|---|
| What it does | Connects to ports and reads what answers | Signs in and reads what is installed |
| Reads | All addresses in the scope, also without a device | Devices and VMs |
| Needs | Nothing. It doesn't sign in | A login, and the host's key accepted |
| Gives | Open ports, programs, certificates | The system, packages, and the CVEs in them |
| More | [Open ports](service-discovery.md) | [Installed software](discovery-packages.md), [Windows](discovery-windows.md) |

A profile with both makes two runs, the ports first. Each has its own result, so when a login fails you still get the
ports. They share the scope, the hours, where they run, and the authorisation.

Both only read hosts and addresses that are already in Danbyte. To find addresses that you don't have yet, use
[address discovery](../monitoring/address-discovery.md). To find switches, follow the
[neighbours](neighbours.md#follow).

## What it never does {#what-it-is-and-what-it-is-not}

- Change anything on a host, or use `sudo`.
- Run a command that isn't on the [list](discovery-packages.md#what-runs-on-the-host).
- Try passwords, use exploits, or flood a host.

## What becomes of it {#how-the-data-flows}

- The host gets its software version, and its packages are listed under **Software → Packages**.
- Danbyte compares the packages with known vulnerabilities.
- Applications with [package names](applications.md#package-names) are recorded as installed.
- All else becomes a [finding](discovery-findings.md), which you accept or ignore.

How it works inside: [Discovery: how it works](../architecture/discovery.md). For scripts, see the
[Discovery API](../reference/api/discovery.md).
