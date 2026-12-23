---
icon: lucide/list-tree
---

# Interface & cable types

Interfaces and cables carry an optional **type** - the physical medium. The
values are a **standards-based taxonomy** (IEEE / TIA / ITU-T media types),
not tenant data: Danbyte ships the vocabulary the same way it ships length
units, and nothing is pre-selected. Both dropdowns are searchable and
**grouped into sub-categories**, so 200+ media types stay navigable.

The single source of truth is `api/dcim_choices.py`; the frontend fetches it
from `GET /api/dcim/choices/` (each choice carries `value`, `label`, `group`).
Slugs deliberately track a **standard device-type vocabulary**, so device-type
imports, operator muscle memory, and external tooling carry over 1:1.

## Interface type groups

| Group | Examples |
|---|---|
| Virtual | `virtual`, `bridge`, `lag` (the aggregate; carries the bundle settings and is what the LAG picker offers) |
| Fast Ethernet (100M) | `100base-tx`, `100base-t1`, `100base-fx` |
| Gigabit Ethernet (1G) | `1000base-t`, `1000base-sx`, `1000base-lx`, `1000base-zx`, BiDi |
| 2.5 / 5 Gigabit Ethernet | `2.5gbase-t`, `5gbase-t` |
| 10 → 800 Gigabit Ethernet | per-speed groups: `10gbase-sr/lr/er`, `100gbase-dr/fr1/lr1`, `400gbase-zr`, … |
| 1.6 Terabit Ethernet | `1.6tbase-cr8`, `1.6tbase-dr8` |
| Ethernet (pluggable transceivers) | form-factor slugs: `10gbase-x-sfpp`, `100gbase-x-qsfp28`, `400gbase-x-osfp`, `1.6tbase-x-osfp1600` |
| Ethernet (backplane) | `10gbase-kr`, `100gbase-kr4` - chassis/blade midplanes |
| Wireless | 802.11a → 802.11be (Wi-Fi 7), Bluetooth, LR-WPAN |
| Cellular | `gsm`, `cdma`, `lte`, `4g`, `5g` |
| SONET / SDH | `sonet-oc3` → `sonet-oc3840` |
| Fibre Channel | 1GFC → 128GFC by transceiver |
| InfiniBand | SDR → XDR |
| Serial / WAN | `t1`, `e1`, `t3`, `e3` |
| Broadband (DSL / coax) | `xdsl`, `docsis`, `moca` |
| PON | `bpon` → `50g-pon` (all ITU-T / IEEE generations) |
| Stacking | Cisco StackWise family, Juniper VCP, Extreme SummitStack, HPE Aruba 2930 stacking, Dell stacking |
| Other | `other` |

**Fixed vs pluggable:** media-specific slugs (`10gbase-lr`) say *what the
link is*; transceiver slugs (`10gbase-x-sfpp`) say *what the port accepts*.
Use the form-factor slug for switch ports that take optics, and the
media-specific slug when the medium is fixed (RJ45, BiDi OLT/ONT ports,
fixed-optic gear).

## Power port type groups

| Group | Examples |
|---|---|
| IEC 60320 | `iec-60320-c14`, `iec-60320-c20` |
| NEMA (non-locking / locking) | `nema-5-15p`, `nema-l6-30p` |
| DC | `dc-terminal`, `saf-d-grid` |
| Stack power | `cisco-stackpower` |
| Other | `hardwired`, `other` |

**Stack power** is Danbyte's own (the standard vocabulary has none): a
switch's power-sharing ports, such as the Catalyst 9300's `StackPower1/A` /
`B`. They are power ports, not interfaces, because they carry power; the 3D
views draw a stack's [StackPower cables](virtual-chassis.md#stackpower)
between them.

## Cable type groups

| Group | Examples |
|---|---|
| Copper - twisted pair | `cat3` → `cat8`, `mrj21-trunk` |
| Copper - twinax / DAC | `dac-active`, `dac-passive` |
| Copper - coaxial | `coaxial`, `rg-6`/`rg-8`/`rg-11`/`rg-59`/`rg-62`/`rg-213`, `lmr-100/200/400` |
| Fiber - multimode | `mmf`, `mmf-om1` → `mmf-om5` |
| Fiber - single-mode | `smf`, `smf-os1`, `smf-os2` |
| Fiber - other | `aoc` |
| Power / other | `power`, `usb` |

The coax family matters for broadcast/OSP plants (RG-6/RG-11 drops, RG-59
CCTV, LMR antenna runs); DAC/AOC matter in-rack; OM/OS grades drive optic
reach budgets.

## Custom values still round-trip

The API serializers accept **any** string for `type` (lenient `CharField`),
so imports and SNMP syncs never fail on an unknown medium; the UI shows an
unknown value verbatim at the top of the dropdown and keeps it selectable.
The curated lists only control what the dropdown *offers*. Deployments can
trim/extend the lists in `api/dcim_choices.py`.

How it works inside: [how the list is made](../architecture/media-types.md).
