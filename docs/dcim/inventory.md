---
icon: lucide/cable
---

# Transceivers {#transceivers}

Danbyte can keep which transceiver is in each port, with its part number and serial number. All of them, also the spare ones, are under **DCIM → Modules & parts → Transceivers**.
{ #transceivers-list }

A transceiver is a part in the [inventory](stock.md), of the kind **Transceiver**.

## Record the one in a port {#setting-a-ports-transceiver}

1. Open the interface and press **Set** at **Transceiver**.
2. Choose where it comes from:
    - **On this device**: a spare one that is already on its list;
    - **From stock**;
    - **New**: pick the **Pluggable** and fill in the serial number. The other fields come from the pluggable.
3. Save.

You need *change* on inventory items at the device's site.

**Change** puts in another. The old one stays on the device as a spare. **Remove** asks [where it goes](stock.md#removing-a-part).

| Field | |
|---|---|
| **Part ID** | The part number, such as `SFP-10G-SR`. It also decides [what is drawn in 3D](model-packs.md#which-parts-a-port-shows) |
| **Standard** | Such as `10GBASE-SR` |
| **Connector** | LC, SC, MPO-12, MPO-16, RJ45, DAC, AOC or Other |
| **Wavelength (nm)**, **Reach (m)** | |

- The port must be one for transceivers, such as SFP+ or QSFP28. A port has one at most.
- While it is in the port, the port can't get another kind of type.
- When the port is deleted or its module is taken out, the transceiver stays on the device.

## Find one

The list can be filtered by part, standard, device and site, and by **In a port** or **Spare**. Search also finds serial numbers.

Interface lists can show a **Transceiver** column. The part number links to its [pluggable](pluggables.md).
{ #where-transceivers-show }
