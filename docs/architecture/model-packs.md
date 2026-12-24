---
icon: lucide/library
---

# Model packs: how it works

How [model packs](../dcim/model-packs.md) and 3D models are built, with the numbers and the reasons. For developers of Danbyte. Names in parentheses are modules, in `api/` unless another place is given.

## Installing {#installing}

`model_pack_install.py`, `model_pack_library.py`, `model_pack_bundle.py`, `community_library.py`.

1. An upload or a download is stored, and checked in the background.
2. The check reads the archive, runs the pack checker (`model_pack_check.py`) and does the whole import in a transaction that is rolled back. What the dialog shows is therefore what will happen.
3. The install does the same and keeps it. One pack is one transaction. A pack in a bundle that fails doesn't stop the others.

- The rights are checked again in the job. They can have changed since the button was pressed.
- The archive's SHA-256 is stored, and an install refuses an archive that changed after its check.
- The address and the SHA-256 of a pack from the library are read by the server, and never taken from the request.
- There is no uninstall. A pack replaces models on types that devices use, and nobody can say what was there before or what changed since.
- A pack that isn't installed goes after a day. A check or install that stopped counts as failed after two hours. At most 10 wait at a time.
- A pack that installs by itself may only add types. Anything that changes what exists waits for a person.

### An archive from outside {#security}

A pack is data. Nothing in it is run and nothing is unpacked to disk. Each file is read into memory and goes through the same checks as an upload.

| Refused | Limit |
|---|---|
| A path with `..`, a drive or a backslash, a link, an encrypted file, a file twice | |
| A kind of file that a pack doesn't have | |
| Entries | 5,000 |
| Unpacked | 1 GB, and 200 times the packed size for a file over 1 MB |
| YAML, Markdown, picture | 2 MB, 1 MB, 8 MB |

A bundle has one set of limits for all of it. It can then not be used to get round one.

With **Use my browser**, the browser gets the library's files and sends them. They are handled as an upload, with the same rights and limits, and only shown to the user who sent them, for 7 days.

## Bringing a type up to date {#update}

`model_pack_update.py`, `model_pack_components.py`.

Each import stores on the type what the pack said (`pack_state`). Only with this third version can it tell a change by a user from a change in the pack. A type without it, from before, is only filled in: nothing is removed.

- A template is removed only when the last import set it, it is unchanged and nothing points at it. Its name stays in the record. A user who removed one doesn't get it back.
- A changed field reaches the ports of devices by the same rule: only a port that still has the old value follows. It is the same row, so cables and addresses stay.
- Names aren't changed this way. A renamed template is one removed and one added.
- `sync_type_components` finds the old values in the change log of the template. Where the log has none, it lists the ports and leaves them, unless `--force`.

### A port that becomes a bay

`model_pack_bays.py`. The device's port becomes the port of a new module, as the same row, when it is in use: it has a cable, an address or a member, is a stack port in a stack, or was edited. A module isn't installed for a free port, because
the switch may not have it.

With several modules for the bay, the first whose port has the same type is taken, then the type at the other end of the cable, then the same family of stack ports, and else the first.

### Stack members {#stack-members}

`stack_members.py`. A type can be in a stack when `meta.stackable` says so, when it has a stack port, or when a bay takes a module with one. The leading number of its interfaces and power ports becomes `{position}`. Management ports and
bays keep their names, so that the anchors in the model still fit.

Module types aren't renamed, because one module type fits stackable and other chassis. Their ports get the member's number when they are made.

## Names in a model {#names}

`model_anchors.py`, `anchor_names.py`. A model is scanned when it is stored. What matches nothing is a warning and never stops the save.

An anchor finds its port in this order: the exact name, the member's name, then the other spelling of the same family (`Gi` and `GigabitEthernet`). Two that match equally well match nothing, because a wrong port would be worse than none.

## Models that Danbyte makes {#generated}

`model_generated.py`, `model_generated_cases.py`. The server makes a layout in JSON, and the browser draws it. It is the same each time for the same type.

- The body is the recorded size, else 440 mm by its units with 0.8 mm less. It is never wider than the 450 mm between the rails. A width of 470 mm or more with ears is taken as the width over the ears.
- Without a depth: 100 mm for a patch panel, 350 mm for one unit, 500 mm from two units.
- Interfaces are one over two from ten ports. Patch panels have rows of 24 at up to 17.5 mm, with 10 mm between groups of six, on at most 90 % of the width.
- A face that is too small first closes the gaps, then drops the numbers, then makes the openings smaller.
- It has the same names as a made model. Marks, cables, lights and photos then work without any other code.
- The version of the layout is in its address. A browser can keep it for a day and still never show an old one.
- It is off by default, because not every device is worth drawing.

## Photos from a model {#photos}

`model_studio.py`, `model_projection.py` and `frontend/src/lib/studio-projection.json`.

- The browser makes the pictures, because the server has no graphics card. Front and rear are 2,000 pixels wide without perspective and exactly the rack face, so that they fit a unit as they are.
- Photos of a pack are made in Blender with the same frame. The server puts the marks on them with the same arithmetic as the browser. Both read the same table of sizes.
- What a user uploaded or placed is never replaced unless it is ticked.
- A set is out of date when the model, the frame or the modules in the picture change.

## Drawing in 3D {#drawing}

- The far copy is used from 14 m. In a rack it goes by the size on the screen.
- Equal devices share one draw call for each part, and a plug is loaded once for the whole room.
- Over the triangle budget, a device on the floor becomes its chassis alone and then a box. A device in a rack becomes its far copy and then a box.
- The viewer has a studio light, soft shadows, and dark corners from screen-space ambient occlusion. The room doesn't have the last one, because hundreds of devices would be too slow. A computer without WebGL 2 or with under 4 GB of memory gets the plain picture. `danbyte:viewer-look` in `localStorage`
  takes `full` or `plain`.
- A model with its own baked occlusion (a second UV set) is used everywhere, and the viewer's own is then weaker. Rack kits leave it out, because their parts are moved and repeated.

### Rack kits {#rack-kits}

`rack_kits.py`. A pack has one kit for a style of rack, and not a model for each size. Each part keeps its size and moves with the nearest edge, unless it says that it is stretched. The import reads from the kit where unit 1 and the front rail are. Devices then stand
where the kit has its holes.

### What is in a port

The transceiver's part number is compared without case and without a `=` at the end. A cable without a part that fits shows nothing, because a wrong plug would be worse. APC never gets a flat cord.

## Lights {#lights}

`led_state.py`. One call answers for all devices that are drawn, with the same number of queries for one as for 500.

- A device's light follows its checks, by the same rule as the alerts for a root cause. Without monitoring it is never green: green means that Danbyte has seen it up.
- Old or unknown data is off. A light never shows a state that Danbyte doesn't know.
- A status counts by its color and not by its name, because every tenant names its own.
- What the user may not view is neutral, so that a light doesn't tell more than the page.
- Blinking stops for users who have asked their system for less motion.

## Tests

`api/tests_model_*.py`, `api/tests_community_library.py`, `api/tests_led*.py`, `api/tests_stack_member*.py`.
