---
icon: lucide/circle-plus
---

# PRTG: create devices and sensors

Danbyte can keep PRTG in step with your devices and VMs. You say which ones PRTG should have and with which sensors.
Danbyte compares that with PRTG and puts each difference in the **Review queue**. Nothing is written to PRTG until you
apply it.

## Start with one policy {#registering-devices-and-vms}

1. Open **PRTG → Profiles**. Press **Starter profile** for a profile with ping, SNMP uptime, traffic and HTTPS, or
    **Add profile** for your own.
2. Open **Policies** and press **Add policy**. Choose what it applies to, the sensor profile, and the group in PRTG for
    new devices.
3. On **Overview**, press **Plan now**.
4. Open **Review queue**. Click a row to see everything that will be created.
5. Press **Apply** on one device and look at it in PRTG. When it is right, apply the rest.

## Choose the devices {#which-devices}

| Order | Where | Which |
|---:|---|---|
| 1 | **PRTG** on the device's or VM's form: **Exclude from PRTG** | Never |
| 2 | The same field: **Monitor in PRTG** | Always, also when it is retired |
| 3 | **Policies** | All that match an enabled policy |
| 4 | **Register all devices and VMs** on the connection | All the others that aren't in PRTG yet |

Policies and **Register all devices and VMs** leave out devices with the status decommissioning, decommissioned or
retired, and those whose primary address is [excluded from monitoring](../monitoring.md#excluding-an-address).

A policy applies to everything, or to a region, site, location, platform, device type or role. **Name filter**, **Tags**
and **Hardware** narrow it. A policy on a region or location also covers those below it. A device type or a hardware
filter never matches a VM.

When several policies match, the device gets the sensors of all of them. The one with the lowest **Priority** decides
the group in PRTG. Click a policy's name to see which devices it matches.

Devices that no policy matches use the sensor profile and group under **Registration defaults** on the connection.

### Which address PRTG polls {#the-host}

The first one that exists: **PRTG polls** on the form, the primary address, the OOB address, the lowest address assigned
to the device, its DNS name. Addresses excluded from monitoring aren't used.

## Choose the sensors {#sensor-profiles}

A profile is a list of sensors. Each has a kind, its settings and these:

| Setting | |
|---|---|
| **Interval** | Empty uses the one PRTG has for the device |
| **Tags** | Set on the sensor in PRTG, with a space between them |
| **Required** | On: a device already in PRTG gets the sensor too. Off: only new devices get it |

Kinds under **Standard** have a short form. The others are PRTG's whole list, with PRTG's own fields.

| Kind | Settings | Needs |
|---|---|---|
| Ping | | |
| SNMP uptime, CPU load, memory | | An SNMP profile |
| SNMP traffic | **Interfaces**, such as `Gi1/0/*, Te*`, and **Connected interfaces only** | An SNMP profile |
| HTTP | Scheme, port, path, **Only with a service on the port** | |
| SSL certificate, SSL security check | Port, **Only with a service on the port** | |
| WMI CPU load, memory, free disk space | | A Windows login on the device |
| Windows service | **Service name** | A Windows login on the device |
| Device template | The template's name in PRTG | |

- Traffic makes one sensor for each enabled interface that matches. `{interface}` in the sensor's name becomes the
  interface's name.
- WMI sensors can't be set up for VMs, because Danbyte doesn't keep Windows logins for VMs.
- A device template is only used on new devices. PRTG can't tell which sensors came from it.
- A profile that a policy uses can't be deleted.

To leave a sensor out on one device, see [Coverage](sensors.md#coverage).

## Choose the groups in PRTG {#group-layout}

A new device goes in the group its policy names. With a **Group layout**, Danbyte instead builds the groups from your
sites or roles:

| Layout | Groups |
|---|---|
| **Policy or default group** | None are built |
| **Sites and locations** | Region › site › location. **Region groups** and **Location groups** can be turned off |
| **Roles** | One for each device role |
| **Sites, then roles** | Region › site › location › role |

1. On **Overview**, under **Group layout**, pick the layout.
2. Under **Build under**, pick the probe or group that holds the new groups. Empty uses the registration group.
3. Check the preview and press **Save group layout**.
4. In each policy that should use it, tick **Use the group layout**. A policy that names a group goes on using that one.

Danbyte handles the groups like this:

- A group with the right name in the right place is used, not made again. Danbyte never renames or deletes a group it
  didn't create.
- When you rename a site or role, Danbyte proposes the new name for its group.
- A device without a site or role goes one level up.
- Devices that Danbyte didn't create aren't moved by the layout.

## Work through the review queue {#working-the-queue}

| Status | What to do |
|---|---|
| **Ready** | Press **Apply** or **Dismiss** |
| **Needs attention** | Something is missing. The row has a link to where you add it |
| **Failed** | PRTG refused it, and the row has PRTG's answer. Press **Retry**, which goes on where it stopped |
| **Needs a decision** | [Two devices match](matching.md#needs-a-decision). Choose one |

**Applied** and **Dismissed** rows are hidden. Tick them under **Handled** to see them. An applied row is deleted after
a day.

**Apply all applicable** applies every ready row except removals. A removal in PRTG is applied one at a time, with a
question first.

Each change is in the journal and the change log of the device or VM, with the name of who applied it.

### Without asking {#applying-automatically-and-pruning}

| On the connection | What it does |
|---|---|
| **Apply automatically** | Ready rows are applied after each read, and at once when you set a device to **Monitor in PRTG**. Not removals, unless a [retirement rule](retire.md#retirement-rules) allows it |
| **Propose removing devices** | A device Danbyte created gets a removal in the queue when nothing wants it in PRTG any more. So does an empty group that Danbyte made |

Both are off from the start. After a failure, Danbyte tries again after 2, 10 and then 30 minutes. After five failures
it leaves the row for you.

To add one device now, open its **Sensors** tab and press **Add to PRTG now**.

## What Danbyte never changes {#writing-to-prtg}

- A sensor or device it didn't create is never changed or deleted. The exceptions are a move to the group its policy
  names, [logins for a group](logins.md) you choose, and a [retirement or delete](retire.md) that you allow.
- A device it finds in PRTG is linked, and doesn't count as created by Danbyte.

Don't remove the tags that start with `danbyte` in PRTG. Danbyte finds its own objects by them.

## Tags {#tags}

**Send Danbyte tags** gives devices and sensors that Danbyte creates the same tags as in Danbyte. It is on from the
start. **Add site and role tags** adds `site-…` and `role-…`. Danbyte keeps its own tags in step on devices it created,
and never touches tags you set in PRTG.

## When PRTG can't create {#how-prtg-is-written}

**Can create** under **Writes** on the connection says what your PRTG can do. **Test connection** checks it again.

| It says | Means |
|---|---|
| **API v2** | Everything works. Needs PRTG 26.2.120 or later, and port 1616 open from the Danbyte server |
| **Seed copies** | Danbyte copies devices and sensors from a **Seed device**. No groups, moves, traffic, SNMP memory or Windows service sensors |
| **Cannot create** | Set a seed device, or upgrade PRTG |

A seed device is an empty device you make once in PRTG. Pause it, and give it one sensor of each kind you want to use.
Then pick it under **Seed device**.

!!! note "PRTG's API may change"
    Paessler marks the calls that create and delete as experimental, and may change them between releases. Danbyte is
    tested with PRTG 26.3.124. After an upgrade of PRTG, press **Test connection** and apply one row first.
