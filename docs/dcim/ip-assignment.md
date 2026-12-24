---
icon: lucide/link
---

# IP addresses on interfaces

Each interface on a device's **Interfaces** tab has two buttons, and so has its **IP addresses** tab.

| Button | For |
|---|---|
| **Add IP** | An address that isn't in Danbyte yet |
| **Assign IP** | An address that is already there |

## Add a new address {#add-a-new-ip}

1. Press **Add IP** at the interface.
2. Pick the prefix under **Subnet**. Filter by site or VRF if the list is long.
3. Type the rest of the address, or press **Next free**.
4. Save.

The prefix is needed because it says in which VRF and at which site the address is.
{ #why-you-pick-a-subnet-first }

In a prefix with ranges you can also pick a range. When the prefix [only gives out addresses from its ranges](../features/ipam-objects.md#ip-ranges), you must.

### Networks between two sites {#tunnel-and-transit-networks-between-sites}

A tunnel or a WAN link belongs to two sites. Leave the site of its prefix empty, and it can be picked at both. For a prefix that has a site, choose **Any site** in the filter.

## Assign an address that exists {#assign-an-existing-ip}

1. Press **Assign IP** at the interface.
2. Filter by site, VRF or prefix, or type a part of the address or the DNS name.
3. Pick it and press **Assign**.

Only addresses without a device are shown. Turn off **Hide assigned** to see all. Assigning one that is in use moves it here.

You can also start from the address, and set its device and interface on its form.
{ #seeing-whats-attached }

## The switch a host is behind {#switch-switch-port-link-l2-edge}

An address also has **Switch** and **Switch port**: the access port through which the host is reached. Set them on the address, or let SNMP suggest them.
{ #discovering-it-from-snmp-accept-manually }

1. [Poll the switch](../features/snmp-discovery.md#poll-a-device).
2. Open its **SNMP** tab. The suggestions are in the list of differences.
3. Press **Accept** at each, or **Sync all**.

Danbyte finds them from the ARP table and the MAC table. Nothing is changed until you accept.
