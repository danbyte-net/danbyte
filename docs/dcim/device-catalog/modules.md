---
icon: lucide/blocks
---

# Device catalog: modules {#module-types}

A module is a card, power supply or cassette that you put in a bay of a device. It brings its own ports. When you install it, the ports appear on the device, and
when you remove it they go again.

## Set it up

1. On the device type, open **Components → Module bays** and add the bays. Give each a **position**, such as `1`.
2. Open **DCIM → Modules & parts → Module types** and press **Add module type**, or **Import from library**.
3. Add its interfaces, power ports, and rear and front ports. Write `{module}` where the position of the bay belongs: `Te1/{module}/[1-8]` gives `Te1/1/1` to
   `Te1/1/8` in bay 1.

| On a bay | |
|---|---|
| **Label** | What is printed on the slot |
| **Default module** | Is installed on every new device, and by a sync when the bay is empty |
| **Suggested modules** | Part numbers that fit. They come first when you install, but any module can be used {: #suggested-modules } |

A module type can also have [a panel](panel.md#faceplate-builder), a [3D model](3d.md) and documents.
{ #module-3d-model }

### A module that takes two bays {#wide-modules}

Set **Bays it fills** on the module type, for example `2`. The number counts its own bay. The module then also covers the next bay of the same series: in `SM 1` it covers `SM 2`.

- The covered bay says *Covered by* and the module, and nothing can be installed there.
- The wide module can't be installed when the next bay holds something, or doesn't exist.
- Modules that already overlap stay as they are. The bay then says **Overlaps**.

## Install and remove a module

1. Open the device and **Components → Hardware**.
2. Press **Install…** at the bay. Pick a module type, or one **From stock**.
3. To take it out, press **Remove** and choose where it goes: to stock, kept on the device as a part, scrap or RMA, or deleted.

When the ports in an empty bay match a module you have, it says **Suggested**. **Install** beside it installs that one.

!!! warning
    When you remove a module, its ports and their cables go with it. Addresses stay, but are no longer assigned to anything.

### When the ports already exist {#adopting-existing-components}

The device may already have ports with the same names, for example because its type lists them. The install is then refused, and offers **Adopt existing
components**. Tick it, and the module takes over those ports with their cables, addresses and VLANs.

Only ports of the same type, of the type *Other* or without a type can be taken over, and only when no other module owns them. After that they belong to the module, and go when it is
removed.

### Move or replace a module {#re-stamping-a-module}

When you move a module to another bay or change its type, its ports are renamed and keep their cables and addresses. Only ports that the new type doesn't have are
removed. If one of them has a cable or an address, you must confirm it first. A port you renamed yourself keeps your name.

A module that is moved to another device gets new ports there.

## Patch panels with cassettes {#patch-panels-with-inserts}

1. Make a device type for the panel, with a module bay for each slot. The positions are `1`, `2`, `3`.
2. Make a module type for each cassette, with **Rear port templates** first and then **Front port templates**.
3. Install the cassettes in the panel.

| Cassette | Rear ports | Front ports | In bay 2 |
|---|---|---|---|
| Six LC | `{module}-[1-6]-R` | `{module}-[1-6]` | `2-1` to `2-6` |
| MPO with 12 fibres | `{module}-MPO`, 12 positions | `{module}-[1-12]` | `2-1` to `2-12` |
| One keystone | `{module}-R` | `{module}` | `2` |

For a keystone panel, give the panel one bay for each hole.

## Permissions

| To | You need |
|---|---|
| Install a module | *add* on modules. From stock also *change* on inventory items |
| Move or replace one | *change* on modules |
| Take one out | *delete* on modules, and *add* on inventory items unless you delete it |
| Change a module type and its ports | *change* on module types |
