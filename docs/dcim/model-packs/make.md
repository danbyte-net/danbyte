---
icon: lucide/package-plus
---

# Make a model pack

A model pack is a zip with a YAML file for each type and its 3D model. This page is for people who make models, for example in Blender. To install a pack, see
[Install a model pack](../model-packs.md#installing-in-the-app).

You only need this for hardware you want to share or have many of. For one model, [upload it on the type](../device-catalog/3d.md).

## Steps

1. Make a directory with a `pack.yaml` and the [directories](format.md#what-is-in-a-pack) for types and models.
2. Write the YAML of each type, as in the public [devicetype-library](https://github.com/netbox-community/devicetype-library), and add a `model3d:` block.
3. Make the model in real size, in metres, with the front to +Z and up to +Y. In Blender, export as glTF binary.
4. Add an empty for each port and bay, and [name it](format.md#names-the-models-carry) exactly as in the YAML.
5. [Check the pack](#checking-a-pack), and correct the errors.
6. Zip the directory and install it.

```yaml
# pack.yaml
name: Cisco Catalyst 9500
id: cisco-catalyst-9500
version: 1.0.0
license: CC0-1.0
requires: [generic-connectors]
types:
  device: [Cisco/C9500-48Y4C]
  module: [Cisco/C9K-PWR-650WAC-R]
```

```yaml
# device-types/Cisco/C9500-48Y4C.yaml, added to the usual keys
model3d:
  file: models/Cisco/C9500-48Y4C.glb
  far: models/Cisco/C9500-48Y4C.far.glb
  leds:
    SYS: { source: device.status }
    "port:*": { source: interface.oper_status }
```

## Good to know

- Write the names of member 1 for a switch that can be in a stack. Danbyte changes the number for the others.
- In a module, write `{module}` where the bay's position belongs, both in the YAML and in the names in the model: `port:Te1/{module}/1`.
- The origin of a chassis is the front of its ears. The origin of a module is the middle of the bottom edge of its front.
- What is not hardware doesn't belong in the model: no cables, plugs or transceivers. They have [their own parts](format.md#accessory-types).
- Give each port its [size](format.md#port-sizes). Marks on ports then fit exactly.
- Use the material `LED` for lights, in the grey of a light that is off (`#3a3d40`).
- A lid or a cage that opens is a [part with an axis](format.md#views). An animation from Blender works too.
- A far copy keeps the room fast. It needs the bays, covers and lights, but no ports.

## Check a pack {#checking-a-pack}

```bash
.venv/bin/python manage.py check_model_pack ./cisco-catalyst-9500
```

It prints each type with its triangles, ports and lights, and every error and warning. It exits with 1 when there is an error. `--json` is for scripts. With `--tenant <slug>`, modules that are only in that tenant count too. It
changes nothing.

| Limit for each model | Triangles | Size |
|---|---:|---:|
| Chassis | 150,000 | 8 MB |
| Its far copy | 15,000 | 1 MB |
| Module | 30,000 | 8 MB |
| Its far copy | 3,000 | 1 MB |
| Transceiver | 1,500 | |
| Cord or plug | 2,000 | |
| Rack kit | 20,000 | |
| Far box of a rack kit | 2,000 | |
| Port part | 3,000 | |

Over the limit for a chassis or module is an error. The others are warnings. A module under 5,000 triangles doesn't need a far copy.

### Limits for the zip {#security-limits}

| | |
|---|---|
| The zip | 512 MB (`MODEL_PACK_MAX_BYTES`) |
| Files | 5,000, and 1 GB when unpacked |
| A model | 25 MB (`DEVICE_MODEL_MAX_BYTES`) |
| A photo | 8 MB, and 4,096 pixels a side |
| A YAML file | 2 MB |
| Kinds of files | `.yaml`, `.yml`, `.glb`, `.webp`, `.png`, `.md` |

A bundle has the same limits for all its packs together. Links, encrypted files and paths that leave the pack are refused.

## Several packs in one zip

A bundle has a `bundle.yaml` and the packs under `packs/`:

```yaml
id: my-bundle
name: My bundle
version: 1.0.0
packs:
  - { id: generic-connectors, name: Generic connectors, version: 1.0.0 }
  - { id: cisco-catalyst-9500, name: Cisco Catalyst 9500, version: 1.0.0 }
```

They are installed in this order.
