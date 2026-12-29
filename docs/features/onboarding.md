---
icon: lucide/rocket
---

# First-time setup

The first time an administrator signs in, Danbyte asks a few questions. It takes about two minutes, and you can skip any of them. Everything can be changed later in Settings.

![The setup at the step Connectivity, with the other steps on the left](../assets/admin/setup.png)

| Step | What you choose |
|---|---|
| **Welcome** | Light or dark, and the [style of the menu](preferences.md#side-panel). From an administrator of all tenants it is also the [default for new users](preferences.md#default-look) |
| **Connectivity** | **Online** or **Offline**. Offline stops the [connections below](#connectivity) that say so |
| **Use** | What you will use Danbyte for. It only changes the list of next steps |
| **First site** | A name, and a location in it if you want |
| **Site access** | One IT team, or a group for [each site's own IT](../access/local-it.md) |
| **Device library** {: #device-library } | [Models of devices](../dcim/model-packs.md) to install. Offline, you upload them |
| **Integrations** | Which other systems you will connect. You set each up on its own page later |

Each step is saved when you press **Continue**. It never asks for passwords.

A tenant's own administrator gets the steps for the tenant, when it has no sites yet.

## What to do next {#getting-started}

**Getting started** on the dashboard lists the next steps for you, such as the first prefix, a rack with devices, mail and backups. A step is ticked when it is really done. **Dismiss** hides the card.

Find the list again in the user menu, under **Getting started**. **Run setup again** is at the bottom of it.

## What Danbyte connects to {#connectivity}

These are the only connections that Danbyte makes without you giving it an address.

| What for | Where | **Offline** stops it |
|---|---|---|
| New releases | `api.github.com` | Yes |
| Device library | `library.danbyte.net`, or `danbyte-net.github.io` when that doesn't answer. `github.com` | Yes |
| Maps, from each person's browser | `openstreetmap.org`, Esri for satellite | No. Use a server of your own under [**Settings → Devices & maps → Site map**](../reference/app-settings.md#devices-raster-tiles) |
| A daily check of links in documents | The linked pages | No |
| Finding an address on the map, when somebody asks | `nominatim.openstreetmap.org` | No |
| Device types from a GitHub address | `github.com`, `raw.githubusercontent.com` | No |
| Vulnerabilities and end-of-life dates | NVD, OSV, FIRST, CISA, endoflife.date | No, but they are off until you turn them on |
| The assistant | The provider you choose | No, but it is off until you choose one |

## API

| Call | Who | |
|---|---|---|
| `GET /api/setup/` | Anybody signed in | The steps this user may do, and the present answers |
| `POST /api/setup/` | Administrators | `online`, `auto_update_enabled`, `interests`, `netbox_import` |
| `POST /api/setup/complete/` | Anybody signed in | Marks the setup as done, for what this user may finish |
| `GET /api/setup/checklist/` | Anybody signed in | The next steps |
| `POST /api/setup/checklist/dismiss/` | Anybody signed in | `{"dismissed": true}` or `false` |
