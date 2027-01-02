---
icon: lucide/library
---

# Device library and model packs

The device library has about 20,000 device and module types that you can add with one click. Some come in a **model pack**, with 3D models, photos and all ports in place. Find it
under **DCIM → Device library**.

| To | See |
|---|---|
| Know what a new version of a pack changes | [Updating a pack](model-packs/update.md) |
| Make a pack yourself | [Make a model pack](model-packs/make.md) |
| Look up a key or a name in a pack | [Format of a model pack](model-packs/format.md) |
| Use the API | [Device library API](../reference/api/model-packs.md) |

## Add a type from the library {#browse-the-library}

1. Open **DCIM → Device library** and press **Browse library**.
2. Choose **Device types** and type a part number, such as `C9606R`.
3. Press **Add**, or **Get pack** when the type is marked **3D**.

Types without a 3D model come from the public
[devicetype-library](https://github.com/netbox-community/devicetype-library). Check them, because they are made by many different people. Two choices when you add them:
{ #community-types }

- **Get pictures** gets the front and rear photo, if there are any.
- **Used in stacks** writes the port names so that they fit every member of a [stack](virtual-chassis.md#position-aware-interface-names).

The library doesn't know which cards fit a chassis. After you add a chassis, **Modules by** opens the modules of the same manufacturer.

You need *add* on device types, or on module types for a module.

## Install a model pack {#installing-in-the-app}

1. Under **3D model packs**, press **Install** at a pack. Or press **Install pack…** on **DCIM → Device library** and give a `.zip` or its address. That window also lists the packs you have.

    The same is under **Add from pack** on the lists of racks, rack types, cabinets, cabinet types and cable manager models.
2. Wait for the check. It lists the types that will be made or changed, and every problem.
3. Look at **Needs**. When another pack is missing, tick **Install with it**.
4. Press **Install**.

Nothing changes before the last step. If the install fails, everything stays as it was.

| Choice | |
|---|---|
| **Replace photos you uploaded** | Off: your own photos stay |
| **Overwrite with values from the pack** | Off: what you changed yourself stays. See [Updating a pack](model-packs/update.md) |

A pack with errors in the check can't be installed here. When **Install** is grey, the pack needs a newer Danbyte. Point at the button to see which version.
{ #requires }

You need to be a tenant administrator, with *add* and *change* on device types and module types at all sites.

A **bundle** is a zip with several packs. You choose which of them to install.
{ #bundles }

**Remove from list** removes only the record of the pack. Its types, models and photos stay. To remove a model, open the type and press **Remove** on its **3D model** card.

### Without internet access {#without-internet}

When the Danbyte server can't reach the library, the page offers two ways:

- **Use my browser**, when your own computer has internet access. If it doesn't work, the web server must allow the library's address in `connect-src`. See
  [Upgrading](../getting-started/upgrading.md#after-an-upgrade).
- **Upload a file…**. On another computer, download `community/all.zip`, about 11 MB, or the zip of a pack, and upload it here.

What you bring this way is only shown to you, for a week.

### Packs that install by themselves {#auto-install}

Packs you choose in the [setup wizard](../features/onboarding.md) are installed without asking, when they have no errors and only add new types. Otherwise they wait under **DCIM →
Device library** for you to look at them.

## Models that Danbyte makes {#generated-models}

For a device without a model, tick **Generate 3D model** on its type. Danbyte then draws one from the size, ports and bays. It is useful for patch panels and for devices that nobody has made a
model of.

- The type needs its ports. A type without rack units also needs a width, height or depth.
- A type with a photo that you uploaded keeps the photo in racks.
- Upload a model or install a pack, and that one is used instead.

The drawing changes at once when you change the ports.

## Photos from the model {#generated-images}

A device type with a 3D model can have its photos made from it.

1. Open the type and press **Generate images** on the **3D model** card.
2. Look at the front, the rear and the 3D picture. Ports and lights are marked by themselves.
3. Save.

Under **Modules**, choose which modules are in the picture. **Pending** means that the model has changed since. Photos and marks you made yourself are only replaced when you tick them.

**Render faces** on a device makes pictures with the modules that this device has.
{ #rendered-photos }

## What you see in 3D {#what-danbyte-does-with-them}

A device is put together from its parts: the chassis, and each installed module in its bay. An empty bay has its cover on.

### Plugs and transceivers {#which-parts-a-port-shows}

A port with a cable shows its plug, or its [transceiver](inventory.md#transceivers) and the cord. The cord has the color of the cable. Which part is drawn comes from the part number of the transceiver,
the type of the port and the type of the cable. The parts are under [Pluggables](pluggables.md).

**Display → Pluggables** has **Show**, **Ghost** and **Hide**. Ghost makes them see-through, so that you can see the ports. The choice is kept in your browser.
{ #pluggables-show-ghost-hide }

A dust cap or blank goes away when its port is in use.
{ #port-covers }

### Lights {#status-leds}

The lights on a model show what Danbyte knows, and are read every 30 seconds.

| Light | Green | Amber | Red | Off |
|---|---|---|---|---|
| Of the device | Its checks are up | Degraded, blinking | Down | Not monitored, or the checks are too old |
| Of a module | The color of the module's status | | | |
| Of a port | SNMP reports it up | Testing | | Down, or the poll is too old |

- Without SNMP, a port is green when it is enabled and has a cable.
- A blinking blue light is [Locate](device-panel.md#locate).
- A light you may not know the state of shows neutral white.

## Import from the command line {#importing-a-pack}

Without `--apply` it only shows what would change.

```bash
.venv/bin/python manage.py import_model_pack ./cisco-catalyst-9500 --tenant acme --apply
```

| Option | |
|---|---|
| `--only <id>,<id>` | Only these packs of a bundle |
| `--overwrite` | Same as **Overwrite with values from the pack** |
| `--replace-photos` | Same as **Replace photos you uploaded** |

The command also imports a pack with errors, and the pack isn't listed under **Device library**.

How it works inside: [Model packs: how it works](../architecture/model-packs.md).
