---
icon: lucide/plug
---

# Pluggables

Pluggables are the models of what goes in a port: transceivers, plugs, cords and DAC cables. Danbyte draws them in 3D. They come with [model packs](model-packs.md). Find them under **DCIM → Modules & parts →
Pluggables**.

The transceivers you own, with their serial numbers, are under [Transceivers](inventory.md#transceivers).

The list shows for each part which types of ports it fits, how many part numbers it stands for, and how many ports use it. Blanking panels, cable managers and shelves for racks are here too.

A power outlet shows the plug that matches the inlet at the other end of the cable. A combination outlet, such as C39 or 4-in-1, then shows a C14 or a C20 plug.
{ #the-list }

## A pluggable's page {#a-pluggables-page}

The **Overview** has the facts and the part in 3D. **With cord** puts the cord in a transceiver, and **Cable** shows it in the color of each type of fibre.

A cable manager's **Usage** lists the racks it is in. For the other parts, **Usage** lists every port that shows this part, and why:
{ #usage }

| Source | Means |
|---|---|
| **Set by hand** | Someone picked it on the transceiver |
| **Part number** | The transceiver has one of its part numbers |
| **Fallback** | The port has a cable but no recorded transceiver, so a general part is shown |

## Change a pluggable {#editing}

**Edit** changes the ports it fits, its part numbers, the standard, wavelength, reach, and how its cable is drawn. **Replace model** uploads another 3D model. It needs *change* on pluggables.

What you change is marked **Changed by hand**, and an update of the pack leaves it alone. **Give back to pack** takes off the marks. The next update then sets the pack's values again.
{ #changed-by-hand }

A part that a port uses can't be deleted.
{ #deleting }

Use the API: [Inventory API](../reference/api/inventory.md#pluggables).
