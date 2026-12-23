---
icon: lucide/waypoints
---

# Neighbours

A switch knows who is on the other end of its ports: LLDP, and CDP on Cisco,
tell it. Danbyte reads both tables with every [SNMP poll](snmp-discovery.md)
and keeps one row per neighbour and port. **Monitoring ▸ Neighbours** lists
the ones that are no device in Danbyte, so a switch nobody documented does not
stay unnoticed.

The page needs *view* on devices and shows what the devices you may view
report.

## Which device it is {#matching}

Danbyte looks for the neighbour among all of the tenant's devices, in this
order:

1. **MAC address.** The neighbour's chassis or port MAC, on an interface, a MAC
   object, or as the chassis id the device itself reported when it was polled.
2. **Management address.** An IP assigned to a device, its primary or
   out-of-band IP, or the address its SNMP profile is bound to.
3. **Name.** The device's name, then the `sysName` last read from it. The
   domain may be missing on either side: `sw1.example.com` is `sw1`, but not
   `sw1.example.net`.

What comes later only narrows down what came first. When more than one device
is left, the row says how many fit and **Choose** asks you which one it is. A
choice made by hand outlives polls. A virtual chassis counts as one box; the
neighbour's port says which member.

A neighbour that is a device outside your sites is not called unknown. Its row
says *A device you can't view* and keeps back its name, address and port.

## The list {#list}

| Column | |
|---|---|
| **Device**, **Port** | The switch that reports it, and where. For one found by [following](#follow), the unknown box, and the device the way started from |
| **Neighbour** | Its name, else its address or MAC |
| **Kind** | Switch or router, access point, phone or other, from the capabilities it announces |
| **Type** | The platform CDP gives, else its system description |
| **Address** | Its management address |
| **Documented as** | The device it is. Not shown while the state is Unknown |
| **Last seen** | The last poll that listed it |
| **Its port**, **MAC** | Hidden until you switch them on under **Columns** |

**State** narrows the list: *Unknown* (the default), *Documented*, *Ignored*,
*Gone* or *All*. A neighbour is gone once a complete read of the switch no
longer lists it, and it is deleted after the
[MAC retention](snmp-discovery.md#mac-tables) time. If it comes back before
that, the row continues with its first-seen time. An older Outpost does not
say whether its read was complete, so there a neighbour has to be missing for
a day.

**Ignore** takes a neighbour off the list and the map: a phone, or somebody
else's equipment. It stays ignored when it moves to another port. Tick rows to
ignore many at once. Ignoring, choosing and adding need *change* on the device
that reports the neighbour.

## Add this device {#add}

**Add**, here, on the [topology map](topology/layers.md#unknown-neighbours) or on the
switch's SNMP tab, opens the device form filled in: the name, the site of the
switch, the serial number when CDP gives one, and the device type when exactly
one type has the model the neighbour names. The domain is left off the name
when most of your devices have none.

The **Connection** card holds the rest:

- **Port on this device** - used if the device type brings it, added if not.
  `Gi1/0/24` and `GigabitEthernet1/0/24` are the same port.
- **Port on the switch** - added to the switch if Danbyte does not have it.
- **Add the cable** and its type. Off when the switch port already has a cable.
- **Primary IP** - filled in when a prefix holds the address.

One save makes the device, the address, the ports and the cable, or nothing at
all. It needs *add* on devices, and on interfaces, cables and IP addresses for
the parts it creates.

## Follow neighbours {#follow}

A switch only knows the box next to it. **Follow neighbours**, on this page and
in a device's **More** menu, goes on from there: it reads each unknown
neighbour that is a switch or router over SNMP, then that one's neighbours, a
number of steps out. It creates no device. What it finds lands in this list,
where **Device** names the unknown box that reported it and where the way
started.

It is a [Discovery](discovery.md) run, so Discovery has to be on, and it needs a
profile with **Follow neighbours** ticked. That is off for every profile until
somebody turns it on, and turning it on clears the profile's
[authorisation](discovery-safety.md#authorisation): approval to read packages or
scan ports is not approval to follow neighbours. Without such a profile the
dialog says so and links to the profiles.

| Field | |
|---|---|
| **Start from** | A device, or every device with its address in a prefix. A stack counts once |
| **Discovery profile** | Whose ranges, authorisation and window apply. Lists the profiles that allow it, greyed out with the reason when it can't be used now |
| **Steps** | 1 to 5, 2 by default. 1 reads the switches next to the start |
| **At most** | The devices contacted in one run, 1 to 200, 50 by default |

Starting needs **scan** on the profile and *change* on the start device, as
**Poll now** does.

The run opens under Discovery and fills in as it goes: a row per device with
its step and the result, or why it was left alone. **Cancel run** stops it
before the next device. One such run at a time per tenant.

### What it contacts {#follow-safety}

Anything plugged into a switch can claim to be a switch at any address, so an
announced address is not trusted:

- Only addresses in the ranges the profile names: its **prefixes**, those of
  its **sites**, **regions** and **VRFs**, or all prefixes for a profile on the
  whole tenant. Devices, platforms, types and roles name no range.
- Then [what every Discovery run leaves alone](discovery-safety.md#what-is-left-alone):
  *Do not scan*, deny subnets, link-local addresses, the server's target policy
  and maintenance. An announcement names no VRF, so an exempt or denied range
  counts in any VRF.
- Only neighbours that say they are a bridge or router. Never a phone, an
  access point or a station, nor one you ignored.
- One address per neighbour and two switches per port, so an announcement
  can't be used to scan.
- One SNMP profile: the one bound to the site of the prefix, else the tenant's
  default. No other is tried, so a box that lies learns no more than that one
  community. Prefer SNMPv3 where neighbours are followed.
- At most 60 seconds per device.

A documented device on the way is read again unless its last poll was within
the hour. One you may not view stops the way there; the run counts it under
*Out of view*. The server does the reading: what an Outpost polls is on
another network, so its last poll is used and nothing behind it is contacted.

When a neighbour answers under another name on another port, or as a device you
have, the run says so and does not list it twice.

### Adding what it found {#follow-add}

Add the nearest one first. Its neighbours then move onto the new device, and
adding them makes the cable too. A neighbour of a box that is not documented
yet can be added, but without a cable.

## What is read {#read}

| From | |
|---|---|
| LLDP | System name and description, chassis id, port id and description, management addresses, capabilities |
| CDP | Device id, address, platform, port, version, capabilities |

A neighbour seen over both on one port is one row. An older Outpost sends the
LLDP name and port only: matching then goes by name until it is upgraded.
Virtual machines are polled too, but their neighbours are only shown on their
own SNMP tab.

## API {#api}

| | |
|---|---|
| `GET /api/monitoring/neighbors/` | The list. `state` (`unknown`, `known`, `ignored`, `gone`, `all`), `q`, `site`, `device`, `kind` (`switch`, `ap`, `phone`, `other`), `page`, `page_size` (up to 500) |
| `GET /api/monitoring/neighbors/<id>/` | One row, with `prefill` for the device form |
| `POST /api/monitoring/neighbors/ignore/` | `{ids, ignored}`, up to 1,000 |
| `POST /api/monitoring/neighbors/<id>/match/` | `{device}`; null goes back to automatic |
| `POST /api/monitoring/neighbors/<id>/add/` | The device create payload plus `connection: {address, port, cable, cable_type}` |
| `GET /api/discovery/follow/` | Profiles you may run that allow it, each with the `reason` it can't be used now, and the limits |
| `POST /api/discovery/follow/` | `{profile, devices: [id]}` or `{profile, prefix}`, with `steps` and `limit`. 202 with the run, 409 with the reason |
| `POST /api/discovery/runs/<id>/cancel/` | Cancel a run that follows neighbours |
| `GET /api/monitoring/topology/unknown-neighbors/` | Cards and lines for the map; `site` |

A row found by following has `seen_by`, the unknown box; its `device` is where
the way started. A row's own `state` is `unknown`, `ambiguous` (several devices fit), `known`
or `hidden`.
