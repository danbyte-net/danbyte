---
icon: lucide/calendar-x-2
---

# End dates and software versions

Enter how long a device type or operating system is supported, and which version you want your devices to run.

## Enter the dates {#the-fields}

Edit a **device type** (for the hardware) or a **platform** (for the operating system) and fill in **Lifecycle**:

| Field | |
|---|---|
| **Released** | Where the bar starts |
| **End of sale** | The maker no longer sells it |
| **End of security updates** | No more security fixes |
| **End of support** | The end. Where the bar ends |
| **Vendor notice URL** | The maker's announcement |

All can be empty. The state then shows on the device type, on its devices and in the
[Lifecycle list](lifecycle-overview.md): *Supported*, *End of sale*, *No security fixes* or *End of life*.

For operating systems, [end-of-life data](end-of-life-data.md) can fill this in. What you enter yourself is always used
first.

In the lists of devices and VMs, the column **Next end of life** has the first date of all sources. It is hidden until
you tick it under **Columns**.

## Say which version you want {#software-target}

1. Edit the platform and enter its **Target version**, such as `17.9.5`.
2. In the list of devices, show the columns **Software version** and **Target**, or filter by **Software target**.

| State | Means |
|---|---|
| *On target* | It runs exactly this version |
| *Off target* | It runs another |
| *Not known* | The device has no version, or there is no target |

### Another version for some devices {#targets}

On the platform, open **Software** and select **Add target**. Choose a device type, a role, a site, or more than one, and
the version. The target counts for devices where everything you chose fits.

A target for the device type goes before one for the role, a role before a site, and the platform's own **Target version**
counts when none fits.

The page of a device or VM shows its **Target version** and what it is set for. VMs have no device type, so targets with one
don't count for them. When you delete a site, a role or a device type, its targets go too.

### Who is off target {#off-target}

**Software** on the platform counts its devices and VMs, and lists the ones off target. *No target* there means that the
device has a version and nothing says which one it should run.

To be warned, add the check **Software target** to a [compliance](compliance.md) rule.

## Keep a list of versions {#versions}

On the platform, open **Software** and select **Add version**:

| Field | |
|---|---|
| **Version** | As the device reports it, such as `17.9.5` |
| **Status** | *Approved* or *Not approved*. For people to read: nothing is blocked |
| **File address** | Where you keep the file. Danbyte never opens it |
| **Checksum** | MD5, SHA-1, SHA-256 or SHA-512 |
| **Release notes** | A link |
| **Note** | |

An address with a password or a key in it is refused, because everybody who sees the platform can read it. The versions
here are suggested when you enter a target. To change them you need *change* on platforms.

## Where the version comes from {#where-the-running-version-comes-from}

You can enter **Software version** on the device or VM. Else Danbyte fills it in from SNMP, [Discovery](discovery.md),
[Oxidized](oxidized.md), Catalyst Center or a hypervisor. The device's page says which.

- A version you entered or imported is never changed. Empty the field to let Danbyte fill it in again.
- What Discovery read is used before the others, because it asks the system itself.
- Between the others, the newest reading is used. `17.9` never replaces `17.9.4a`.

Danbyte reads the version over SNMP for Cisco IOS, IOS XE and NX-OS, Juniper Junos and Arista EOS.

### Other systems {#version-pattern}

Enter a **Version pattern** on the platform: a regular expression with one group, such as
`FortiGate-\S+ v(\d+\.\d+\.\d+)`. It is tried on what the device says about itself (`sysDescr`), and on the first 200
lines of its Oxidized configuration.

When you save it, Danbyte reads the versions of that platform again. To read all again, run this on the server:

```sh
manage.py extract_software_versions
```
