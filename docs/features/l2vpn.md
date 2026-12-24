---
icon: lucide/waypoints
---

# L2VPN

An L2VPN is a layer 2 service that carries a VLAN between places: VXLAN, EVPN, VPLS, VPWS and others. Find them under **VPN → L2VPNs**.

## Add an L2VPN {#add-an-l2vpn}

1. Open **VPN → L2VPNs** and press **Add L2VPN**.
2. Type a **Name** and pick the **Type**.
3. Type the **Identifier**, the VNI or VC ID.
4. Pick the **Import targets** and **Export targets**, from your [route targets](../ipam/vrfs.md#route-targets).
5. Save.
6. On its page, add a **termination** for each VLAN or interface it carries.

You need *add* on L2VPNs.

- A VNI can exist once in the tenant.
- A VLAN or interface can be in one L2VPN.
- VPWS, EPL and EVPL normally have two terminations. The others have as many as you need.
- With an EVPN type, a **VRF** makes it the L3VNI of that VRF.

Which leaves carry a VNI is on the **VTEPs** tab. See [EVPN and VXLAN](routing/overlay.md).

## Many at once {#the-l2vpn-list}

Tick them in the list for **Export**, **Edit** and **Delete**. **Edit** sets the status, VRF, description, tags and custom fields. A VRF is refused if one
of them isn't an EVPN type. **Delete** first shows which terminations go with them.
