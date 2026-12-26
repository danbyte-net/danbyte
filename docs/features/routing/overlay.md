---
icon: lucide/split
---

# EVPN, VXLAN and MPLS

A VXLAN fabric needs three things in Danbyte: an [L2VPN](../l2vpn.md) for each VNI, a **VTEP** on each leaf, and BGP with the family `l2vpn-evpn`.

## Set up a fabric {#overlay-evpn-and-vxlan}

1. Add an [L2VPN](../l2vpn.md) of the type *VXLAN-EVPN* for each VNI, with the VNI as **Identifier** and its route targets.
2. Add a termination to it with the VLAN of each site.
3. For routing between the networks, add one more L2VPN and pick its **VRF**. It is then the L3VNI of that VRF.
4. Open the **Routing** tab of each leaf and add the **VTEP**: the **Source interface** (the loopback), the **Source IP** and the
   **Anycast gateway MAC**.
5. Add the VNIs of the leaf to the VTEP.
6. Add the family `l2vpn-evpn` to the [BGP](bgp.md) instance and its sessions.

A device has one VTEP. A VNI can exist once in the tenant.

### The VLAN of a VNI

Danbyte finds the VLAN on a leaf in this order:

1. the VLAN you set on the VNI at that VTEP
2. the termination of the L2VPN at the site of the leaf
3. the only VLAN termination, if there is just one

Set it on the VTEP for an L3VNI on NX-OS, which needs a VLAN.

### The gateway on every leaf {#anycast-gateway}

The same gateway address on all leaves exists **once** in Danbyte:

1. Add an [FHRP group](../../ipam/nat.md#fhrp-groups) with the protocol **EVPN anycast gateway** and the address as **Virtual IP**.
2. Add the VLAN interface (SVI) of each leaf to the group.

Don't add the address to each leaf. The second one is refused.

### Interfaces for VXLAN

You don't need them. If you want them, for example for the MTU, add an interface of the type **VXLAN** and pick it as **Interface** of the VNI.

## Servers on two leaves {#multihoming-ethernet-segments}

An Ethernet segment is one server connected to two or more leaves.

1. Open **Routing → EVPN / VXLAN → Ethernet segments** and press **Add segment**.
2. Under **Identity**, choose type 3 with an **ES-ID** and **System MAC**, or type 0 with the full **ESI** of ten bytes.
3. Add the LAG interface of each leaf.
4. Save.

- **Default DF preference** decides which leaf forwards broadcast traffic. The higher one wins. Each interface can have its own on the
  **Interfaces** tab.
- An interface can be in one segment.
- Mark the ports to the spines as **EVPN MH uplink** on the interface. The leaf then stops forwarding for the server when all of them are down.

## MPLS {#mpls-ldp-and-l3vpn}

**LDP** is one instance on a device: router ID, transport address, the interfaces, and whether to give labels to host routes only or to all.

An **L3VPN** is set on the BGP instance of the customer's VRF: **Export to VPN**, **Import from VPN**, **Label export** (`auto` or a number) and
**Next-hop export**. The route distinguisher and the route targets come from the [VRF](../../ipam/vrfs.md). The Global instance needs the family
`vpnv4-unicast`.
