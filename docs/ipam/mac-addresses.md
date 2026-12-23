---
icon: lucide/fingerprint
---

# MAC addresses

Danbyte shows where each MAC address is recorded, and on which switch port it is connected. Find them under **IPAM → MAC addresses**.

| Tab | Shows |
|---|---|
| **Recorded** | MAC addresses on interfaces, VMs, IP addresses and MAC objects in Danbyte |
| **Learned** | MAC addresses your switches have seen, with port, VLAN, IP address and name |

You need *view* on MAC addresses. You then see only the interfaces, addresses and devices you can view. The learned ones come from
[SNMP](../features/snmp-discovery.md#mac-tables).

## Find where a MAC is connected {#where-is-this-mac}

1. Type the MAC address in the [search](../features/search.md), in any notation.
2. Open it. The **Overview** answers:

| Row | Shows |
|---|---|
| **Location** | Switch, port and VLAN, since when, and when it was last seen |
| **IP** | Its addresses, and where each is from: ARP, DHCP or an address in Danbyte |
| **Name** | The interface or VM that has it, or else a name from DNS or DHCP |

*Behind* a switch means that Danbyte saw it only on an uplink. The host is then on a switch that Danbyte doesn't ask. *Gone* means that no switch
reports it any more.

The **Observed** tab lists every port that has seen it. A host that moved has two rows. Old rows are kept for 30 days, unless
**Delete MACs not seen for** is changed in the [SNMP settings](../features/snmp-discovery.md#mac-tables).

What counts as an uplink is on [SNMP](../features/snmp-discovery.md#uplinks).

## Vendors {#vendors}

Danbyte shows the vendor of a MAC address after you load the list of the IEEE. It isn't included.

1. Open **Settings → Monitoring → SNMP → MAC vendors**.
2. Fetch the list, or upload it as CSV. It can come from [maclookup.app](https://maclookup.app/downloads/csv-database) or the IEEE (`oui.csv`,
   `mam.csv`, `oui36.csv`).

Without internet access, turn on **Download with my browser**. Your browser then fetches it and hands it over.

*Locally administered* means that the address was made up, for example by a hypervisor, and isn't from a vendor.

### Your own ranges {#vendor-ranges}

If you give out MAC addresses yourself, press **Vendor ranges** and add the first digits (2 to 11) with a name. **Next free in range** in the
**Add MAC** form then offers a free address. Danbyte refuses to use an address in your range twice. Other MAC addresses can be on several
interfaces, as with VRRP.

## MAC objects {#first-class-mac-objects}

A MAC object gives a MAC address a description, tags and [custom fields](../features/tags-and-custom-fields.md). SNMP discovery adds them, or you
press **Add MAC**. With **Vendor** you correct a wrong vendor.

Deleting the object doesn't remove the MAC address from the interface. Deleting the interface keeps the object, without an interface.

## Remove many {#removing-macs-in-bulk}

1. Tick them in the list and press **Remove**.
2. Choose what to remove, and confirm.

| Choice | You need |
|---|---|
| **Delete MAC objects** | *delete* on MAC addresses |
| **Clear from interfaces** | *change* on interfaces or VM interfaces |
| **Unpair from IP addresses** | *change* on IP addresses |

What you can't change stays, and the dialog says how many. An address that comes from DHCP or a hypervisor comes back at the next sync if it is
still there.

Use the API: [MAC addresses and search API](../reference/api/macs.md). How it works inside:
[Search and MAC addresses: how it works](../architecture/search.md#mac-list).
