---
icon: lucide/image
---

# Device catalog: photos and panels

The panel on a device's page can be a photo with the ports marked on it, or a drawing. Set it up once on the device type. The same photo is used in
[racks](../racks.md), on the [topology map](../../features/topology/diagram.md#photo-nodes) and in 3D.

| You have | You get |
|---|---|
| Ports only | A drawing that Danbyte lays out by itself |
| Ports and your own layout | The drawing as you [arranged it](#faceplate-builder) |
| A photo with marked ports | [The photo](#photo-ports) |

## Add a photo {#rack-face-images}

On the type's **Overview**, add a front and a rear image under **Rack-face images**. A photo is made smaller when a side is over 2,000 pixels.

Danbyte removes the place, camera and other hidden data from every photo, because photos of types can be read without signing in. Don't upload photos that
show your own site.

A type with a [3D model](3d.md) can have its photos [made from the model](../model-packs.md#generated-images). A photo you uploaded yourself isn't replaced.

## Mark the ports on the photo {#photo-ports}

1. Open the **Photo ports** tab. It is there when the type has a photo.
2. Drag a port from the list onto the photo.
3. Drag its corner to the right size. The arrow keys move it, and ++shift++ makes larger steps.
4. Save.

For a row of ports, use **Bulk place**: choose the kind, the first and last port and the number of rows, then click the first and the last port on the photo. You see where they will
be before you place them.

You can also mark disks, power supplies and module bays. A failed part is then red on the panel, and a bay shows whether it is empty.

If one device differs, open **Photo ports** on the device. What you save there is only for that device. **Reset to type layout** goes back.

### Size and scale

- **Use this size everywhere** shows the photo on the device's page in the size it has now in the editor.
- **Calibrate** tells Danbyte how large the photo is. Put the two guides on points you know the distance between, and fill in **Distance (mm)**. Set the dashed line on
  the DIN rail. [Cabinets](../cabinets.md) use this to draw devices in their true size.

A new photo loses its calibration.

## Arrange the drawing {#faceplate-builder}

Without a photo, Danbyte draws the ports in two rows with a gap after twelve. When the real device looks different:

1. Open the **Faceplate** tab and choose **Front** or **Rear**.
2. Drag the ports where they belong. Drop one on the dashed **+** to start a new group.
3. Click a group to set its label, rows, gaps and the unit it is in.
4. Press **Save faceplate**.

![The Faceplate tab, with 48 ports in two rows and nothing left to place](../../assets/catalog/faceplate.png)

- Drag a module bay to its place. The ports of the installed module are drawn there.
- A dashed port is one that the type no longer has. Double-click it to remove it.
- New ports that you haven't placed are added at the end.
- **Reset to auto** deletes your layout.

Module types have the same tab.

## What you see when you point at a port

An administrator chooses the rows of the pop-up under [**Settings → Devices & maps → Devices → Port pop-up**](../../reference/app-settings.md#devices-port-popup).
