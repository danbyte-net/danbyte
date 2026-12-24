---
icon: lucide/arrow-left-right
---

# BGP

BGP has three parts in Danbyte: the **instance** on a device, its **sessions** with neighbours, and **peer groups** with settings that sessions share.

| To | See |
|---|---|
| Add route maps and prefix lists | [Policies](policies.md) |
| Drop routes that RPKI finds invalid | [RPKI](rpki.md) |
| See the sessions as a map | [Routing on the topology](../topology/routing.md#routing-view) |

## Set up BGP {#set-up-bgp}

1. Add your AS number under **IPAM → ASNs**.
2. If many sessions are alike, add a peer group under **Routing → BGP → Peer groups**.
3. Open the device's **Routing** tab and press **Add instance** at BGP. Pick the **AS** and the **VRF**. Empty is the Global table.
4. Add the **address families**, such as `ipv4-unicast`, with their networks and policies.
5. Press **Add session** and fill in the two ends.
6. Save, and press **Create the far end** to get the same session on the other device.

A device can have one instance in each VRF.

## Address families {#instances-and-address-families}

An address family of the instance has the **networks** it announces, **Maximum paths**, an import and an export policy, and what it
**redistributes**: connected, static, OSPF and others, each through a policy.

You can choose `ipv4-unicast`, `ipv6-unicast`, `vpnv4-unicast`, `vpnv6-unicast`, `l2vpn-evpn` and `ipv4-labeled-unicast`.

## Peer groups {#peer-groups}

A peer group has the settings of a kind of neighbour once: remote AS, address families, policies, timers, keychain and more. It isn't tied to a
device. The same group `SPINES` can be used on every leaf.

As **Remote AS**, pick a number, *External* (any other AS) or *Internal* (own AS).

## Sessions {#sessions}

| Field | Worth knowing |
|---|---|
| **Local address** | The address on this device. Its interface is the source of the session |
| **Far end** | An address, or an interface for an unnumbered session |
| **Peer device** | Filled in when Danbyte knows the address |
| **Peer group** | Gives the values for what you leave on *Inherit* |

- Danbyte works out whether the session is iBGP or eBGP from the two AS numbers.
- What neither the session nor its group sets comes from the instance (BFD), or is the default of the device.
- The session's page shows **Effective settings**, which is the result, and **Own values**.
- **Maximum prefix** can have a **Warning threshold** in percent, and either **Restart after** in minutes or **Warning only**.

![A BGP session with its two ends, its effective settings, and its own values that are all set to Inherit](../../assets/routing/bgp-session.png)

**Create the far end** needs a peer device, your local address, and a far address that Danbyte has on that device.

### Local address in another VRF {#vrf-lite-handoffs}

The local address must be on this device, and in the VRF of the instance. Otherwise you get *That address sits in another table than the
instance*.

One case is allowed. Your router gives a customer's VRF to an SD-WAN device, which has it in its Global table. The `/31` between them is in the
customer's VRF in Danbyte. An address on an interface of the session's own device then counts for the table of that interface.

### Different settings for each address family {#address-families-per-neighbour}

The tab **Address families** of a session or peer group has a row for each family, with its own policies and prefix lists. Press **Add family**.
**Activate** off means that the family is turned off for this neighbour.

If a value is set in several places, the first of these is used:

1. the family of the session
2. the session
3. the family of the peer group
4. the peer group

The families are those of the session if it has any, or else those of the group.
