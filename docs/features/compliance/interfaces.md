---
icon: lucide/ethernet-port
---

# Rules on interfaces

A rule can ask what the interfaces of a device or VM are like. For example: *Gi1/0/1 is up and in VLAN 10*. It works in
[compliance rules](../compliance.md) and in [automatic tags](../automatic-tags.md).

## Make one {#make}

1. Pick the field **Interface**.
2. Pick how many you ask for.
3. Fill in **Name** and **Link**. **+ More** has the rest.

All rows are about the same interface. The line below reads the condition back to you, such as *Has an interface named
Gi1/0/1 with link up, in VLAN 10.*

| Pick | Matches when |
|---|---|
| **has one** | One interface fits everything you fill in |
| **has at least**, **has fewer than** | As many fit as you say |
| **has none** | No interface fits |
| **every one** | All interfaces of the first list are as the second list says |

For *every one*, the first list says which interfaces, such as the name *Gi1/0/4\**. The second says what they must
have, such as **Cable** *Yes*.

## What you can ask {#parts}

| Row | Looks at |
|---|---|
| **Name** | The name. `*` stands for anything. Several with a comma: one of them is enough |
| **Link** | Up or down, as last read by [SNMP](../snmp-discovery.md) |
| **Cable** | Whether a cable is documented, or the interface is marked as connected |
| **VLAN** | The number, untagged or tagged. An interface that is tagged for all VLANs is in each of them |
| **One specific VLAN** | One VLAN of yours, when several have the same number |
| **Mode**, **Enabled**, **Type**, **Speed**, **In a LAG**, **VRF** | What is documented on the interface |
| **Connected to role** | The role of the device at the other end of the cable, through patch panels |
| **IP address** | An address or a prefix, such as `10.0.10.0/24` |
| **Address status** | The status you gave the address |
| **Address in monitoring** | Up or down, as on the page of the address |

The last three are about the same address. **Cable**, **Type**, **In a LAG** and **Connected to role** are only there
for devices.

## Examples {#examples}

| You want | Make |
|---|---|
| Port 1 is up and in VLAN 10 | **has one**: Name `Gi1/0/1`, Link *Up*, VLAN `10` |
| Every uplink has a cable | **every one**: Name `Te1/1/*`, must have Cable *Yes* |
| Two links that work | **has at least** 2: Name `Te1/1/*`, Link *Up* |
| Nothing left in VLAN 1 | **has none**: VLAN `1` |
| The management address answers | **has one**: IP address `10.0.10.0/24`, Address in monitoring *Up* |

## Not checked {#not-checked}

Danbyte doesn't guess. An object is **Not checked** when:

- the device was not read by SNMP lately, or the last try failed, and the answer depends on a link
- the address isn't monitored, and the answer depends on its state
- **every one** is asked, and it has no such interface. The preview then says so: *12 devices have no interface named
  Gi1/0/4\*.*

The preview also says how old the links are.

## Who can make one {#access}

You need to be allowed to view interfaces, and IP addresses for the rows about an address.
