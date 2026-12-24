---
icon: lucide/git-branch
---

# VRFs and route targets

A VRF is a routing table of its own. The same network can exist in two VRFs, for example for two customers. Prefixes and addresses without a VRF
are in the **Global** table.

## Add a VRF {#vrfs}

1. Open **IPAM → VRFs** and press **Add VRF**.
2. Type the **Name**. It can be used once in the tenant.
3. Type the **Route Distinguisher** if you use one, such as `65001:100`.
4. Under **Route targets**, pick what it imports and exports.
5. Save.

You need *add* on VRFs. The **Color** is used wherever the VRF is shown.

Each VRF can hold the same prefix or address once. An address always has the VRF of its prefix. When you move a prefix to another VRF, its
addresses and ranges go with it.

## Route targets {#route-targets}

A route target is a value such as `65000:100` that says which routes a VRF takes and gives. Add them under **IPAM → Route targets**. Several
VRFs can use the same one.

| Field on the VRF | Meaning |
|---|---|
| **Import targets** | Routes with these are taken into the VRF |
| **Export targets** | The VRF puts these on its own routes |

## The VRF's page

The tabs show everything in the VRF: prefixes, addresses, VLANs, BGP sessions and static routes. **Prefixes** and **IPs** can be
[browsed as a tree](../features/prefix-crud.md#browse-by-tree).
