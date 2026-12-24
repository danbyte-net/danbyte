---
icon: lucide/funnel
---

# Policies, keychains and BFD

These have a name and are used on many routers: in BGP sessions, in redistribution and on interfaces. They are under **Routing → Policy** and
**Routing → Profiles**.

## Prefix lists {#prefix-lists}

1. Open **Routing → Prefix lists** and press **Add prefix list**.
2. Type a **Name** and pick IPv4 or IPv6.
3. Add a rule for each line: permit or deny, and the **Prefix**.
4. Type **ge** and **le** if the rule must also match smaller networks, for example `10.0.0.0/8 ge 24 le 32`.
5. Save.

Rules are read in the order of **Seq**. A new one gets the last number plus ten. The prefix must be the network address: `10.0.0.1/8` is refused.

## Communities and community lists {#communities-and-community-lists}

A **community** gives a value a name, such as `65000:100` = `CUSTOMER-ROUTES`. It is standard, large or extended.

A **community list** has rules that match communities. The kind **Expanded** matches a pattern instead, such as `^65000:1..$`.

## AS-path lists {#as-path-lists}

Each rule has one pattern. `^65010_` finds routes learned from AS 65010, and `_65020$` finds those that start in AS 65020.

## Routing policies {#routing-policies}

A routing policy is a route map. Its rules are read in order. Each one matches routes, and permits, denies or changes them.

| A rule can match | |
|---|---|
| **Prefix lists**, **Community lists**, **AS-path lists** | One of the lists permits the route |
| **Next hop in** | The next hop is in this prefix list |
| **RPKI state** | Valid, invalid or not found. See [RPKI](rpki.md) |

| A rule can set | |
|---|---|
| **Local pref**, **MED**, **Weight**, **Origin** | The BGP attributes |
| **Next hop**, **AS-path prepend** | For example `65001 65001` |
| **Communities** | With **Additive**, the ones on the route stay |
| **Metric type** | 1 or 2, for OSPF |
| **Continue** | Goes on with another rule after this one |

Something that isn't here can be stored through the API, in `match_extra` and `set_extra`. Your template can use it.

## Keychains {#keychains}

A keychain holds a key that BGP sessions, OSPF, IS-IS and EIGRP sign in with.

1. Open **Routing → Keychains** and press **Add keychain**.
2. Type a **Name**, pick the **Algorithm** and type the **Key**.
3. Save, and pick the keychain on the session or interface.

- The key is kept in the [secret store](../../reference/app-settings.md#security-secrets). Without one, it can't be saved.
- To see it, you need *reveal* on keychains and must [confirm it's you](../../access/prove-its-you.md). It is written to the change log.
- A configuration never has the key. It has `<keychain:NAME>`, which your tool [replaces](../routing-templates.md#keys).

## BFD {#bfd}

Turn on **BFD** for an instance, an interface, a peer group or a session. The timers come from a **BFD profile** (**Routing → BFD profiles**), with
**Min TX** and **Min RX** in milliseconds and the **Multiplier**. Without a profile, the device uses its own timers.

The most specific setting is used: the session, then the peer group, then the instance. For OSPF, IS-IS and EIGRP it is the interface, then the
instance.
