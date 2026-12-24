---
icon: lucide/git-fork
---

# Device dependencies

A dependency says that one device needs another to work: an access switch needs its distribution switch, a remote router its radio link. A cable only says that two devices are connected.

With dependencies, Danbyte can say what goes down with a device, send [one alert](../monitoring/alerts.md#root-causes) for a fault and not one for each device behind it, and fill in what a
[maintenance](../features/maintenance.md#from-a-devices-dependents) affects. Find them under **DCIM → Connections → Dependencies**, and on the **Dependencies** tab of a device.

## Let Danbyte suggest them {#suggest}

1. Press **Suggest…** and pick your core device.
2. Check **Max hops**, 8 at first and at most 20. Leave **LLDP** on to use neighbours without a cable too.
3. Look at the list. Each device depends on its neighbour that is nearer to the core.
4. Tick the right ones and press **Create selected**.

Only cables between interfaces count, also through patch panels. Between two devices at the same distance, the direction comes from the [uplink](../features/snmp-discovery.md#uplinks). If that
isn't clear, nothing is suggested. It needs *add* on device dependencies.

## Add one yourself {#recording-dependencies}

1. On a device, open **Dependencies** and press **Add upstream** for what it needs, or **Add dependents** for what needs it.
2. Pick the devices.
3. Choose the medium, and a **Redundancy group** if there is more than one way.

You can also import a list with the columns `upstream`, `downstream`, `medium` and `redundancy_group`.
{ #import-columns }

**Peer** is for two equal devices, such as two core routers. It is only shown, and not used to work out what fails.

A dependency is refused when it would make a circle, or when the two devices already have one.
{ #what-danbyte-refuses }

### Redundancy {#redundancy}

Give the dependencies that back each other the same **Redundancy group**, such as `uplinks`.

| In the group | The device |
|---|---|
| All devices up | Is fine |
| Some down | Loses redundancy, but works |
| All down | Goes down, and so does what depends on it |

A dependency without a group is alone: when it fails, the device goes down. "Two of three must work" can't be set.

## What if this fails? {#the-dependencies-tab}

On the **Dependencies** tab, **What if this fails?** lists the devices that go down or lose redundancy. **Plan maintenance** makes a maintenance with them.

The other view shows what the device needs and what needs it, with their status. It warns when a device above is checked too slowly for [root causes](../monitoring/alerts.md#root-causes).

The [topology map](../features/topology/layers.md#dependencies) and the [site map](../features/site-map.md#dependencies) can draw them.
{ #on-the-maps }

## Media {#media}

A medium says what the dependency runs over, and how it is drawn. They are under **DCIM → Devices → Dependency media**. You start with Ethernet, Fibre, Radio, VPN/tunnel, LTE/5G and Satellite, and can change
them. One that is in use can't be deleted.

## Permissions {#permissions-and-sites}

Dependencies and media have their own permissions. A dependency belongs to the site of the device that needs the other. The other device can be at another site, but you must be able to view it.

What fails is worked out with all dependencies. The list only has the devices you may view, and one you may not view reads *Hidden* in the tree.

Use the API: [Cables and interfaces API](../reference/api/cabling.md#dependencies). How it works inside: [Cabling: how it works](../architecture/cabling.md#dependencies).
