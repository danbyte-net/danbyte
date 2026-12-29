---
icon: lucide/file-clock
---

# Stored configurations

Save a device's configuration in Danbyte by pasting it or uploading a file. Each save is a new version. If you have
[Oxidized](oxidized.md), use that instead: it gets them by itself.

## Save one {#on-the-device}

1. Open the device and go to **Software → Config**, to **Stored config**.
2. Press **Add config**, and paste the text or upload a file.
3. Add a **note** on why, if you like, and save.

A file must be plain text (UTF-8) of at most 2 MB. The same text as the last version isn't saved again.

**Edit** makes a new version from the one you see. To go back to an old version, open it under **History** and save it
with **Edit**. **Diff** compares two. Above 50,000 lines the browser doesn't compare them.

The colors come from the language, which Danbyte guesses. Choose another in the menu. It knows Cisco, Arista, Junos,
FortiOS, RouterOS, LANCOM and common file formats.

The newest version is also compared with your template under [config drift](iac-runner.md), and
[compliance rules](compliance/configuration.md) can check which lines are in it.

## Delete old versions {#retention}

All versions are kept unless an administrator of the tenant sets a limit under
**Settings → Devices & maps → Devices → Saved device configs**:

| Setting | |
|---|---|
| **Delete after** | Days, 1 to 36500 |
| **Versions per device** | 1 to 10000, the newest first |

A version goes when either says so. The newest one is never deleted. This runs each night.

## Permissions {#who-can-see-and-store-configs}

!!! warning "Configurations hold passwords"
    They have SNMP communities, keys and passwords in them. So *view* on a device isn't enough to read one.

| To | You need on the device |
|---|---|
| Read them, and see the text of config drift | *view* and *view config* |
| Save one | *view*, *view config* and *change* |

The change log says who saved which version. The text is written there as `•••`.

Use the API: [Configurations API](../reference/api/configs.md).
