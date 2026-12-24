---
icon: lucide/route
---

# Topology: routing and VLANs

Two tabs show how traffic goes instead of where the cables are. They use the same filters and saved views as the rest of the
map.

## The Routing tab {#routing-view}

It shows the devices and VMs that run a routing process or have a static route, in one box for each local AS. A neighbour or next hop
without routing of its own has a dashed edge. The data comes from [Routing](../routing.md).

![Two spines and four leaves in the box of AS65100, with iBGP arrows and dotted IS-IS lines](../../assets/topology/routing.png)

| Line | Drawn as |
|---|---|
| **eBGP** | Thick, with a color for each pair of AS numbers |
| **iBGP** | Thin. An arrow points from a route reflector to its client |
| **OSPF** | Dashed teal, with the area, and the cost when the two ends differ |
| **IS-IS** | Dotted purple, with the level and the metric |
| **Static** | Thin, with an arrow to the next hop and the number of routes |
| **Circuits** | Dash and dot, to a provider network |
| **Cables** | Faint. Off by default |

Click a router for its processes, or a line for its sessions, policies, timers and BFD. The key of a keychain is never shown.

An OSPF or IS-IS line is there when both interfaces run the protocol in the same table and are cabled together or share a
prefix. It says what is documented, not what the routers report.

### Choose what to show

**Display** has **Layers**, **Card lines**, **Checks** and **VRF**. With one VRF you see its sessions and routes, and also the VPNv4 and
VPNv6 sessions of the global table that carry it. Circuits and cables always show.

**Arrange → By AS** lays out the boxes again. Drag the title of a box to move it with its routers.

### Find mistakes {#routing-checks}

Turn on **Display → Checks**. The **Checks** button counts the lines with a problem and marks them red.

| Check | Means |
|---|---|
| One-sided session | Only one of the two routers has the BGP session |
| AS mismatch | The remote AS isn't the AS of the other router |
| Area mismatch | The two ends of a cabled OSPF line are in different areas |
| Hello/dead mismatch | The OSPF timers differ |
| MTU mismatch | The MTU differs, and neither end ignores it |
| Level mismatch | The two ends of a cabled IS-IS line have no level in common |

They compare what is in Danbyte and change nothing. The state of a BGP session isn't monitored here.

## The Logical tab {#logical}

It draws each VLAN as a bar, with the devices and VMs whose interfaces are in it. A solid line is untagged and a dashed one is
tagged, with the names of the interfaces beside it. Click a name to open the interface.

**Filters** has the site and the VLAN group, and **Display** hides the VMs. A badge shows only on a device, VM or VLAN whose status isn't
the default one, such as *Planned*.

## Permissions

Each kind of line needs *view* on its own objects: BGP sessions, OSPF instances and interfaces, IS-IS instances and interfaces,
static routes, or circuits, provider networks and sites. What you may not view is left out, and the rest of the map still opens.
