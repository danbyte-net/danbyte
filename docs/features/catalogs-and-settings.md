---
icon: lucide/list-checks
---

# Statuses and roles

A status says where an object is in its life, such as *Active* or *Planned*. A role says what it is for. You can change both to fit your network.

| Roles of | See |
|---|---|
| Devices | [Device types and roles](../dcim/device-catalog.md) |
| Prefixes | [Prefix roles](prefix-crud.md#prefix-roles) |
| IP addresses | [Below](#ip-roles) |

## Statuses {#statuses}

One status can be used for many kinds of objects, so *Active* looks the same everywhere. Danbyte comes with the usual ones.

1. Open **Customize → Statuses** and add one.
2. Type a **Name** and pick a **Color**.
3. Under **Available to**, tick the kinds of objects that can have it.
4. Under **Default for**, tick those that get it when they are new. Each kind has one default.
5. Save.

You need *add* on statuses. If an object has a status that is no longer available to it, it keeps it.

| Switch | What it does | For |
|---|---|---|
| **Counts as available** | The address is free to use | IP addresses |
| **Requires a note** | Asks for a note | IP addresses |
| **Planned** | Not there yet. A cable is drawn dashed, a device counts as arriving | Devices, racks, cables, parts |
| **Pauses checks** | No checks and alerts for the device. Only with **Planned** | Devices |
| **Suppresses alerts**, **Closes the event** | See [Maintenance](maintenance.md#statuses-come-from-the-catalog) | Maintenance and outages |

To leave out addresses with a status from all checks, see [Addresses that are never checked](../monitoring/checks.md#addresses-that-are-never-checked).

### Give the results of checks other names {#naming-a-monitoring-check-state}

A check is *Up*, *Degraded*, *Down*, *Unknown*, *Stale* or *Skipped*. Tick **Speaks for a check state** on a status to show its name and color instead, for example *Critical* for
*Down*. Webhooks and the API still say `down`. Each state can have one status.

??? note "Two defaults after 0.17.0 or 0.17.1"
    Those versions could set the default of Danbyte beside yours. Open the status you want, and save it as the default. The other one then loses it.

## IP roles {#ip-roles}

Add them under **IPAM → IP roles**, such as *Gateway*, *Loopback* or *VIP*.

| Switch | What it does |
|---|---|
| **Gateway role** | [New gateways](prefix-crud.md#gateway) get this role. Only one role can have it |
| **Virtual** | The address is shared, and not of one interface |

## Delete one {#managing-the-catalogs}

Danbyte first says how many objects use it.
