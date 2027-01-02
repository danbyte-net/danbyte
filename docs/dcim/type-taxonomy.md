---
icon: lucide/list-tree
---

# Types of interfaces and cables

The type of a port, and the **Medium** of a cable, say what kind it is. The lists come from the standards and are the same in every installation. Type to search in them. Leave it empty if you don't need it.

## Which one for a port? {#interface-type-groups}

- A port that takes a transceiver gets the type of its cage, such as `10gbase-x-sfpp` or `100gbase-x-qsfp28`. What is in it is a [transceiver](inventory.md).
- A fixed port gets its own type, such as `1000base-t`.

| Group | Examples |
|---|---|
| Virtual | `virtual`, `bridge`, `lag` |
| Ethernet, from 100M to 1.6T | `100base-tx`, `1000base-t`, `10gbase-lr`, `400gbase-zr` |
| Ethernet with a transceiver | `10gbase-x-sfpp`, `100gbase-x-qsfp28`, `400gbase-x-osfp` |
| Ethernet in a chassis | `10gbase-kr`, `100gbase-kr4` |
| Wireless, cellular | 802.11a to 802.11be, `lte`, `5g` |
| SONET, Fibre Channel, InfiniBand | `sonet-oc3`, 1 to 128 GFC, SDR to XDR |
| WAN and broadband | `t1`, `e1`, `xdsl`, `docsis` |
| PON | `gpon`, `xgs-pon`, `50g-pon` |
| Stacking | Cisco StackWise, Juniper VCP, Extreme SummitStack, HPE Aruba, Dell |

## Power ports {#power-port-type-groups}

| Group | Examples |
|---|---|
| IEC 60320 | `iec-60320-c14`, `iec-60320-c20` |
| IEC 60309 (CEE) | `iec-60309-2p-e-6h`, `iec-60309-3p-n-e-6h` |
| National plugs and sockets | French `ita-e`, German `ita-f`, British `ita-g`, Danish `ita-k` |
| NEMA | `nema-5-15p`, `nema-l6-30p` |
| California style | `cs8365c` |
| DC | `dc-terminal`, `saf-d-grid`, `molex-micro-fit-2x2` |
| USB | `usb-c`, `usb-micro-b` |
| Stack power | `cisco-stackpower` |
| Other | `hardwired`, `neutrik-powercon-true1`, `ubiquiti-smartpower`, `other` |

Power ports and power outlets each have their own list. They hold every power type of the device type library, with the same values.

## Cables {#cable-type-groups}

This is the **Medium** of a cable. The cable that you buy, with its maker and part numbers, is a [cable type](cable-types.md).

| Group | Examples |
|---|---|
| Copper | `cat3` to `cat8`, `mrj21-trunk` |
| DAC | `dac-active`, `dac-passive` |
| Coax | `rg-6`, `rg-59`, `lmr-400` |
| Fibre, multimode | `mmf-om1` to `mmf-om5` |
| Fibre, single mode | `smf-os1`, `smf-os2` |
| Other | `aoc`, `power`, `usb` |

An import or SNMP can bring a type that isn't in the lists. It is kept and shown as it is.
{ #custom-values-still-round-trip }

A script gets the lists from `GET /api/dcim/choices/`. How it works inside: [Interface and cable types: how the list is made](../architecture/media-types.md).
