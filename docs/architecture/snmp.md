---
icon: lucide/radar
---

# SNMP: how it works

How [SNMP](../features/snmp-discovery.md) is built, with the numbers and the reasons. For developers of Danbyte. The
modules are in `monitoring/`, unless another is named.

| Module | What it does |
|---|---|
| `danbyte_checks/snmp_facts.py` | All reading over the wire. Shared with Outposts |
| `snmp_resolve.py`, `snmp_target.py` | Which profile, and what is read |
| `snmp_poll.py`, `snmp_schedule.py`, `snmp_bulk.py` | One, regularly, many |
| `snmp_drift.py`, `vc_stack.py` | Compares, accepts, and splits a stack |
| `mac_tables.py`, `mac_location.py`, `mac_jobs.py` | MAC addresses: writing, answering, refreshing |
| `redfish.py`, `snmp_sensors.py`, `oid_walk.py` | Hardware |

## Observed and intended {#observed-vs-intended}

What is read goes in `DeviceSnmp`, never in the fields of the device. A poll can then run a hundred times without
changing anything. `compute_device_drift` only reads, and `apply_drift_action` is the only way back.

Other systems can offer facts too, such as Zabbix. For the same field Danbyte's own poll wins: walking the device is
better evidence than another system's account of it.

Prefixes and addresses have no mark for drift, since they are never compared. What SNMP sees and Danbyte doesn't have is
reported on the interface.

A linked SNMP name *replaces* the port's own name in the comparison. If it was only one more name, the port would still
be missing under its own.

## Choosing a target

- A VM becomes a target when a profile is set on it, its platform or its cluster, or after a first poll. With the
  default profile alone, every VM of every hypervisor would be read.
- With several profiles and no default, nothing is chosen, rather than guess which login to send.
- Who reads follows the monitoring engine. An Outpost reads its own. A driver such as Zabbix can't read SNMP, so those
  are read from the core.

## The schedule {#scheduled-polling}

`dispatch_snmp_polls` runs every five minutes. Each time it takes only *devices × 5 minutes / interval*, the oldest
first. Turning it on then spreads the first round instead of reading everything at once.

A claim in Redis lasts until shortly before the device is due again. So a slow poll isn't queued twice, and a device
without a profile is tried once per interval. *Refresh MACs* and a poll share one lock.

Traffic is worked out from two samples: `Δoctets · 8 / Δt`. A counter that goes back gives 0, not a negative peak.
Counters are stored as decimals of 20 digits, so that a large Counter64 doesn't overflow.

## Stacks {#polling-a-stack}

One member is read, the master or else the lowest position. Each port is then placed:

1. A name that a member already has, or that its templates give for its position.
2. The first number after the letters: `Gi2/0/1`, `ge-1/0/0`.
3. All others go to the owner.

The stack has one `sysName`, so only the owner is compared by name.

LAG membership comes from IEEE8023-LAG-MIB, else from `ifStackTable`. It is compared by the name of the LAG, so that the
master's `Po1` fits on every member.

## MAC tables {#what-is-read-and-kept}

The table comes from Q-BRIDGE-MIB, else BRIDGE-MIB. Per VLAN it is read as `community@vid`, or with the context
`vlan-<vid>` in v3.

| Limit | Value |
|---|---:|
| Time for a full read (`MAC_BUDGET_S`) | 120 s |
| Time for *Poll now* (`MAC_QUICK_BUDGET_S`) | 15 s |
| Rows from a device (`MAC_ROW_CAP`) | 100,000 |
| VLANs (`MAC_MAX_VLANS`) | 128 |
| VLANs read at once, to spare the switch's CPU | 2 |
| Silent VLANs in a row before it gives up, when none has answered | 3 |

*Poll now* runs inside a request, and the web server would give up on a longer one. It also skips the tables per VLAN.

A VTP domain lists VLANs that a switch has no port in, and those stay silent. So the VLANs it is known to have go first:
SVIs, access VLANs and the ones in Danbyte. A known VLAN that is silent makes the read partial. An unknown one is only
skipped. VLANs 1002 to 1005 are never read.

### Complete and partial {#complete-and-partial-reads}

Only a read that finished may close rows. A read that hit a limit or an error adds and refreshes, but closes nothing.
Otherwise a slow switch would look as if everybody had left. A device that couldn't be reached writes nothing.

An Outpost from before MAC tracking can't say whether it finished. Its read counts as complete when it has rows.

Rows are written under a lock per device. The number of writes follows what changed, not the size of the table.

### Uplink and location {#location}

Both are worked out when they are asked for, from what the last poll stored and the settings of now. A changed setting
then works without a new poll.

For the location, access ports go before uplinks. A sighting that began after another was last seen replaces it, and one
more than a day older than the newest is dropped. Then come the port with the fewest addresses, the device and the port
name.

Age only removes candidates and never ranks them. Two switches that both report an address then give the same answer
every time, instead of taking it from each other at each poll.

Sightings aren't in the change log, send no webhooks and aren't in the search index, since they change with every poll.

## Links {#links}

A poll is one JSON document, which no rule can search for 250,000 interfaces. So `monitoring/links.py` also keeps one
row for each interface in `InterfaceLink`: up or down, and since when.

- Only a change is written. A poll that finds nothing new costs one query.
- A row doesn't say how old it is. It is as old as the device's last poll, and says nothing once that poll failed or is
  too old: three intervals, or an hour without scheduled polling. The 3D view uses the same limit.
- A port that is missing from a poll loses its row.
- The row keeps the name and the device it was matched with. After a rename or a move it no longer counts, until the next
  poll.
- In a stack, the member that is polled speaks for the others, but not for one that is polled itself.
- Polls of one device or stack write one after the other, and an older poll never replaces a newer one.

The pages that show a link still read the poll itself.

These rows aren't in the change log, webhooks or the search either.

## Neighbours {#neighbours}

LLDP and CDP come with each poll, and one neighbour on one port is one row. It is matched by MAC address, then
management address, then name. What comes later only narrows down what came first. If more than one device is left, a
user chooses, and that choice outlives the polls.

Following neighbours is a Discovery run, so that its ranges, authorisation and window apply. An announced address is
never trusted:

- Only one address for each neighbour and two switches for each port are tried, so that an announcement can't be used to
  scan.
- Only one login is tried. A box that lies learns no more than that.
- An announcement names no VRF, so an address that is denied in one VRF counts in all.
- A device gets at most 60 seconds, and one that was polled within the hour isn't read again.
- What an Outpost polls is on another network. Its last poll is used, and nothing behind it is contacted.

## Hardware

### BMC {#redfish}

The collector walks `Systems` and `Chassis` with plain HTTP, without a vendor's package. It writes only facts and the
status, never the place, tags or description of a part.

BMCs are on private addresses, which the outbound guard refuses. This is a narrow exception: one host, set by someone
who may change the device, without redirects. The name is looked up once and the connection goes to that address. Links
in the answer are followed only as `/redfish/…` on it.

Neither a changed DNS answer nor a forged reply can then send the password elsewhere. Loopback and link-local are
refused.

It still writes the status directly. It hasn't been moved to the way sensors work.

### Finding an OID {#oid-explorer}

A walk gives OIDs in order. From `1.3.6.1.4.1` it would spend all its time in the first maker's tree. So one level is
read at a time, one request for each branch, at most 64. A table is known by its values: exactly one level under each
branch. Reading a table stops after 1,500 values.

### Sensors {#a-reading-is-observed-data}

A reading is an observation, so by default it becomes drift. Writing it directly is a choice on the sensor, because it
can overwrite what a user set.

A part has no field for *this reading is mine*, as an interface has. That is why only the name counts.

A poll without readings changes nothing: a wrong community looks just like a server with all slots empty.

Every 30 minutes the job `hardware` reads all BMCs, and devices whose type has a sensor. With a sensor for all types, it
reads every device with a primary address.

## Tests

`tests_snmp*.py`, `tests_mac_*.py`, `tests_vc_snmp.py`, `tests_vm_snmp*.py`, `tests_redfish.py` and `tests_oid_walk.py`.
