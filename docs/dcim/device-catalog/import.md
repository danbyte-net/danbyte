---
icon: lucide/import
---

# Device catalog: import and share

Most hardware is already described by others. Get it from the library, and share your own with a bundle.

## Import from the library {#importing-from-the-netbox-devicetype-library}

1. Open **DCIM → Catalog → Device types** or **Module types** and press **Import from library**.
2. Search for the part number.
3. Press **Add**. When it says **Get pack**, it comes with a 3D model. See [Model packs](../model-packs.md).

You get the ports, module bays, height, weight, airflow and photos. The manufacturer is added when you don't have it. The descriptions come from the public
[devicetype-library](https://github.com/netbox-community/devicetype-library).

You need *add* on device types, module types or rack types, whichever is in the file.

### Import a link or a file

Press **Link or file…** for something that isn't in the list. It takes:

- links to `.yaml` files on GitHub, one on each line;
- a link to a folder on GitHub, such as all types of one manufacturer. It runs in the background;
- YAML that you paste;
- `.yaml` files, or a `.zip` with them.

A file can be 2 MB. Whatever Danbyte can't use is listed after the import.

**Can be stacked** is for switches that can be in a stack. It changes the first number of each port name to the member's number, so one type fits every member. See
[Names in a stack](../virtual-chassis.md#position-aware-interface-names).

### Without internet access

- [Browse library](../model-packs.md#without-internet) works through your browser, or from a file.
- For links, tick **Download with my browser**. Your browser then gets the files and sends them to Danbyte. The web server must allow
  `raw.githubusercontent.com` and `api.github.com` in `connect-src`. The nginx file that comes with Danbyte does.

### What to check after an import

- A front port has one rear port in Danbyte. One with several keeps the first, and one with none is left out.
- The library has no cooling method or heat output. Fill them in yourself.
- Links in the comments of a file are added to the type's **Documents** tab.

Types from an old import can still have such links in their description. This command moves them. Without `--apply` it only lists them:

```bash
.venv/bin/python manage.py description_links --tenant <slug> --apply
```

## Get lost photos back {#reimport-images}

When the photos on the server are lost, the types still name them. **Reimport images** on the **Device types** page gets them again. It changes nothing else.

1. Press **Reimport images**. Leave **Repository** as it is, or give your own copy of the library.
2. Look at the preview. It says for each type whether the library has photos.
3. Start it. Only missing photos are filled in, unless you tick **Overwrite existing images too**.

You need *change* on device types. It doesn't work when update checks are off, because the server then never uses the internet. Restore the media directory from
a backup instead.

## Share a type as a bundle {#bundles}

A bundle is one file with all you did for a model: its fields, ports, panel, marked photos and [SNMP sensors](../../features/snmp-discovery/hardware.md#sensors).

- To make one, open the type and choose **Export → Bundle**. Tick **Include photos** to put them in the file.
- To read one, press **Import bundle** on the **Device types** page. You see what will be made before anything is saved.

A type you already have is skipped, unless you tick **Update the device type if it already exists**. That needs *change* on device types.

A bundle never has a password or key in it. Its sensors only report differences and never change a status, until you say so yourself.

A photo in a bundle can be 3 MB, and all of them 6 MB. A larger one is left out, with a warning.
{ #bundle-photos }
