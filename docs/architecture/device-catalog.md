---
icon: lucide/box
---

# Device catalog: how it works

How the [device catalog](../dcim/device-catalog.md) is built, with the numbers and the reasons. For developers of Danbyte. Modules are in `api/` unless another
place is given.

## Types and devices

- Ports are copied from the type when a device is made, and never changed behind the user's back later. Sync compares names only. A device that was changed by hand then
  keeps its changes.
- A name the device already has is skipped, so an import that makes the ports first doesn't fail.
- A marker or a slot on the panel counts as a port of the type. Without that, a sync could leave a mark that points at nothing. Front ports are the exception, because a mark
  can't say which rear port they belong to.
- A renamed template takes its marks with it. A device's port keeps the key it was made with, so a renamed port still finds its mark.
- The sync of all devices checks the permission again for each device in the job. That a user may sync the type doesn't mean that they may change each device.
- Deleting a type never deletes a device. Its `device_type` becomes empty.
- Platforms in use are counted in the whole tenant, not only among what the user may see. Otherwise a platform could look unused.

Nothing is seeded, except the statuses of inventory items. The lists of connectors and port types are constants. They follow the public library, so that its files import
unchanged.

### Size

A box taller than its units is refused: 44.45 mm for each and 0.5 mm for rounding in datasheets. It is checked only when height, units or DIN profiles change, so that an old record
can still be edited. A too wide box is not refused, because racks are 10 to 23 inches and many datasheets give the width with the ears.

## Rack mounting {#rack-mounting}

`rack_mount.py`. An offset is how far the front of the device stands before the ears. The ears are what touches the rail, so this is the one number that places the device.
Nothing recorded means ears in front, level with the front, as all types were before.

- A 3D model stands by its origin, which is the front of its ears, and not by the front of its box. Handles and adapters in front of the ears then stick out as they should. A model
  whose origin is outside its own box isn't made to the format, and stands by its box.
- A device without ears and with a known size is drawn in that size, in the middle of the rack and on its lowest unit. Stretching it to the unit would draw a desktop router as wide as a
  switch.
- Reversed devices stand by their rear.

## Library and bundles

`devicetype_import.py`, `community_library.py`, `device_library.py`.

- YAML aliases and merge keys are refused, because a few lines of them can unfold into millions.
- What an import can't use is reported and never dropped in silence.
- **Reimport images** also counts a photo as missing when the field is set but the file is gone. That is just the case it is for: after the media directory is lost, the database still
  says that there is a photo. A photo's old file name has the library's name in it and is tried first. Over 50 types it runs in the background (`REIMPORT_SYNC_CAP`).
- A bundle has names and never ids, because ids are different in each installation.
- Imported sensors are set to `drift`, whatever the file says. A file from someone else must not be able to change a status.
- A bundle is checked by the same rules as the form, and refused whole.
- Photos in a bundle are checked by their bytes and not by their name. A photo is at most 3 MB and all 6 MB.

## Photos

`images.py`. At most 2,000 pixels on the long side. Hidden data such as GPS, camera and comments is removed, because photos of types are served without signing in. A photo without
such data is stored as it was sent. Animated pictures keep their frames. `manage.py strip_photo_metadata` does the same for photos from before that rule, and `--dry-run` lists them.

Marks are stored as parts of the photo, 0 to 1, so that they fit whatever size it is drawn in. A photo's calibration goes when the photo is replaced, but not when it is only resized.

A module bay on a photo shows only whether it is taken. It has no speed and no health to show.

## Modules {#modules}

A module owns its ports by `module_id` and not by their names, so that renaming a port doesn't change who it belongs to.

- **Moving or replacing** pairs each port with the new type's: first by the same name pattern, then by place in the list where the type of port is the same. A paired port is the same row, so everything
  that points at it stays: cables, addresses, VLANs, the journal.
- A port that lost its template, or was renamed by a user, is left alone.
- **Adopting** is all or nothing. *Other* counts as no type, because the library gives that type to the uplinks and power inlets that a chassis only reserves for a module.
- `module_fit.py` suggests a module from the ports. It only counts when the ports are all those of the module and no others. Some switches list the ports of every module they could
  take, and those prove nothing. It never says anything about power supplies and fans.
- Suggested part numbers are read through the bay's template. A change on the type is then seen on all devices at once.
- Modules from before ownership was recorded got their ports only where it was certain. The rest belong to the device.

## 3D models {#3d-models}

`model_3d.py`, `model_ports.py`. In the frontend, `components/floorplan3d/model-upload.tsx`.

- Every format is made into one binary glTF in the browser. The server keeps one format, and never opens CAD files. The converters come with Danbyte, so it works without internet access.
- A model may not point outside itself. Otherwise it could make the browser of everyone who looks at it fetch something.
- A few hundred bytes of glTF can ask for gigabytes of memory. That is why what it declares has limits and not only the file. The browser checks the same before it reads one.
- Extensions that need a decoder from elsewhere are refused. Meshopt comes with Danbyte, and needs `'wasm-unsafe-eval'` in the page's policy.
- The file is never served from `/media/`, but by the type's own endpoint with its permission.
- Ports are stored as parts of the upright box, 0 to 1, each with the direction it faces. They then stay in place when the model is fitted to another size, or its **Up axis** changes.
- A new model within 5 % of the old proportions may keep them (`SIMILAR_TOL`).

## Copies for a site {#local-copies}

`type_copies.py`. A copy keeps its origin as it was when it was copied. That third version is what tells a change in the copy from a change in the original, and what makes a conflict: both sides
changed the same thing differently.

- Files aren't copied. A file is deleted when no row names it any more.
- An import of a pack never matches a copy. It changes the original and lists the copies.
- Devices can only move between two types of the same shape, so that every port has its counterpart.

## Tests

`api/tests_device_library*.py`, `api/tests_devicetype*.py`, `api/tests_model*.py`, `api/tests_module*.py` and `api/tests_type_copies*.py`.
