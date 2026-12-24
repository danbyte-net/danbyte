---
icon: lucide/workflow
---

# OSPF, IS-IS and EIGRP

Each of these has an **instance** on a device or VM, with the interfaces that take part. Add it on the **Routing** tab of the device.

1. For OSPF, first add your areas under **Routing → OSPF → Areas**.
2. Open the device's **Routing** tab and press **Add instance** at the protocol.
3. Fill in the instance and save.
4. Add the interfaces on its card, each with its own settings.

An interface can be in an instance once. An empty field on it means the value of the instance, or of the device. For keys, pick a
[keychain](policies.md#keychains).

## OSPF {#ospf}

An area has an ID, `0` or `0.0.0.0`, and a kind: normal, stub, totally stubby, NSSA or totally NSSA.

| Instance | Interface |
|---|---|
| Process, version (OSPFv2 or OSPFv3), VRF, router ID | Area, cost, network type, priority |
| Reference bandwidth in Mbit/s | Hello and dead timers |
| **Passive by default**, **Default originate**, BFD | Passive, MTU ignore, BFD |
| What it redistributes | Authentication and keychain |

A device can have one instance for each VRF, version and process.

## IS-IS {#is-is}

| Instance | Interface |
|---|---|
| Process, **NET** (such as `49.0001.0000.0000.0011.00`), router ID | IPv4, IPv6 or both |
| Level 1, 2 or 1-2, metric style | Level, metric, and a second metric for level 2 |
| Authentication and keychain, BFD | Network type, passive, hello interval and multiplier |
| What it redistributes, with family and level | Hello authentication, BFD |

A device can have one instance for each process.

**Timers & LSP** has the less common settings. **Overload on startup** (1 to 86,400 seconds) keeps traffic away from a router that has just started,
until BGP is ready. The five **SPF delay** values must be set together, or not at all.

What Danbyte has no field for, such as multi-topology, can be stored in `extra` through the API.

## EIGRP {#eigrp}

| Instance | Interface |
|---|---|
| AS number (1 to 65535), and a name for named mode | Passive, split horizon |
| Router ID, K values (such as `1 0 1 0 0`) | Hello and hold timers, bandwidth in percent |
| Variance, maximum paths, **Passive by default**, **Stub** | Summary addresses |
| BFD, what it redistributes | MD5 or HMAC-SHA-256 with a keychain, BFD |

A device can have one instance for each VRF and AS number.
