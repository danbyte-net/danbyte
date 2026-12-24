---
icon: lucide/bookmark
---

# VLANs

A VLAN has an ID from 1 to 4094 and a name, and belongs to a site or a group. Interfaces and prefixes point to it. Find them under
**IPAM → VLANs**.

| To | See |
|---|---|
| Put a VLAN on a port | [Interfaces](../dcim/interfaces.md) |
| Stretch a VLAN between sites | [L2VPN](../features/l2vpn.md) |
| Say which firewall zone it is in | [Zones](../models/zone.md) |

## Add a VLAN {#vlans}

1. Open **IPAM → VLANs** and press **Add VLAN**.
2. Type the **VLAN ID** and the **Name**.
3. Pick the **Site**, or a **Group**.
4. Save.

You need *add* on VLANs.

| Field | Worth knowing |
|---|---|
| **Status** | *Active*, *Reserved*, *Deprecated*, or [one of your own](../features/catalogs-and-settings.md#statuses) |
| **VRF** | The routing table its interface (SVI) is in. For information only |
| **Color** | Used wherever the VLAN is shown. Without one, the color of its zone is used |
| **Zone** | Its [firewall zone](../models/zone.md) |

A prefix on the VLAN that is in another VRF gets the mark *VLAN is in another VRF* on its page.

## Where an ID must be unique {#where-a-vlan-id-has-to-be-unique}

| The VLAN has | Its ID can exist once |
|---|---|
| A group | In the group, at all its sites |
| A site and no group | At that site |
| Neither | In the tenant, among the VLANs without a site and group |

So two sites can both have VLAN 105. They are different networks.

!!! note "VLAN IDs that are read from a switch or a hypervisor"
    Danbyte looks for the VLAN at the site of the device: first the VLANs of the site, then a group of the site or cluster, then the VLANs without
    a site. If two fit equally well, it assigns none. SNMP adds a VLAN it doesn't know at the site of the device.

## VLAN groups {#vlan-groups}

A group holds VLANs that belong together, such as those of a campus. Add one under **IPAM → VLAN groups**.

- **Min VID** and **Max VID** are the IDs it can hold. A smaller range is refused while a VLAN is outside it. The IDs are named.
- A group can belong to a site or a cluster.
- A group with VLANs in it can't be deleted. Move or delete the VLANs first.

## Prefixes on a VLAN {#prefixes-on-a-vlan}

The **Prefixes** tab of a VLAN shows the networks it carries.

- **Assign prefix** puts existing prefixes on it. One that is on another VLAN is moved.
- **Add prefix** makes a new one.

You need *change* on prefixes for the first, and *add* for the second.

## Many at once {#changing-many-vlans-at-once}

1. Tick VLANs in the list. **Select all** above the table takes all that the filters show.
2. Choose **Edit**, **Export** or **Delete** in the bar at the bottom.
3. In **Edit**, set only what you want to change. *(keep)* leaves a field as it is.

Moving VLANs to another group or site is checked for each ID. If one doesn't fit, nothing changes, and the message names it.
