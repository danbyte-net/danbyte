---
icon: lucide/link
---

# PRTG: match and adopt devices

On every read Danbyte finds out which PRTG device belongs to which of your devices and VMs. It then links them. A link
changes nothing in PRTG.

## How a device is found {#matching-prtg-devices-to-danbyte-devices}

The first of these that gives exactly one answer is used:

| Order | A PRTG device matches when |
|---:|---|
| 1 | It is already linked. Renaming or a new address doesn't break a link |
| 2 | It has the tag `danbyte-<id>` in PRTG, with the id of the device or VM in Danbyte |
| 3 | Its **IPv4 address/DNS name** is an address of the device |
| 4 | Its **IPv4 address/DNS name** is the DNS name of one of those addresses |
| 5 | It has the same name. Only for devices, because VMs often have the name of something else |

An address of a device is one assigned to it or its interfaces, or its primary, secondary or OOB address.

When PRTG uses another address, enter it in **PRTG polls** on the device's or VM's form. Danbyte then looks only for
that one.

To check each link first, set **Link devices** on the connection to **After review**.

**Unlink** on the **Links** tab removes a link. The next read looks for the device again.

## When there are two answers {#needs-a-decision}

Two devices can share an address, for example a VM and its host. Danbyte takes the one with the same name as the PRTG
device. A domain at the end is ignored: `kbh-core1.example.lan` is `kbh-core1`.

Otherwise the review queue shows **Needs a decision**. Choose one:

| Choice | What it does |
|---|---|
| **Link …** | Links these two. Danbyte remembers it and doesn't ask again |
| **Create a separate PRTG device for …** | Makes a second PRTG device with the same address. Shown when the object [should be in PRTG](register.md) and Danbyte can create there |
| **Dismiss** | Leaves it as it is |

## Add PRTG's devices to Danbyte {#adopting-prtg-devices}

Use this to fill Danbyte from a PRTG you already have.

1. Edit the connection and turn on **Adopt devices**.
2. Choose the **Site**, **Role** and device type to use when nothing else decides.
3. On the **Adoption** tab, add rules for devices that go elsewhere.
4. After the next read, open **Review queue** and press **Adopt** on each device, or **Apply all applicable**.

A device is offered when nothing in the tenant has its address, serial number or name. The PRTG server and its probes
are left out.

The place is decided in this order:

1. The first **adoption rule** that matches. Lower **Order** goes first.
2. A PRTG group with the same name as a site.
3. The **Site**, **Role** and device type on the connection.

A rule matches the device's name, group, probe or address. The pattern is a glob such as `kbh-*`, `regex:` and a regular
expression, or an address range such as `10.20.0.0/16`.

A device without a site, role or type waits until you set one. Its address is only added when it is an IP address inside
a prefix you have. Danbyte doesn't look up DNS names here.

## Compare names and serial numbers {#inventory-drift}

Turn on **Read system information** to compare what PRTG knows about a device with Danbyte. A different name or serial
number shows in the device's drift inbox. Nothing changes until you accept it.

- PRTG only knows this for devices where it has a login (WMI, SNMP or SSH).
- Danbyte reads it for 50 devices an hour, and for each device at most every 12 hours.
- When [SNMP](../snmp-discovery.md) in Danbyte reads the same thing, SNMP's answer is used.
- Vendor, model and operating system are read too, but never offered as a change.
