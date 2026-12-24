---
icon: lucide/spline
---

# Fibre strands

A fibre cable has several strands. Danbyte keeps their number, gives each its color and lets you write what it is used for. You can follow one strand through every patch panel.

## Say how much you need {#how-much-you-model-the-modelling-setting}

Under **Customize → Fibre colours**, choose **Fibre modelling** for the tenant:

| Choice | |
|---|---|
| **Off** | A cable is only a cable |
| **Count + colours** | The number of strands, their colors and labels. This is the default |
| **Strand-accurate** | Also how many fibres each connector has, such as 2 for LC duplex or 12 for MPO |

Changing this needs *change* on cables at all sites.

## Label the strands of a cable {#turning-a-cable-into-a-fibre-cable}

1. Open a cable whose type is fibre (`smf` or `mmf`).
2. Under **Fibres** on the **Overview**, set the number of strands.
3. Click a strand and give it a **Label** and a status: in use, spare, reserved, dark or damaged.

**DCIM → Connections → Cables** has all cables, and the page **Fibre cables** has only those with fibre, with their first strands.
{ #finding-fibre-cables }

## Follow one strand {#tracing-a-strand-end-to-end}

Click a strand of a trunk between two patch panels and press **Trace**. It shows the way through the panels to both devices, or says where it ends.

Strand 7 of a cable is always place 7 on the rear port. Which front port that is, you set on the front port, when you [add it](components.md) or on the device type.
{ #how-a-strand-maps-to-a-front-port }

With **Strand-accurate**, a front port has **Fibres**: the number of places it takes, beginning at its first. Two front ports can't take the same place.
{ #multi-fibre-connectors-lc-duplex-mpo }

Crossed fibres can't be recorded: a strand comes out at the same place at the other end.

## Colors {#the-colour-standard-tia-598-c}

The colors follow TIA-598-C: blue, orange, green, brown, slate, white, red, black, yellow, violet, rose, aqua. After 12 they start again with a stripe, and after 24 with two.

Under **Customize → Fibre colours** you can change the order and the colors, and go back with **Reset to TIA-598-C**.
{ #customising-the-palette-fibre-colours-settings }

## Splices {#splice-closures}

Model a splice closure as a device with front and rear ports, one for each fibre. To see it on the site map, give it a place of its own.

## PON {#pon-splitters}

1. Give the OLT and the ONTs an interface of a PON type, such as `gpon` or `xgs-pon`.
2. Make a device type for the splitter: one rear port with 1 position and **Optical splitter (PON)** ticked, and a front port for each output, `out[1-8]`.
3. Connect the OLT to the rear port and each ONT to a front port.

A trace from the OLT reaches all ONTs. From one ONT it reaches the OLT and the other ONTs, because they share the fibre. For a second splitter, connect its rear port to an output of the first.
{ #building-a-pon-end-to-end }

## On the site map {#geographic-routes-fiber-on-the-site-map}

The [site map](../features/site-map.md) draws cables between places, along the routes you draw. **Show on site map** on a cable opens it there.

How it works inside: [Fibre strands: how it works](../architecture/fiber-strands.md).
