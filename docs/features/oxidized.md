---
icon: lucide/history
---

# Oxidized

[Oxidized](https://github.com/ytti/oxidized) saves the configurations of your network devices. Danbyte shows them on the
device or VM: the current one, the history and what changed.

The text stays in Oxidized. Danbyte only keeps which node belongs to which device, and holds a configuration in memory
for a few minutes while somebody reads it.

## Connect {#turning-it-on}

1. Turn on **Settings → Integrations → Integrations → Oxidized config backups**. It is per tenant.
2. If Oxidized has an internal address, an administrator adds it under
    [**Settings → Network → Allowed internal addresses**](../reference/app-settings.md#network-allowed).
3. Open **Oxidized** in the menu and add a connection: the URL of oxidized-web, and a username and password if it needs
    them.
4. Press **Test**. It says how many nodes Oxidized has.
5. Press **Sync nodes**.
6. Give *view config* to those who should read configurations. Nobody but superusers has it from the start.

After that it syncs every 30 minutes, or as you set under **Sync every**. The password is stored encrypted and never
shown again. If you change the URL's host or the username, you must enter it again.

| You see | Do this |
|---|---|
| The test can't reach it | Do step 2. `DANBYTE_SSRF_ALLOWLIST` on the server does the same |
| *The server's answer isn't from oxidized-web* | The URL opens something else |
| *Oxidized has no backup of this device yet* | Oxidized knows the device but never read it. Look at its log |
| No **History** or **Diff** | Oxidized must save to *git*. With files, there is only the current one |

## Read a configuration {#on-the-device-or-vm}

Open the device or VM and go to its **Config** tab, to **Config backup**.

| View | |
|---|---|
| **Current** | The configuration now. **Find in config** shows only lines that match |
| **History** | Every version. **View** opens one, **Diff to current** compares it |
| **Diff** | Two versions side by side |

**Fetch now** asks Oxidized to read the device next. **Changed since you last looked** means that there is a newer
version than your browser saw last time.

Danbyte also takes the [software version](lifecycle.md#where-the-running-version-comes-from) from it. And
[compliance rules](compliance/configuration.md) can check which lines are in it.

## Which node is which device {#matching-nodes-to-devices-and-vms}

Danbyte looks for a device or VM with the node's address, then with its name. `core1.example.net` is the same as
`core1`. Under **Matching** on the connection you can choose only one of the two.

If two fit, none is linked. The page **Oxidized** lists these under **Unmatched nodes**, with the reason. **Pin** links
one by hand, and a pin is never changed by a sync.

### Proposed links {#proposed-links}

When a node that Danbyte already knows fits another device than before, the link is only **Proposed**. Nobody can read
its configuration there until you press **Confirm**.

!!! warning "Check before you confirm"
    Whoever may rename a device or give it an address could make a node fit it, and then read the configuration of
    another device. Check that it is the right one. Pin the nodes of sensitive devices.

New nodes, and all nodes at the first sync, are linked at once.

## Permissions {#who-can-read-a-config}

!!! warning "Configurations hold passwords"
    They have SNMP communities, keys and password hashes in them. No built-in group has *view config*, not even
    Administrator. Give it only to users who may know those.

| To | You need |
|---|---|
| Read configurations | *view* and *view config* on the device. For VMs it is a permission of its own |
| Pin or confirm a node | *add* on **Oxidized node links** and *change* on the connection |
| Unlink one | *delete* on **Oxidized node links** and *change* on the connection |

A user limited to some sites only sees and changes links there. You can't pin or confirm a node to a device you may
read, unless you may already read that node's configuration.

Use the API: [Configurations API](../reference/api/configs.md). How it works inside:
[Configurations: how it works](../architecture/configs.md).
