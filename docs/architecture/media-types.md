---
icon: lucide/list-tree
---

# Interface and cable types: how the list is made

Why the [types](../dcim/type-taxonomy.md) are the ones they are. For developers of Danbyte. The lists are in `api/dcim_choices.py`.

The types come from standards (IEEE, TIA, ITU-T), so they are shipped as units are. They are not data of a tenant.

The API takes any text as a type. An import or an SNMP poll then never fails on one it doesn't know. The form shows it as it is and keeps it. The lists only decide what the form offers.

## Why these are in the list

| Group | Why |
|---|---|
| Ethernet by medium, such as `10gbase-lr` | The cage doesn't say which optic is in it. Reach needs the medium |
| BiDi, such as `1000base-bx10-d` and `-u` | The two ends of one strand are different |
| Backplane Ethernet | Blade chassis and stacks |
| 1.6T, OSFP1600, QSFP-DD1600 | IEEE P802.3dj |
| SONET/SDH, OC-3 to OC-3840 | Older carrier links are still in use |
| Stacking ports | They have cables. Without a type they all become *other*. A stack over ordinary ports keeps their type and marks them **Stack port** |
| BPON, 25G-PON, 50G-PON | Beside GPON and XGS-PON |
| RF connectors on aux ports | The cable from an access point to its antenna is then an ordinary cable |
| Coax and USB cables | So that a real cable list needs no free text |

## Left out on purpose

- Names from a vendor's marketing, such as SFP56-DD.
- Optics without an IEEE or ITU name.
- What fits better in a custom field: channel width, DWDM wavelength, PoE class.
