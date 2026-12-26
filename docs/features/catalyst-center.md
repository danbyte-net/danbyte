---
icon: lucide/network
---

# Cisco Catalyst Center

Danbyte reads switches, routers, wireless controllers and access points from Cisco Catalyst Center, earlier called DNA Center, and shows what it found for you to accept. It never changes anything there.

!!! warning "Not tried on a real Catalyst Center yet"
    It is made from Cisco's description of the API, for the releases 2.3.5, 2.3.7 and 3.1. Begin with one building, look at the preview, and [send us a report](#send-a-report) if something is wrong.

## Connect it {#connecting}

1. In Catalyst Center, make a user for Danbyte under **System → Users & Roles** with the role **Observer**.
2. In Danbyte, turn it on under [**Settings → Integrations → Integrations**](../reference/app-settings.md#integrations), and [allow the address](external-sync.md#turning-it-on).
3. Open **Integrations → Catalyst Center**, press **Add connection** and fill in the address and the login. Use the name that is in the certificate.
4. Press **Test connection**. It shows what the user can read.
{ #before-you-start }

If the test says *Role does not have valid permissions to access the API*, make a role of your own that can **Read** the network hierarchy, the inventory and the APIs.
{ #the-account-in-catalyst-center }

## Set up the import {#import-setup}

| Step | What you choose |
|---|---|
| **Devices** | Which kinds, their role in Danbyte, and whether to read interfaces and modules |
| **Sites** | Which building is which site. **Not a site** leaves out a building with its devices |
| **Fields** | Who is right when both have a value |
| **Preview** | What would happen. Nothing is changed yet |
| **Schedule** | The mode, how often, and when something counts as gone |

To try one building, press **Leave all out** and pick it.

For serial number, model and software, Catalyst Center is right unless you change it. For the rest, Danbyte is. An empty field in Danbyte is always filled. In **Automatic**, clear changes are accepted by themselves, but not those of the first run.
{ #who-is-right }

## What you get {#what-is-read}

| In Catalyst Center | In Danbyte |
|---|---|
| Name, serial number, software | The same on the device |
| Platform ID | Device type |
| Management address | Primary IP, if you have its prefix |
| Building or floor | Site |
| Members of a stack | A device for each, in a [stack](../dcim/virtual-chassis.md) {: #stacks } |
| Interface | Interface. Ports you have keep their name, and none is deleted {: #interfaces } |
| Network module, power supply, fan | Module in its bay |

It doesn't read transceivers, VLANs, neighbors, configurations or clients.

## Review {#review}

| Row | What accepting does |
|---|---|
| **New site**, **New device** | Adds it |
| **Matched** | Links it to the device you have |
| **Changed** | Takes the new values |
| **Unclear match** | Pick the device first, or press **Add as new device** |
| **Missing** | Sets the status you choose, *Offline* at first. The device stays |

**Accept … ready** accepts all in the list that need no choice, so filter on a site to accept that site. It goes on in the background when you close the page. **Ignore** hides a row until Catalyst Center's side changes.

A device is found by serial number, then by its address if the name fits too, then by the name at the same site. The same address at another site or in another VRF is an unclear match, because private addresses are used more than once.
{ #how-a-device-is-matched }

A model you don't have is under **Unmatched models**. **Find in the library** looks for it.

### Modules {#modules-power-supplies-and-fans}

When you accept, Danbyte asks once per model what is in the empty bays, and says how it knows:

| | |
|---|---|
| **Controller** | Catalyst Center reports the part |
| **Ports** | Only one module has exactly these ports |
| **Remembered** | Somebody chose it for this model before |
| **Likely**, **Only fit** | A guess, which you confirm |

Power supplies are never guessed. Modules that you put in yourself are never replaced. In a large network the modules come bit by bit, for at most 300 devices each time.

## If it doesn't work

- Something is skipped: the **Runs** tab has the reason for each.
- A run is **Paused**: the controller limits the number of calls. It goes on by itself.
- A login that was refused isn't tried again until the next run, so that the account isn't locked.

### Send us a report {#send-a-report}

Press **Download diagnostics** on the connection. The file has calls, counts and names of fields. It has no addresses, names, serial numbers or passwords. Read it, and attach it to a [GitHub issue](https://github.com/danbyte-net/danbyte/issues).

## Permissions

| To | You need |
|---|---|
| Set up, test, sync | *view* and *change* on Catalyst Center connections |
| Accept | *change* on Catalyst Center changes, and the right to what it writes |
| Unlink a device | *delete* on Catalyst Center linked devices |

[Site roles](permissions.md#site-roles-local-it-in-one-click) don't include these. Give them separately. People of one site then see and accept only what is there.

The calls are on [Integrations API](../reference/api/integrations.md#catalyst-center). How it works inside: [Integrations: how it works](../architecture/integrations.md#catalyst-center).
