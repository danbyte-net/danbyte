---
icon: lucide/arrow-right-left
---

# Renumber a prefix

Renumbering moves a network with everything in it to a new network of the same size. Use it when your provider gives you another range.

1. Open the prefix and choose **More → Renumber…**.
2. Type the new network under **New prefix**. It must have the same length, and stays in the same VRF.
3. Press **Preview** and read the list of changes.
4. Read **Left unchanged**. You must change these yourself.
5. Press **Renumber** and confirm.

It is one change: everything moves, or nothing does.

## What moves

| | |
|---|---|
| Prefixes | This one, all smaller ones in it, and their gateways |
| IP addresses | All in it. They keep their status, role, name and interface |
| IP ranges | Start and end |
| DHCP | Scopes, exclusions, reservations and options, when they are only in Danbyte |
| DNS | A and AAAA records of the moved addresses, when they are only in Danbyte |
| Routing | Static routes, BGP neighbours, EIGRP summaries, and lines in prefix lists that name a moved prefix |
| Monitoring | **Prefix deny** in the same VRF |

FHRP groups, NAT rules, services and primary addresses point to the address, so they follow by themselves. The preview counts them as **linked**.

Some things have no VRF, such as policy rules, the next hop in a route map, RPKI caches, SNMP targets, BMC addresses and watched endpoints. They
only move when the prefix is in the **Global** table.

## What doesn't move

- Scopes, reservations and records on a Windows server. Change them there, and the next sync brings them.
- PTR records, leases and ARP entries
- Addresses in Oxidized and PRTG, and an Outpost's own address
- ROAs and aggregates
- A gateway that is outside the prefix

## When it is refused

- A prefix, address or range already exists in the new network. The first five are named.
- An IP range crosses the edge of the old network.
- You don't have *change* on everything that must change, at every site it touches.
- Something that must change is hidden from you. You see how many, but not what.

Other hidden objects are counted under **Not shown**. They stay as they are.

## Large prefixes {#renumbering-a-large-prefix}

More than 500 prefixes and addresses are moved in the background. You can close the dialog, and get a notification at the end.

Meanwhile nothing can be saved in the old or the new network. Everything else works as usual. **Cancel** or a failure leaves all the old numbers.

## Afterwards

The change log has an entry for each changed object, with *Renumbered X to Y*. The prefix's journal has one too.

!!! note
    Danbyte changes only its own records. Your devices must still get their new addresses.

How it works inside: [Prefixes and addresses: how it works](../architecture/addresses.md#renumber).
