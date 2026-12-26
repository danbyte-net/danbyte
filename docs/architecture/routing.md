---
icon: lucide/route
---

# Routing: how it works

How [routing](../features/routing.md) is built, with the reasons. For developers of Danbyte. The app is `routing/`. Every field and constraint is in the [routing models](../models/routing.md).

## Two kinds of objects

Lists, policies, peer groups, areas, keychains and profiles are for the tenant and have a name. A rule of a list has no tenant of its own and is reached through its list.

Instances, sessions, routes and interface rows are for one device or VM, never both (a check constraint). Their site is that of the device, so permissions for a site need no field of their own (`auth_api/site_paths.py`).

## Which value is used

`BGPSession.effective()` works out what a session ends up with: session, then peer group, then instance (only BFD and its profile). `effective_afs()` does the same for each address family, with four steps: the family of the session, the session, the family of the group, the group.

So a policy on the session beats one on a family of its group. An empty value always means *use the next one*, which is why every such field can be `null`.

- The API returns both, `effective` and the own values. A template gets only the ones in use and never has to work them out.
- **Restart after** and **Warning only** exclude each other in a row. When inheriting brings both, the more specific one wins. Without a maximum, all three details are left out.
- A detail on a family without a maximum anywhere above it is refused. On the session it isn't, because it can be for a family that has one.
- `address_families` on a session is the older list of the rows that are on. Signals in `routing/apps.py` keep the two the same. Removing a family there deletes an empty row, and turns off a row with values, so that no policy is lost.

iBGP or eBGP is never stored. It follows from the two AS numbers.

## An address in another table {#handoff}

A session's local address must be in the VRF of its instance. A wrong pick from the list is the usual reason for another VRF.

The exception is an address on an interface of the session's own device: it counts for the table of that interface. That is the case where a `/31` is filed in the VRF of the customer but the other router has it in Global. An address on another device, or on no interface, follows the rule. The interface becomes `update_source`, which FRR needs for BFD over several hops.

## The overlay

- A VNI is the identifier of an L2VPN, and is typed only there. A `vxlan` interface points to it and has no number of its own.
- `resolve_membership_vlan()` finds the VLAN of a VNI on a leaf: its own, the termination at the site, then the only termination.
- The anycast gateway is one address on an FHRP group. The rule that an address exists once in a VRF would refuse one for each leaf.
- The members of an Ethernet segment are in the table that Django had made for the plain relation. Migration `0016` took it over without copying, so its `id` is a number and not a UUID.
- LDP has no VRF, because labels are for the Global table.

## Rendering

`routing_context(device)` in `routing/render.py` builds the [`routing` block](../features/routing-templates.md#rendering-a-config): plain sorted dictionaries, never a secret. `ready()` registers it with `api.export_templates.register_context_provider`, so `api` doesn't import `routing`.

It has only what the device uses, so that a template can print all it gets. A template should never need a mapping of its own, which is why some values are there in two forms, such as `level_frr`.

`<keychain:NAME>` is a promise to tools that push configurations (`KEYCHAIN_PLACEHOLDER_RE`). Don't change it.

`routing/tests_render.py` reads the two templates from the docs page and runs them on the demo fabric. **A change to the code blocks on that page is tested.**

## Deleting

What is in use is kept, in a single delete and in a bulk one, with the same words. Permissions are checked first: a user who can't delete a row gets 403 or 404, and not the reason it is in use.
