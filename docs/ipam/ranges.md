---
icon: lucide/move-horizontal
---

# IP ranges, aggregates and ASNs

An IP range is a row of addresses with a start and an end, such as a DHCP pool. Aggregates, RIRs and ASNs say which numbers a registry gave you.

## IP ranges {#ip-ranges}

Use a range for a part of a network that isn't a whole prefix.

1. Open **IPAM → IP ranges** and press **Add IP range**.
2. Type the **Start address** and the **End address**. Both are in the range.
3. Pick the **Parent prefix**. It also sets the VRF.
4. Pick a **Role** if you like, such as *DHCP pool*.
5. Save.

Two ranges in the same VRF can't share an address, and a range must be inside its prefix. DHCP exclusions are the exception, because they are a
part of a pool.

The **Addresses** tab lists the addresses in the range. **Show available** adds the free ones, and a click on one adds it.

When you add an address to a prefix with ranges, pick the **Range** in the form. It then offers the free addresses of that range.

### Use only the ranges of a prefix {#allocate-only-from-ranges}

Sometimes only a part of a network is yours. Your provider gives you `.61` to `.67` of a `/24`, for example. Danbyte must then not offer
`.1` as free.

1. Add the whole prefix.
2. Tick **Allocate only from ranges** on it.
3. Add a range for your part.

From then on:

- free addresses, **Add pool** and the utilisation count only the ranges
- a new address outside them is refused. One that was there before stays, and can still be edited
- no [gateway](../features/prefix-crud.md#gateway) is added outside them

Until you add a range, the prefix has no free addresses.

## RIRs and aggregates {#rirs-aggregates}

A **RIR** is who gave out the addresses, such as RIPE or ARIN. You can also add one for private space, and tick **Private space**.

An **aggregate** is a whole block from a RIR, such as `10.0.0.0/8`. Your prefixes are inside it. Its page lists them, and for IPv4 shows how much
is used. A network that exists in two VRFs is counted once.

Add the RIR first, under **IPAM → RIRs**, then the aggregate under **IPAM → Aggregates**. A RIR with aggregates can't be deleted.

??? note "Two aggregates for the same block"
    Old versions could store a block twice in different spellings, such as `2001:DB8::/32` and `2001:db8::/32`. The upgrade leaves both. An
    administrator of the server lists them with `manage.py check_aggregates`. Delete one of each pair.

## ASNs {#asns}

An **ASN** is the number of an autonomous system. It can have a RIR and one or more sites, and can exist once in the tenant. Add it under
**IPAM → ASNs**, and use it in [BGP](../features/routing/bgp.md).
