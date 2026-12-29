---
icon: lucide/cable
---

# Cables

A cable connects two ports. Danbyte can follow a connection from end to end, also through patch panels, and knows which ports are free. Find cables under **DCIM → Connections → Cables**.

## Connect two ports {#connect-two-ports}

1. Press **Add cable**. Or press **Connect cable** at a free port, and side A is filled in.
2. At **A side**, pick the **Device** and the type of port, and tick the port.
3. Do the same at **B side**.
4. At **Cable type**, type something like `cat6a blue 2` and press ++enter++. It fills in the medium, color and length. Without [cable types](cable-types.md), pick the **Medium** and fill in the **Length** and **Color** yourself.
5. Press **Create cable**.

You need *add* on cables. A port can have only one cable. For a cable to a site you may not change, the form asks that site to
accept it first. See [Links between sites](../features/planning/changes.md#links-between-sites).
{ #connecting-from-a-port }

**Save and add another** (++ctrl+enter++) goes on with the next free port at both ends. The cables you made are listed below, each with an undo.
{ #save-and-add-another }

### Many cables at once {#cabling-a-run-of-ports}

1. On the form, choose **Many at once**.
2. Pick the device on each side and tick its ports. **All** ticks every free port.
3. Check **Pairs**. The first port on side A goes to the first on side B, and so on.
4. Press **Create N cables**, at most 256. If one can't be made, none are.

On a [floor plan](../features/floor-plans/cables.md#connect-to-plan-new-cables), **Connect to…** finds fitting free ports for you.
{ #planning-cables-on-a-floor-plan }

### Breakouts and trunks {#connection-shapes}

One end can have several ports, also on several devices. One QSFP port to four servers is a single cable with one port at side A and four at side B. All ports at one end must be of the same kind.

### What can be connected {#what-connects-to-what}

| Port | Goes to |
|---|---|
| Interface | Interface, front or rear port, circuit |
| Front or rear port | Everything except power |
| Console port | Console server port, front or rear port, aux port |
| Console server port | Console port, front or rear port, aux port |
| Aux port | Aux port, console port, console server port, front or rear port |
| Circuit | Interface, front or rear port, circuit |
| Power port | Power outlet, power feed |

### A circuit {#cabling-a-circuit}

On either side of the form, choose **Circuit** in place of **Device**. Pick the circuit and its side, **A** or **Z**. The trace of a port then ends at the circuit.

## Patch panels {#patch-panels}

A patch panel is a device with front ports and rear ports. Each front port belongs to a place on a rear port. Connect the cables to the ports of the panel, and Danbyte follows the connection through it.

Put the number of the outlet or the room in the **Label** or the **Description** of the port. You then see it when you pick a port. For the fibres in a trunk, see [Fibre strands](fiber.md).

## Follow a connection {#tracing-a-connection}

A cable's page shows the whole way from end to end. Its **Trace** tab, and that of an interface, also draws it as a map that you can export. **Incomplete** means that it ends before a port at the far side. See
[Follow a cable](../features/topology/layers.md#trace-maps).

All cables together are on the [topology map](../features/topology.md).
{ #topology-map }

## Keep a port free {#port-reservations}

When you know that a port will be needed, but not yet for what, reserve it. Use the bookmark at the port, or **Reserve port** on its page, and write a note.

The port is amber and counts as reserved. In a rack's 3D view and in the 3D room, its card shows the note and who reserved it. The reservation ends when a cable is added to the port. All of them are under **DCIM → Connections → Port reservations**.

When a cable is in a port but not yet in Danbyte, choose **Mark connected**.

## Length {#length}

A length that you fill in stays. An empty one is filled in from the [route on the floor plan](../features/floor-plans/cables.md#lengths), and kept up to date. In a rack, the [route of the cable](racks/cables.md#cable-ways) counts too.
**Replace measured length** lets the route replace yours.

## Other fields {#cable-status-color}

- **Status** is from your own catalog. One that is marked *Planned* reserves the ports.
- **Medium** has copper, coax, fibre, power and USB. Type `om4` or `dac` to find it. See [Types of interfaces and cables](type-taxonomy.md).
  { #cable-type }
- **Size** has the **Outer diameter** and the **Minimum bend radius**, when they aren't those of the [cable type](cable-types.md#what-a-cable-takes).
  { #size }
- **Proxmox VNet** is for a cable between two virtual routers on Proxmox: the id of the VNet, at most 8 lowercase letters and digits, beginning with a letter. See
  [Network plan](../features/virt-proxmox.md#network-plan).
  { #proxmox-vnet }

## Change many cables {#change-many}

Tick them in the list and press **Edit**. You can change the cable type, status, color, description, tags and custom fields.

## Remove a cable

Press **Disconnect cable** at the port, or **Delete** on the cable. When a device or port is deleted, a cable that has no port left at that end is deleted too.

`manage.py check_dcim_integrity` lists old cables with an empty end or with ends that don't fit. It changes nothing.

Search finds cables by label, medium, cable type, port and device.
{ #finding-cables }

Use the API: [Cables and interfaces API](../reference/api/cabling.md). How it works inside: [Cabling: how it works](../architecture/cabling.md).
