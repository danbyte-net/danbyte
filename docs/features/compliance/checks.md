---
icon: lucide/list-checks
---

# What rules can check

Every [compliance rule](../compliance.md) has a check. An object fails when the rule is about it and the check isn't
met.

## The checks {#check-types}

| **Check** | For | Fails when |
|---|---|---|
| **Conditions** | All types | The object doesn't match what you say under **Must match** |
| **End-of-life status** | Devices, VMs | Its platform is past, or near, [end of life](../end-of-life-data.md). **Include installed software** also looks at its software |
| **Support coverage** | Devices | Its [support](../support-coverage.md) has ended, ends soon or was never there, as you choose |
| **Software target** | Devices, VMs | It doesn't run the [version you want](../lifecycle.md#software-target). With **Fail without a version** also when the version is empty |
| **Known vulnerabilities** | Devices, VMs | It has an open [vulnerability](../vulnerabilities.md) as below |
| **Uplinks** | Devices | It has [too few uplinks](#uplinks) |
| **Power on two feeds** | Devices | Its power supplies are [on one feed](#power-feeds) |
| **Single point of failure** | Sites | One device [takes the site down](#single-point) |
| **Configuration** | Devices, VMs | Lines are missing in its [configuration](configuration.md), or some are there that must not be |

**Known vulnerabilities** fails on what you choose: those in CISA KEV, a priority, or a CVSS score and higher. Those
with an exception don't count. Those found only
[by a version that a program shows](../vulnerabilities/mappings.md#version-only) count if you tick
**Also possible ones**.

## Conditions {#scope-and-conditions}

**Only objects where** and **Must match** are made in the same way. Each row has a field, an operator and a value.

- **All** needs every row to match, **Any** needs one.
- **+ Group** puts rows together, three levels at most. For example: *(type is Device and device type is C9300) or type
  is Virtual machine*.

| Operator | Matches when |
|---|---|
| **is any of**, **is none of** | The value is one of those you pick, or none of them |
| **is**, **contains** and their opposites | The text is the same or is in it. Capitals don't matter |
| **matches**, **doesn't match** | It fits a [PostgreSQL pattern](https://www.postgresql.org/docs/current/functions-matching.html#FUNCTIONS-POSIX-REGEXP). Capitals matter |
| **is**, **>**, **<**, **>=**, **<=** | For numbers and dates |
| **is empty**, **is not empty** | The field has no value, or has one |

You can rename a role or a tag later. The rule still means the same one.

### Software, services and ports {#software}

A device or VM also has **Package or program**, **Software**, **Service** and **Open port**. A rule can then ask for the
name and the version of a program, or that a port is closed. See [Rules on software](software.md).

### Interfaces and addresses {#interfaces}

A device or VM also has **Interface**. A rule can then ask for a port by name, with its link, cable, VLAN or address.
See [Rules on interfaces](interfaces.md).

### Support of the operating system {#os-support}

A device or VM also has these two. They use the dates of its platform: the ones you entered, or else the
[end-of-life data](../end-of-life-data.md).

| Field | Means |
|---|---|
| **OS support** | *Supported*, *Ending soon*, *Ended*, or *Unknown* when there is no platform or no date |
| **Extended support available** | Whether the maker still sells extended support for this release today. It doesn't say that you have bought it |

For example, *OS support is any of Ended* and *Extended support available is No* finds what nobody can get fixes for.
To find what you did buy extended support for, use a tag or a [custom field](../tags-and-custom-fields.md) of your own.

A host is [not checked](#not-checked) when its platform or date is missing, unless you choose *Unknown*.

### Rules for several types {#several-object-types}

A field that only one type has is marked, such as **Devices only**. For the other types it counts as empty. Use the
field **Object type** to say which part is for which type.

### Fields that need explaining

| Field | For | Means |
|---|---|---|
| **Passive gear** | Devices | A patch panel, a device with power outlets, or one without interfaces |
| **Stack member** | Devices | In a stack, but not its master |
| **Two power supplies** | Devices | It has two or more |
| **Platform name** | Devices, VMs | The name of the operating system. *Contains Windows 10* finds every platform with that in its name. Long-term releases have *LTSC* in it |
| **Software version** | Devices, VMs | The version number alone, such as 10.0.19045 |
| **Gateway** | Prefixes | The prefix's own gateway, an address with a gateway role, or the virtual address of an [FHRP group](../../ipam/vlans.md) |
| **VLAN's site** | Prefixes | Whether the VLAN is at the same site as the prefix |
| **Device profile** | Devices, VMs | Also matches those with a profile below it |

## Checks on connections {#connections}

These follow your cables, power and dependencies. An object that is too little documented is **Unknown**. It doesn't
fail, and it doesn't count as passed. Each result says why, such as *1 uplink (sw-dist-1, 2 cables), needs 2*.

### Uplinks {#uplinks}

Pick which devices it is about, for example your access switches. Then say how many uplinks they need, and to which
roles.

- Different devices count, not cables. Two cables to one switch are one uplink.
- Cables are followed through patch panels.
- A stack counts as one device, unless you tick **Count stack members separately**.
- Planned cables don't count.
- It is **Unknown** when the device has no cables, or when a port that could be an uplink isn't documented to its end.
  Set **Uplink** on the interface to *Always* or *Never* to make it clear.

### Power on two feeds {#power-feeds}

Each power supply is followed to its PDU and on to the [power feed](../power.md). It fails when all are on one feed,
when there is only one supply, or when all feeds are on the same side, A or B.

It is **Unknown** when a supply can't be followed to a feed, or when no supplies are recorded.

### Single point of failure {#single-point}

It uses the [dependencies](../../dcim/dependencies.md) of the devices at the site. The site fails when the loss of one
device takes down everything there. Devices that back each other up don't count.

It is **Unknown** when fewer than half of the devices at the site have dependencies.

### When they run {#connection-runs}

These run in the background: every night, after an import, and when you save such a rule. Or press **Evaluate now** on
the Compliance page, or **Check now** on the rule. The page says when they ran last.

Rules on [configurations](configuration.md#when) also run in the background, when a device has a new one.

## Not checked {#not-checked}

| Check | Isn't made while |
|---|---|
| **End-of-life status** | End-of-life data is off, or no platform has any |
| **Known vulnerabilities** | Vulnerability data is off, or nothing was fetched yet |
| **Support coverage** on *Expired* | No device has a contract or a warranty |
| **Conditions** on software, services or ports | [The host was not read](software.md#not-checked) lately |
| **Conditions** on the support of the operating system | End-of-life data is off, or the platform has no date |
| **Configuration** | Danbyte has [no configuration](configuration.md#not-known) of the last 30 days. It is then **Not known** |
| **Conditions** on a link or the state of an address | [Nobody looked](interfaces.md#not-checked) lately |

## Rules from old versions {#rules-from-before-conditions}

Old rules can have checks such as **Field must be set**. They still work. **Convert to conditions** makes them like the
others. A pattern may then need small changes, since PostgreSQL's patterns differ from Python's.
