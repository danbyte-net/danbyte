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
| **Device**, **Port** | The switch that reports it, and where |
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

**Add**, here, on the [topology map](topology.md#unknown-neighbours) or on the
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
| `GET /api/monitoring/topology/unknown-neighbors/` | Cards and lines for the map; `site` |

A row's own `state` is `unknown`, `ambiguous` (several devices fit), `known`
or `hidden`.
