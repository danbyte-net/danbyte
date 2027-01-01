---
icon: lucide/search
---

# Search

One search box finds everything in Danbyte: devices, addresses, prefixes, VLANs, circuits, contacts, tags and settings.

1. Press ++ctrl+k++ (++cmd+k++ on a Mac) on any page, or ++slash++ outside a text field.
2. Type a part of a name, an address or a number.
3. Choose with the arrow keys and press ++enter++.

**See all results** opens a page with a tab for each type. With a [working site](../access/working-site.md) picked, **Search all sites** looks in the
others too.

Before you type, the box shows what you opened and searched for last, in this browser. Each [tenant](../models/tenant.md) has its own list.

## What you can type {#how-matching-works}

| You type | It finds |
|---|---|
| A name | Names that are the same, then those that start with it, then those that have it. A small typing error still finds it |
| `aarhus` | Also `Århus`. Capital letters and accents make no difference |
| An IP address or network | The address, and every prefix that holds it, the smallest first |
| A MAC address, in any notation | Where it is recorded, and the switch port it is [connected to](../ipam/mac-addresses.md#where-is-this-mac) |
| A number | The object with that [number](object-numbers.md), and the VLAN with that ID |
| The model or name of a cable manager | The [cable managers](../dcim/racks/cables.md#pathways) of that model, with their unit and rack |
| `firewall` | Also devices with that role, platform or type |
| A program, a package or a Windows update | See [below](#programs) |
| A setting, such as `session timeout` | The setting, if you can change it |

Descriptions, comments, serial numbers and custom fields are searched too.

## Who has a program {#programs}

Type a part of its name, such as `SQL Server`. You get one result for each program or package, with the number of hosts. Open it to
see which hosts have it, and which version.

![The search finds a program and says how many hosts have it](../assets/discovery/search-program.png)

Type a KB, such as `KB5128942`, to open [its page](windows-updates.md#who-has-it) with the hosts that have it.

This finds what a [discovery profile](discovery.md) read on the hosts. You need *view* on installed software, and only hosts
that you can view count.

## Search only some objects {#narrowing-with-tokens}

Add `key:value`. The start of the name is enough.

| Write | To find |
|---|---|
| `type:device` | One type. `vm`, `ip`, `prefix`, `mac`, `program`, `package` and `kb` work too |
| `site:aar` | What is at the site |
| `role:core`, `status:active`, `tag:dc` | By role, status or tag |
| `platform:`, `vrf:`, `vlan:`, `rack:`, `cluster:`, `provider:`, `manufacturer:`, `group:`, `region:`, `rir:` | By what it belongs to |

`type:device site:aarhus` alone lists all devices there. Put a name with spaces in quotes: `site:"data center"`.

## What isn't found {#access}

Search shows only what you can open. An address isn't found by the name of its device when you can't view that device.

How it works inside: [Search and MAC addresses: how it works](../architecture/search.md).
