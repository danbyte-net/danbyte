---
icon: lucide/activity
---

# PRTG: sensors

A device or VM has a **Sensors** tab while [PRTG](../prtg.md) is on. It has a card for each sensor, the worst first,
with the last value and PRTG's message.

Click a card for all channels: gauges with PRTG's limits, and a graph over 1 hour, 24 hours or 7 days. The link icon
opens the sensor in PRTG.

Danbyte asks PRTG for channels and graphs when you open a sensor, at most once per read interval. If PRTG doesn't
answer, you see the last values, marked as old.

## Acknowledge, pause or resume {#acknowledge-pause-resume}

Open the **⋯** menu on a card. You need *change* on PRTG sensors.

| Choice | What it does in PRTG |
|---|---|
| **Acknowledge…** | Acknowledges a sensor that is down, with your name and note. **Acknowledgements both ways** must be on |
| **Pause for 1 hour**, **Pause for 24 hours**, **Pause until resumed** | Pauses the sensor |
| **Resume** | Starts it again |

- The **⋯** menu on the line above the cards pauses the whole device, with all its sensors. It needs *change* on PRTG
  device links.
- For many sensors at once, tick them on the **Alarms** or **Sensors** tab of the PRTG page.
- Each action is in the journal and the change log of the device or VM.

## Pin a sensor to the Overview {#pinned-sensors}

Press the pin on a card, or on one channel inside it. It then shows in the **Sensors** card on the device's
**Overview**. A device can have 24 pins. You need *change* on PRTG sensor pins.

On the **Sensors** tab of an address, interface or service, the pin goes to that object's own Overview.

A sensor that is deleted in PRTG loses its pins.

## Sensors on addresses, interfaces and services {#where-sensors-show-up}

These pages get a **Sensors** tab when a sensor watches them.

| Page | Which sensors | Found by |
|---|---|---|
| IP address | All sensors of the PRTG device with this address | The PRTG device's address or DNS name |
| Interface | The traffic sensor of the port | The number in the sensor's name, such as `(001)`, which is the ifIndex from the last [SNMP](../snmp-discovery.md) poll. Else the interface's name |
| Service | HTTP, HTTPS and SSL sensors | The port in the sensor's name. Without one, 443 for SSL and HTTPS, and 80 for HTTP |

When a sensor could belong to two objects, it shows on neither.

## Which sensors a device should have {#coverage}

The **Coverage** line above the cards compares the device with your [policies](register.md), for example *2 of 3
sensors*. Open it to see each sensor.

| State | What it means |
|---|---|
| *Planned* | Ready. **Apply** creates it |
| *Failed* | PRTG refused it. **Retry** tries again |
| *Waiting* | Something is missing, such as a login. The link opens the page where you add it |
| *Skipped* | You dismissed it, or it is optional and the device is already in PRTG |
| *Off for this device* | Somebody turned it off here |

Turn off **Use on this device** to leave one sensor out on this device only. You need *change* on PRTG sensor overrides
and on the device or VM. A sensor that Danbyte has already made stays in PRTG, unless **Propose removing devices** is
on. Then its removal waits in the review queue.

**Not from a policy** lists the sensors in PRTG that no policy asks for.

## Add a sensor by hand {#adding-sensors-by-hand}

You need *change* on PRTG sensors, and a connection that [can create](register.md#how-prtg-is-written).

1. Open the device's **Sensors** tab and press **Add sensor**.
2. Tick one or more kinds. **Danbyte** marks kinds with a short form, **PRTG** the ones with PRTG's own form.
3. Press **Add N sensors** and fill in what each asks for. **Skip** leaves one out.
4. For traffic, press **Scan device** and tick the interfaces. **Connected only** shows the ports that are up. Each
    becomes a sensor, at most 50 at a time.

An empty **Interval** uses the one PRTG has for the device. No policy ever removes a sensor you added by hand.

**Discover** starts PRTG's own auto-discovery on the device, with a device template if you choose one. The new sensors
show after the next read.
