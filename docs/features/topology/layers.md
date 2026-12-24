---
icon: lucide/layers
---

# Topology: circuits, neighbours and dependencies

The map can show more than cables. Circuits are always on it. Unknown neighbours and dependencies are off until you turn
them on under **Display**.

## Provider networks {#provider-networks}

A circuit from one of your sites to a [provider network](../circuits.md#provider-networks), such as an MPLS service, ends at a card
for that network. All circuits to it meet there. Click the card for the circuits, and a line for its circuit.

The line starts at the device the circuit is cabled to, also through patch panels. A circuit that isn't cabled shows only on a
map grouped by site.

The card has the [color of the provider](../circuits.md#provider-colors), and the line the color of the circuit type. You need
*view* on circuits and on provider networks.

## Circuits between two sites {#circuits-between-sites}

A circuit with both ends at your own sites is a dashed line between the two devices, with its circuit ID. Both ends must be cabled
to devices that are on the map. You need *view* on circuits and on both devices.

## Unknown neighbours {#unknown-neighbours}

**Display → Unknown neighbours** shows what your switches see over LLDP and CDP and that isn't in Danbyte.

- Each is a dashed grey card. A switch with more than four gets one card with a count, such as *14 phones · 3 access points*.
- Click a card for its address, MAC address and ports. **Add this device** opens the device form filled in, and adds the ports and the cable
  too. See [Neighbours](../neighbours.md#add).

Neighbours that are devices you may not view aren't shown, not even as unknown.

## Dependencies {#dependencies}

**Display → Dependencies** draws an arrow for each [dependency](../../dcim/dependencies.md) between two devices on the map. The arrow
points the way an outage spreads. The color and the line are those of the medium. You need *view* on device dependencies.

They aren't in exports, and not on a map grouped by site or location.

### What if this fails? {#what-if}

Right-click a device and choose **What if this fails?**. The other cards fade, and the affected ones get a ring:

| Ring | Means |
|---|---|
| Thick red | The device you asked about |
| Red | Goes down with it |
| Dashed amber | Loses redundancy, but still has another way |

The panel lists the devices. **Plan maintenance** starts a [maintenance event](../maintenance.md#events) with
them. Devices that aren't on this map are counted too.

## Follow a cable {#trace-maps}

The **Trace** tab of a cable or an interface shows the whole way from end to end, as a line of ports and as a map. It is marked
**Incomplete** when it ends before it reaches a port at the far side.

A trace goes through:
{ #pass-through-tracing }

- a patch panel, from front to rear port and back;
- a PDU, from an outlet to the inlet that feeds it. It doesn't go from an inlet to the outlets, because there are many.

A device's **Topology** card shows the same for each of its cabled ports under **Paths**, and its nearest neighbours under
**Map**. **Open in Topology** opens the large map there.
