---
icon: lucide/route
---

# Routing

Here you write down how your routers and firewalls forward: static routes, BGP, OSPF, IS-IS, EIGRP and EVPN. Danbyte can then
[make their configuration](routing-templates.md) from it with your own template.

!!! note
    Danbyte doesn't read or change the routing of a device by itself. You enter it, import it, or push it with your own tool.

| To | See |
|---|---|
| Add BGP instances, peer groups and sessions | [BGP](routing/bgp.md) |
| Add OSPF, IS-IS or EIGRP | [OSPF, IS-IS and EIGRP](routing/igp.md) |
| Add prefix lists, route maps, keys and BFD | [Policies, keychains and BFD](routing/policies.md) |
| Add VTEPs, VNIs and MPLS | [EVPN, VXLAN and MPLS](routing/overlay.md) |
| Check who may announce a prefix | [RPKI](routing/rpki.md) |
| Make a configuration | [Routing templates](routing-templates.md) |
| Use the API | [Routing API](../reference/api/routing.md) |

## Where things are

- **On the device or VM.** Static routes and the instances of BGP, OSPF, IS-IS and EIGRP belong to one device or VM. Add them on its
  **Connections → Routing** tab. The lists under **Routing** show those of all devices.
- **For the whole tenant.** Prefix lists, communities, routing policies, peer groups, areas, keychains and BFD profiles have a name and are used on
  many devices. Add them under **Routing**.

![The Routing tab of a leaf switch, with a BGP instance for each VRF, its address families and its sessions](../assets/routing/routing-tab.png)

## Static routes {#static-routes}

1. Open **Routing → Static routes** and press **Add static route**. Or start on the device's **Routing** tab.
2. Pick what it **Runs on**, a device or a VM.
3. Type the **Prefix**, such as `0.0.0.0/0`.
4. Under **Kind**, pick next hop, interface, blackhole or reject.
5. Type the **Next hop**, pick the **Interface**, or both.
6. Save.

| Field | Worth knowing |
|---|---|
| **VRF** | The table the route is in. Empty is the Global table |
| **Table** | The number of a kernel table, for policy routing on Linux. A route has a VRF or a table. 0, 253, 254 and 255 can't be used |
| **Next hop VRF** | The table where the next hop is looked up, for route leaking |
| **IPAM prefix** | The prefix in Danbyte. Its **Static routes** tab then shows this route |
| **Distance**, **Metric**, **Tag** | Empty means the default of the device |

Two next hops for one prefix are two routes. The same path twice is refused, and so is an interface of another device.

## Policy rules {#policy-rules}

A policy rule is one `ip rule` on Linux: it decides by source or destination which table a packet is looked up in. Add it on the **Routing** tab
of the device or VM, or under **Routing → Policy rules**.

| Field | Worth knowing |
|---|---|
| **Priority** | Can be used once for each device and family |
| **Action** | Look up, blackhole, unreachable or prohibit |
| **Table**, **VRF** | Where to look up. One of the two |
| **From**, **To** | Networks. Empty means all |
| **In interface**, **Out interface**, **Firewall mark** | More to match on |
| **Invert** | Matches everything else |

## On virtual machines {#routing-on-virtual-machines}

A VM has the same **Routing** tab: static routes, BGP, OSPF, IS-IS and EIGRP. Its interfaces and addresses are the VM's own. VTEPs, LDP and Ethernet
segments are only for devices. Deleting the VM or device deletes its routing.

## Many at once {#editing-and-deleting-several-at-once}

Tick rows in any list and choose **Edit** or **Delete**.

| List | What **Edit** can set, besides the description and tags |
|---|---|
| BGP sessions | Status, peer group, BFD profile, keychain, import and export policy |
| Static routes | Status, VRF, next hop, distance |
| OSPF, IS-IS and EIGRP instances | Status, VRF |
| BGP instances, VTEPs | Status |

**Keep current** leaves a field as it is, and **Clear** empties it. If one row can't be changed, none are.

**Delete** first shows what goes too, and what is kept because it is in use, such as a peer group with sessions. To turn a BGP session off, set
its status to *Disabled*.

## Who may do what {#permissions-and-audit}

Each kind of object has its own permissions, under **Routing**. With permissions for some sites, a user reaches the routing of the devices at
those sites. The lists for the whole tenant are read only for them. ROAs aren't in any role for a site.

Every change is in the [change log](change-log.md).

How it works inside: [Routing: how it works](../architecture/routing.md).
