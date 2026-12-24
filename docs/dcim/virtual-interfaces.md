---
icon: lucide/git-branch
---

# Virtual interfaces and LAGs

Not every interface is a real port. Loopbacks, tunnels, VLAN interfaces and LAGs are added like [other interfaces](interfaces.md), with the fields below.

## Virtual interfaces {#virtual-interfaces}

Tick **Virtual interface**, or choose the type **Virtual**, **Bridge** or **LAG**. A virtual interface isn't on the device's panel, can't have a cable, and isn't counted as a port, unless **Count virtual interfaces as ports** is on under
[**Settings → Devices & maps → Devices → Port counting**](../reference/app-settings.md#devices-port-counting).

## LAG {#link-aggregation-lag}

1. Add an interface such as `Po1`, `ae1` or `bond0` with the type **LAG**.
2. Under **Bundle**, choose the protocol: static, LACP or PAgP. Set the LACP mode and **Min links** if you need them.
3. On each port that belongs to it, set **LAG / aggregate** to this interface.

The LAG's page has its members, the speed of all together, and the LAG at the other end. Two LAGs at the other end mean an MLAG or vPC. It warns when there are fewer members than **Min links**.

In a stack, add the LAG once, on the master. The ports of every member can use it.

## Subinterfaces {#sub-interfaces-nesting}

Set **Parent interface**, for example `ae1` on `ae1.100`. The list shows it under its parent.

## Bridges {#bridges}

Add an interface of the type **Bridge**, and set **Bridge** on each member.

The parent, LAG or bridge must be on the same device or in the same [stack](virtual-chassis.md).
{ #quick-reference }
