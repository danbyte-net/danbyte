---
icon: lucide/package-search
---

# Discovery: installed software

A profile with *Installed software* signs in to a device or VM, and reads its system and all installed packages. Danbyte
then knows which CVEs they have, without any mapping.

To set it up, see [Getting started](discovery-getting-started.md). For Windows, see
[Windows hosts](discovery-windows.md).

## What runs on the host {#what-runs-on-the-host}

Only these commands, never others. They only read.

| Step | Command |
|---|---|
| The system | `cat /etc/os-release`, else `cat /usr/lib/os-release` |
| Debian, Ubuntu | `dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\t${Architecture}\t${db:Status-Abbrev}\n'` |
| Red Hat and others with RPM | `rpm -qa --qf '%{NAME}\t%{EPOCHNUM}:%{VERSION}-%{RELEASE}\t%{ARCH}\t%{SOURCERPM}\n'` |
| Alpine | `cat /lib/apk/db/installed` |
| No answer to the first | `cmd /c ver`, and for Windows its [script](../architecture/discovery.md#windows-script) |

### The user on the host {#least-privilege}

An ordinary user is enough. Danbyte never uses `sudo`, and needs no root. Every SSH login must have its **Username**.
Danbyte never tries `root` by itself.

## Which systems {#systems}

| System | Packages | CVEs |
|---|---|---|
| Debian, Ubuntu, Alpine | Yes | Yes, for each release |
| Red Hat Enterprise Linux, Rocky Linux, AlmaLinux | Yes | Yes, for each major release |
| openSUSE Leap | Yes | Yes |
| Fedora, CentOS, Oracle Linux, SUSE Linux Enterprise, openSUSE Tumbleweed, Amazon Linux | Yes | No, there is no data for them |
| Others based on Debian or Red Hat | Yes | No |
| Windows | Programs | From the [build](discovery-windows.md) |

## See the packages {#the-packages-tab}

On the device or VM, open **Software → Packages**. Above the list is the system, and when it was read.

- **Application** is the application that the package belongs to.
- **CVEs** counts the open ones without an exception. Click it to see them.
- A package that is gone from the host is deleted 30 days later.
- A host that couldn't be read keeps its last list.

A CVE that the distribution has corrected in its own version isn't counted, even if the number looks old.

## What a read changes {#what-a-read-feeds}

### The software version {#the-running-version}

The host gets the version of its system, such as `22.04`, with *Discovery* as its source. It replaces one from SNMP or a
hypervisor, and never one that you entered. See [Lifecycle](lifecycle.md#where-the-running-version-comes-from).

### The platform {#platform-proposals}

The platform isn't changed. If it doesn't fit, Danbyte suggests one [beside the field](discovery-findings.md#found-values).
For Windows, see [Platform](discovery-windows.md#platform). It takes your own platform with
that name if there is one, else a new one such as *Debian 13*. With [end-of-life data](end-of-life-data.md) on, the
platform gets its dates too.

Name platforms by release, such as *Debian 13*. One platform *Debian* can't have the dates of two releases.

!!! warning "A platform can bring a login"
    If the new platform makes a shared login cover the host, the suggestion names that login first.

### Applications {#applications-from-packages}

When an application has [package names](applications.md#package-names), it is recorded as installed on each host that
has the package, with its version. If the package goes, so does the record.

What you recorded yourself is never changed. If the versions differ, the page says *Discovery reads 1.26.3*.

For 32 well-known programs, such as nginx, PostgreSQL and Docker, findings help you start:

| Finding | What accepting does |
|---|---|
| **Add application** | Makes the application with its package names |
| **Link packages** | Adds the package names to your application |

## CVEs {#cve-matches}

They have *Package* under **Via**. The data must know your distribution. See
[vulnerability data](vulnerabilities/data.md).

If an application is mapped to a product as well, what the distribution says about its package decides. An
[exception](vulnerabilities/exceptions.md) can be for one host or for all.

If Discovery is turned off, these CVEs go away.

## Limits {#limits}

| | |
|---|---|
| Packages kept from a host | 20,000 |
| Output of one command | 16 MB. More fails the host |
| Time for one host | 10 to 600 seconds |
| Hosts in a run | 4,096 |

How it works inside: [Discovery: how it works](../architecture/discovery.md).
