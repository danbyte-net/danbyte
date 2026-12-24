---
icon: lucide/waypoints
---

# Neighbours

Your switches know what is on the other end of their ports, from LLDP and CDP. **Monitoring → Neighbours** lists what
they report that isn't in Danbyte, such as a switch nobody has documented.

The list is filled by each [SNMP reading](snmp-discovery.md).

## Go through the list {#list}

| To | Press |
|---|---|
| Add it to Danbyte | **Add** |
| Say which device it is, when several fit | **Choose** |
| Leave it out: a phone, or equipment that isn't yours | **Ignore**. Tick rows to ignore many |

**State** shows *Unknown* from the start. The others are *Documented*, *Ignored*, *Gone* and *All*. A neighbour that is
gone is deleted after the days set in [**Delete MACs not seen for**](snmp-discovery/macs.md#mac-settings).

*A device you can't view* means that it is in Danbyte, at a site you may not see.

### How Danbyte recognizes it {#matching}

It looks for a device with the same MAC address, then the same management address, then the same name. `sw1.example.com`
is the same as `sw1`. A device you chose by hand is kept.

## Add it {#add}

**Add** opens the form for a new device, with the name, site, serial number and device type filled in as far as the
neighbour tells them. **Connection** has the rest:

- **Port on this device** and **Port on the switch**. They are added if they don't exist.
- **Add the cable**, with its type.
- **Primary IP**, when you have a prefix for it.

One save makes all of it, or nothing. You need *add* on devices, and on interfaces, cables and IP addresses for those
parts.

## Look further {#follow}

A switch only knows what is next to it. **Follow neighbours** reads each unknown switch over SNMP, then its neighbours,
and so on. It adds nothing by itself; what it finds comes in this list.

You need [Discovery](discovery.md) turned on, and a profile with **Follow neighbours** ticked. Ticking it means that the
profile must be [authorised](discovery-safety.md#authorisation) again.

1. Press **Follow neighbours** here, or under **More** on a device.
2. Choose where to start: one device, or all in a prefix.
3. Choose the **Discovery profile**, how many **Steps** (1 to 5) and **At most** how many devices (1 to 200).
4. Start. The page shows each device as it is read. **Cancel run** stops it.

You need *scan* on the profile and *change* on the device you start from.

Then add what it found, the nearest one first. The others get their cable when the device before them is there.

### What it contacts {#follow-safety}

!!! warning "A neighbour can lie"
    Anything on a switch port can claim to be a switch at any address. So Danbyte only contacts addresses inside the
    profile's prefixes, sites, regions or VRFs, and never what Discovery must
    [leave alone](discovery-safety.md#what-is-left-alone).

    It sends one SNMP login: the profile of the site, else the default. A false switch could learn that one. Use SNMPv3
    where you follow neighbours.

It never contacts phones, access points or ignored neighbours. Devices behind an Outpost aren't followed.

## Permissions

You need *view* on devices to see the list. To ignore, choose or add, you need *change* on the device that reports it.

Use the API: [SNMP API](../reference/api/snmp.md#neighbours). How it works inside:
[SNMP: how it works](../architecture/snmp.md#neighbours).
