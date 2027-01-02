---
icon: lucide/box
---

# Device catalog API

The endpoints behind the [device catalog](../../dcim/device-catalog.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Device types and module types

| Call | What it does |
|---|---|
| `/api/device-types/`, `/api/module-types/`, `/api/device-roles/`, `/api/platforms/`, `/api/platform-groups/`, `/api/manufacturers/` | The catalogs |
| `GET /api/device-types/?din_profile=ts35` | Types that fit on a DIN rail profile |
| `POST /api/device-types/bulk-delete/` | `{"ids": []}`. Answers `deleted`, the number of types. Those you may not change are skipped |
| `POST /api/device-types/import-yaml/` | Imports YAML or links to files |
| `POST /api/device-types/import-folder/` | Imports a folder on GitHub, in the background |
| `POST /api/device-types/reimport-images/` | `{"repo"}`, with `?dry_run=1` and `?overwrite=1`. Over 50 types it answers 202 and a run |
| `GET /api/device-types/import-runs/<id>/` | How far a run is |
| `POST /api/device-types/<id>/images/` | The photos. `clear_front`, `clear_rear`, `clear_iso` remove one |
| `GET /api/device-types/<id>/library-export/` | The bundle. `?include_photos=1` puts the photos in it |
| `POST /api/device-types/import-bundle/` | `?dry_run=1` only checks, `?replace=1` changes a type that exists |

- `rack_mount` is `{"ears", "ears_loose", "positions": {"front", "mid", "rear", "reversed"}, "default", "rails", "ear_mm", "side_offset_mm"}`, in millimetres, each at most 2,000 either way. `side_offset_mm` (-200 to 2,000) is for a 0U strip: where its bottom hangs above the base, for devices whose own `mount_offset_mm` is null. `rails` is
  `none`, `fixed` or `sliding`. A device has `ear_position`, which can also be `none` when the type has `ears_loose`.
- `camera` is `{"lenses": [{"name", "fov_h", "fov_v", "fov_h_tele", "fov_v_tele"}]}` or null, in degrees from 0.1 to 360. The two `_tele` go together. A key that isn't one of these is refused.
- `ups` is in [UPS and batteries](#ups).
- `floor_pose` on one device is how it hangs and is aimed on its floor plan: `mount`, `mount_side`, `mount_drop_mm`, `mount_tilt`, `aim_pan`, `aim_tilt` and `aim_roll`, and `view` when the camera's view was set by hand (`turn`: degrees from its front, `down`: degrees below level). It is null when you may not see the
  plan, and always in a list.
- `image_ports` holds the marks. `x`, `y`, `w` and `h` are parts of the photo, from 0 to 1. `view.<side>.cal` is `{"left", "right", "span_mm", "rail"}`.
- `io` is `{"di", "dq", "ai", "aq"}`, 0 to 1,024 each, with the voltage.
- `effective_platform` on a device is its own platform, else the type's.
- Antennas, bays, cooling and inventory templates have no `type`. One you send is ignored.

## Ports of a type

Each kind has its own endpoint, such as `/api/interface-templates/?device_type=<id>` and `/api/module-interface-templates/?module_type=<id>`. A range in
the name adds several. `{1-24}` with curly brackets is refused.

`/api/module-front-port-templates/` needs `rear_port_template_id` of the same module type.

## Modules {#modules}

| Call | What it does |
|---|---|
| `GET /api/device-types/<id>/` | `model_3d_views` has the [views](../../dcim/model-packs/format.md#views) of the 3D model. A device has them in `model_3d_effective.views`, and `bays[].view` is the one that opens a bay |
| `GET /api/module-bays/?device=<id>` | Bays with their module, `suggested_modules`, `suggested_type`, and `covered_by` when a wide module in another bay fills it |
| `POST /api/modules/` | Installs a module |
| `PATCH /api/modules/<id>/` | `module_bay_id` moves it, `module_type_id` replaces it |
| `POST /api/modules/<id>/remove/` | Takes it out to stock or onto the device, see [Inventory & stock](../../dcim/stock.md) |

- `"adopt_components": true` takes over ports that exist. Without it, a name in use is refused and `adoptable` lists what could be taken over.
- `"confirm_remove": true` is needed when a port that goes has a cable or an address.
- The answer has `kept`, `renamed`, `created` and `removed` under `interfaces`, and `adopted`.
- A module that isn't among the suggested ones is installed, with `warnings`.
- Each port has `module_id`, which is `null` for the device's own.

## 3D models {#3d-models}

| Call | What it does |
|---|---|
| `GET`, `POST`, `DELETE /api/device-types/<id>/model/` | The model. `POST` takes `file` (GLB), `fit` (`auto`, `native`), `up` (`y`, `z`) and `front` (`+z`, `-z`, `+x`, `-x`) |
| The same on `model-far/` | The far copy. Needs the model first |
| `GET`, `PUT /api/device-types/<id>/model-ports/` | The ports on the model: `{"version", "model_ports"}`, at most 1,024. `null` clears them. An old `version` answers 409 |
| `GET`, `POST /api/device-types/<id>/studio/` | What is needed to make photos from the model, and storing them |

Module types and devices have `model/` too. A `PUT` of `null` on a device uses the type's ports again. An upload keeps the ports with `keep_ports=1` and `ports_bounds`, when each side
is within 5 % of the old model.

The server refuses a model that isn't one self-contained binary glTF 2 file, or that is over one of these:

| Limit | |
|---|---|
| File | 25 MB (`DEVICE_MODEL_MAX_BYTES`) |
| Triangles in the scene, with copies | 1,000,000 |
| Decoded data | 256 MB. 16 MB for data that is only zeros |
| Pictures | 8,192 pixels a side |
| Depth of the node tree | 256 |
| Entries in one list | 100,000 |

It may only require extensions that the viewer reads itself. Draco and Basis are refused.

## Copies for a site {#local-copies}

On `/api/device-types/<id>/` and `/api/module-types/<id>/`:

| Call | What it does |
|---|---|
| `GET copy-sites/` | Sites you may copy to, with a suggested name |
| `POST copy/` | `{"site_id", "name"}` |
| `GET copies/` | Its copies that you may see |
| `GET copy-diff/` | `local`, `origin_changes`, `conflicts`, `origin_updated`, `same_shape` |
| `POST merge/` | `{"choices", "dry_run", "move", "delete_copy"}`. `choices` gives `local` or `origin` for each conflict |
| `POST promote/`, `assign-site/` | Makes it a type for all sites, or for the site in `site_id` |
| `GET members/` | Its devices or modules, with `can_change` |
| `POST move-devices/`, `move-modules/` | `{"to", "ids"}`. `ids` can be `"all"` |

`copied_from` and `copied_at` are on the type.

## Platforms {#platforms-bulk}

`POST /api/platforms/bulk-update/` takes `{"ids", "fields"}` with `group_id`, `manufacturer_id`, `config_template_id`, `target_version`, `description`, `add_tag_ids` and
`remove_tag_ids`. `bulk-delete/` with `"dry_run": true` says which are kept and why. See [Bulk calls](../api.md#bulk-calls).

## Versions and targets of a platform {#platform-software}

| Call | What it does |
|---|---|
| `/api/platform-versions/` | `platform_id`, `version`, `status` (`approved`, `not_approved`), `checksum`, `file_address`, `release_notes_url`, `note` |
| `/api/platform-targets/` | `platform_id`, `version`, and at least one of `device_type_id`, `role_id`, `site_id` |
| `GET /api/platforms/<id>/software/` | Devices and VMs `on`, `off`, `unknown` (no version) and `no_target`, and how many run each version |

- `?platform=` gives those of one platform. A row can't move to another platform.
- `checksum_type` follows from the length of the checksum.
- `file_address` starts with `http`, `https`, `ftp`, `ftps`, `sftp`, `scp` or `tftp`. An address with a password or a key is
  refused.
- Reading needs *view* on the platform, writing *change*. [Which target counts](../../features/lifecycle.md#targets).

## YAML that Danbyte reads {#yaml}

Files of the public devicetype-library work as they are. These keys are extra:

```yaml
rack_mount:
  ears: true
  positions: { front: 0, mid: 220, rear: 430, reversed: 0 }
  default: front
  rails: none
  ear_mm: 2
  side_offset_mm: 16   # 0U strips only
width_mm: 310.6        # the box, not the ears
height_mm: 28.9
depth_mm: 205.7
rack_width: half       # full (default) or half
aux-ports:
  - name: USB
    type: usb-a
camera:
  lenses:
    - { name: "1", fov_h: 101, fov_v: 52 }
```

- `{vc_position:1}` in a name is read as `{position}`.
- A front port names its rear port itself (`rear_port`, `rear_port_position`), or in `port-mappings`, which wins.
- Rear and front ports also work in a module type's file.
- `bay_width: 2` in a module type's file says how many bays the module fills, counting its own.
- Aliases and merge keys are refused, and a number or date can have 100 characters.
- A height that is more than the type's rack units is skipped and reported.

A cassette with an MPO at the back:

```yaml
manufacturer: Generic
model: MPO-12 cassette
rear-ports:
  - name: "{module}-MPO"
    type: mpo
    positions: 12
front-ports:
  - name: "{module}-1"
    type: lc
port-mappings:
  - front_port: "{module}-1"
    rear_port: "{module}-MPO"
    rear_port_position: 1
```

## UPS and batteries {#ups}

`ups` on a device type, on a module type and in their YAML has the keys in
[the pack format](../../dcim/model-packs/format.md#ups), or is null. A key that isn't one of these is refused. Saving replaces the whole block.

| | |
|---|---|
| `GET /api/devices/<id>/ups/` | What the UPS or battery cabinet can do as it is fitted now. `{"ups": null}` for other devices |
| `GET /api/power-panels/?ups=<device id>` | The panels that are supplied from a UPS. Write it with `ups_id` |

- `strings` counts the complete battery strings, `wh` their energy, or null when one isn't recorded. `batteries` has them per device, with the strings that are `incomplete`. `device` is null for a cabinet you may not see.
- `rated_kw` is the smaller of the frame and its power modules. `one_lost_kw` is what is left without the largest module.
- `load` has `allocated_w`, `maximum_w`, `devices`, `no_draw` (power ports without an allocated draw) and `open_feeds`.
- `runtime` and `runtime_full` are `{"minutes", "at_least"}`, at the load and at `rated_kw`. They are null when the type's table doesn't cover it. `has_table` says whether it has the number of strings.
- A module has `installed_on` and `replace_by`. Left out or null, `replace_by` of a battery follows from `installed_on` and `life_years`.
- A module bay and its template have `group`.
- A device has `has_ups` when its type is one. Not in lists.
