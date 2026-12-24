---
icon: lucide/heart-pulse
---

# SNMP: hardware health

Danbyte can follow the health of disks, power supplies, fans, CPUs and memory. There are two ways:

| Way | For |
|---|---|
| [BMC](#redfish) | Servers with iDRAC, iLO, XClarity or another BMC that speaks Redfish |
| [SNMP sensors](#sensors) | Everything else that has its health in SNMP |

Both are read every 30 minutes, and at once with **Poll now** or **Poll sensors**. You need *change* on the device.

## Read a server's BMC {#redfish}

1. Open the server's **Monitoring → SNMP** tab and find the card **BMC (Redfish)**.
2. Enter **BMC address**, **Port**, **Username** and **Password**.
3. Press **Poll now**.

The parts show under **Components → Hardware**, with serial number, size and status.

- *OK* becomes the status *Active*. *Warning* and *Critical* become *Failed*.
- New parts are added. Parts the BMC no longer reports are left as they are.
- A part is found by its serial number, then its name. You can rename it.

!!! warning "The status is written directly"
    Unlike SNMP sensors, a BMC changes the status of a part without asking. Each change is in the device's journal.

!!! warning "Verify TLS is off from the start"
    Most BMCs have a self-signed certificate. Without **Verify TLS**, Danbyte can't tell whether it is your BMC that
    gets the username and password. Turn it on when the BMC has a certificate from a CA the Danbyte server trusts.

The username and password are stored encrypted and never shown again. The BMC may have an internal address without an
entry in *Allowed internal addresses*.

## Add an SNMP sensor {#sensors}

A sensor reads one value or one column of a table, and says what each value means.

1. Open a device of the right type and go to **Monitoring → SNMP**, to the card **SNMP sensors**.
2. Press **Explore OIDs**. Start at `1.3.6.1.4.1`, where all makers have their own values, and open the branches.
3. In a table, look for the column that says something like *Normal*, and click it.
4. Press **Create sensor**.
5. Fill in **Name of each part** so that it matches the names you have, such as `Disk {index}`.
6. Under **Status for each value**, choose a status for each.
7. Save and press **Poll sensors**.

This is a table of power supplies. Column `.6` is the one to use:

| Row | .1 | .2 | .5 | .6 |
|---|---|---|---|---|
| 0 | 0 | Power System | Unknown | Normal |
| 1 | 1 | Power Supply 1 | K135155D0K2 | Normal |
| 2 | 2 | Power Supply 2 | K135155D0K5 | Normal |

Only numbers work as an OID, not names from a MIB. A table that is too long is cut off, and says so.

| Field | |
|---|---|
| **Measures** | The kind of part: disk, power supply and so on |
| **Type of value** | **Table, one row per part**, or **Single value** |
| **Name of each part** | `{index}` is the row number, `{kind}` the kind of part |
| **Set the status automatically** | Off: a difference waits for you to accept. On: it is written at once |
| **Status of parts that are not listed** | For empty slots |
| **Only this device type** | Off: it is used on all devices |

### The names must match {#sensor-matching}

A value finds its part only by name, letter for letter. Many devices count from 0, so `Disk {index}` can give `Disk 0`.
If your parts are called `Disk 1` to `Disk 8`, you get a new part instead of a status. Look at the row numbers first.

If you rename a part later, change the sensor too.

### A failed disk {#sensor-sot}

The part keeps the status you gave it, and gets an amber mark: *Active → failed*. Accept it on the **SNMP** tab. With
**Set the status automatically** it changes by itself, and overwrites a status that someone set.

### Empty slots {#absent-bays}

A device type can have 16 disk slots, but the device only reports the 7 that are used. Set
**Status of parts that are not listed** to a status such as *Empty*. It is used only when the poll got an answer, so a
device that is silent doesn't lose its disks.

## Share sensors {#sensor-packs}

All sensors are under **Monitoring → SNMP → Sensors**, and those of one device type on its **Sensors** tab.

**Export pack** saves them to a file, and **Import pack** reads one. A pack has no communities or passwords. Sensors you
already have are skipped, unless you tick **Replace sensors that already exist**, which needs *change*. If you don't
have a device type in the pack, its sensor is imported without one.
