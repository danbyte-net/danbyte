---
icon: lucide/library
---

# Device library API

The endpoints behind the [device library and model packs](../../dcim/model-packs.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't
say.

**Permissions.** Reading needs *view* on device types. Installing needs a tenant administrator with *add* and *change* on device types and module types, not limited to some sites.

## Packs

| Call | What it does |
|---|---|
| `GET /api/model-packs/` | Packs and bundles. `status` with commas between, `kind` `pack` or `bundle` |
| `GET /api/model-packs/<id>/` | One, with `report` (the check), `result` (what the install did) and `needs` |
| `POST /api/model-packs/` | Adds a pack: `file` (a zip), or `{"url"}`. Answers 202, and 413 over the limit |
| `POST /api/model-packs/<id>/install/` | `{"replace_photos", "overwrite", "packs", "with"}`. Answers 202 |
| `DELETE /api/model-packs/<id>/` | Removes the record. The types stay |
| `GET /api/model-packs/limits/` | The largest upload, the addresses allowed, and whether you may install |

- `status` goes from `checking` to `checked` or `refused`, then `installing`, `installed` or `failed`. An older version becomes `replaced`. Ask again until it isn't `checking` or `installing`.
- `packs` are the packs of a bundle to install, all by default. `with` are missing packs from the library to install first.
- 409 means that the pack isn't checked, has errors, or that another one is being installed.
- An address must be `https`, under the pack source or at an allowed host. See [the settings](../settings.md#3d-model-packs-model_pack_).

## The library

| Call | What it does |
|---|---|
| `GET /api/model-packs/library/` | What the library has. Kept for an hour, `?refresh=1` reads it again and needs install rights. `min_danbyte` is the oldest Danbyte that can use a pack, and `refused` says why this one can't install it |
| `POST /api/model-packs/library/install/` | `{"id", "auto"}`. With `auto` it installs by itself when there is nothing to review |
| `GET /api/model-packs/library/types/` | The list of types, in pages: `search`, `ordering`, `f_has_3d`, `f_vendor`, `f_kind`, `f_category` |
| `GET /api/model-packs/library/types/facets/` | The values of the filters with their counts |
| `POST /api/model-packs/library/add/` | Adds types: `{"ids", "stack_positions", "images", "source"}`, at most 20 |
| `GET`, `POST`, `DELETE /api/model-packs/library/offer/` | The library as your browser or a file brought it |

`source` is `server`, `browser` or `file`. With `browser`, `yaml` carries the text of each file. Without internet access the first call answers `offline: true`, and 502 means that the library couldn't be read.

## Models and parts

| Call | What it does |
|---|---|
| `GET /api/device-types/<id>/model-generated/`, `/api/module-types/<id>/model-generated/` | The layout of a model that Danbyte makes. 404 when the type has its own |
| `GET`, `POST /api/device-types/<id>/studio/` | What is needed to make photos, and storing them. An old `token` answers 400. `overwrite` names what may be replaced |
| `GET /api/accessory-types/`, `/api/port-parts/`, `/api/rack-kits/` | The parts of packs, each with a `model/` |
| `GET /api/devices/<id>/module-model/<module id>/`, `accessory-model/<id>/`, `port-part/<id>/` | The same models through a device, for someone who may view the device but not the types |

## Lights {#lights}

`GET /api/device-leds/?devices=<id>,<id>` says what each light shows now. It also takes `device` or `rack`, and `POST` for long lists.

- `leds` are the lights of the chassis and `bays` those of each module. One that is left out is off.
- A state is `green`, `amber`, `red`, `blue` or `neutral`, with `_blink` when it blinks.
- `covers` and `bay_covers` are the dust caps to hide. `plugs` is what is in each port, and `stacks` the stacks with their cables.
