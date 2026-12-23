---
icon: lucide/rocket
---

# First-time setup

A new install greets its first admin with the **setup wizard**: a few
questions about the install and the tenant, about two minutes, every step
skippable. After it closes, **Getting started** keeps a list of the next
steps on the home dashboard until they are done or dismissed.

Nothing is forced. Every choice the wizard makes is also on a settings page,
and the wizard never asks for a secret: SMTP, LDAP, single sign-on and API
tokens stay on their own pages.

## Who sees it

| User | When it opens by itself | Steps |
|---|---|---|
| Deployment admin | The install's setup was never completed or skipped. | All of them. |
| Tenant admin who may add sites | The tenant has no sites and its wizard was never completed or skipped. | The tenant steps (no Connectivity). |
| Everyone else | Never. | - |

A deployment admin is anyone who may change deployment settings ([**Settings →
Updates**](../reference/app-settings.md#updates)); a tenant admin is a tenant-scoped administrator. Steps the user
may not act on are left out: no Device library step without the rights to
install packs, no First site step without add on sites.

**Skip setup**, **Finish** and closing the dialog all mark it complete, for
the deployment (a deployment admin) and for the tenant: it never opens by
itself again. Each step has already saved on **Continue**, so closing
midway loses nothing.

An install upgraded to 0.21 that already had a site, or a tenant that had
finished or skipped the old dialog, counts as set up: the wizard does not
open after the upgrade.

## The steps

The dialog has the steps on the left with what is done, what is next and how
far along you are, and one question on the right. **Back** goes to an
earlier step, **Skip** moves on without saving the step, **Continue** saves
it and moves on. A save that fails stays on the step and marks the field.

1. **Welcome** - the theme: light, dark or system (follow the operating
   system). It applies at once, for this browser.
2. **Connectivity** (deployment) - **Online** or **Offline**.
    - Offline turns on the airgap switch (*Disable update check* on
      [Settings → Updates](../reference/app-settings.md#updates)) and turns automatic updates off.
    - Online turns the update check on and offers **Install updates automatically**.
    - The step lists what Danbyte contacts by itself. See
      [Connectivity](#connectivity) below for which of those Offline stops.
3. **Use** (tenant) - what you will use Danbyte for: IP address management,
   racks and cabling, monitoring, floor plans and 3D, virtualization,
   automation. Pick any or none. It only tailors the getting-started list.
4. **First site** (tenant) - a site name, optionally its **Short name**
   (`KBH`, see [Site](../models/site.md)), and optionally a location in it.
   Blank skips. Going back and changing the name renames the site the wizard
   made rather than adding a second one.
5. **Site access** (deployment administrators who may add groups) - *Who
   manages your sites?* **One IT team** is picked and makes nothing. **Local IT
   at each site** makes a group per site, and optionally a *Head office* group;
   the step lists them before **Continue**. See
   [Local IT per site](../access/local-it.md).
6. **Device library** (tenant) {#device-library} -
    - Online: the packs and bundles of the public
      [device library](../dcim/model-packs.md#browse-the-library), with the
      *Danbyte starter library* bundle picked when it isn't installed, and a
      search box. Packs a picked bundle brings are marked *In bundle*.
      **Continue** adds the picked ones; they are checked and
      [install by themselves](../dcim/model-packs.md#auto-install) when there
      is nothing to review, in the background.
    - Offline: **Upload .zip…** opens the usual install dialog.
7. **Integrations** (tenant) - the switches from
   [**Settings → Integrations**](../reference/app-settings.md#integrations), with their switches, saved on
   **Continue** through the same settings. Only the switch: each
   integration's connection is set up on its own page, and becomes an item
   on the getting-started list. One more card, **Coming from NetBox?**, puts
   the [NetBox import](netbox-import.md) on the list in place of *Add your
   first prefix*.
8. **Done** - what was set, each pack with where it stands (*Checking…*,
   *Installing…*, *Installed*, *Needs review* with a link to the pack, or
   *Failed*), and the getting-started list.

### Connectivity {#connectivity}

What Danbyte contacts on the internet without an operator setting up a
host, and whether **Offline** stops it:

| Call | Host | Offline stops it |
|---|---|---|
| Release check, automatic updates and upgrades | `api.github.com` and the release assets | Yes |
| Device library and pack downloads | `danbyte-net.github.io`, `github.com` | Yes |
| Map tiles, loaded by each browser while a map is open | `openstreetmap.org`; satellite: Esri | No: set your own tile server under [**Settings → Devices & maps → Site map → Raster tiles**](../reference/app-settings.md#devices-raster-tiles) |
| Daily check of stored document links | The linked sites (imported device types bring vendor datasheet links) | No |
| Site address and region boundary lookup, on request | `nominatim.openstreetmap.org` | No |
| Device type YAML import from a GitHub URL, with its elevation images | `github.com`, `raw.githubusercontent.com` | No |
| Vulnerability feeds and end-of-life data | NVD, OSV, EPSS, CISA KEV, endoflife.date | No: off until turned on on their own settings |
| The assistant's model | The configured provider | No: off until a provider is picked |

Everything else Danbyte reaches is a host an operator configures: SMTP,
LDAP, single sign-on, Zabbix, PRTG, Oxidized, ServiceNow, Catalyst Center, hypervisors, webhooks and
notification channels, backup targets, Vault.

## Getting started {#getting-started}

A list of recommended next steps, shown

- as a card at the top of the home dashboard: how many are done (*3 of 9*),
  the next three open ones, **Show all**, and **Dismiss**;
- in full from the user menu → **Getting started**, which also brings back
  a dismissed list.

The full list shows what is left first, then what is done.

The card is not shown to a user who has nothing on the list, once
everything on it is done, or after **Dismiss**. Dismissing is per user, in
the active tenant.

Each item has a title, one line, a link to the page where it is done and a
link to its docs. **Done is worked out by the server from real data**, never
from a click: the item is done once what it asks for exists in the tenant.

| Item | Shown to | Done when |
|---|---|---|
| Add your first site | Add on sites | The tenant has a site. |
| Install device library packs | Install rights for packs | A pack is installed. |
| Import from NetBox (*Coming from NetBox?* on) | Tenant admins | A NetBox import succeeded. |
| Add your first prefix (otherwise) | Add on prefixes | The tenant has a prefix. |
| Discover the network | Change on prefixes | A prefix has been swept, or has discovery on. |
| Add and rack devices | Add on devices | A device is in a rack. |
| Draw a floor plan | Add on floor plans | The tenant has a floor plan. |
| Monitor a prefix | Add on check assignments | A check is assigned to a prefix. |
| Check your data quality | Add on compliance rules | The tenant has a [compliance rule](compliance.md#rule-packs). |
| Set up email delivery | Tenant admins | The effective email settings are on, with a server. |
| Set Address of Danbyte | Deployment admins | [The address](monitoring.md#danbytes-address) links in mails start with is set. |
| Schedule backups | Deployment admins | An enabled backup schedule exists. |
| Invite people or connect a directory | Tenant admins | Another user has the tenant, or LDAP or single sign-on is set up. |
| Add people to your site groups | Deployment admins who may add groups | Not listed unless a group made by [Local IT per site](../access/local-it.md) has no members. |
| Choose how updates arrive | Deployment admins | Offline is on, automatic updates are on, or setup was completed. |
| One per integration that is on | Tenant admins (the assistant's model: deployment admins) | Its connection exists: a Proxmox, vCenter or Cloud Director source; a Windows server for DHCP or DNS; a Zabbix, PRTG, Oxidized, ServiceNow or Catalyst Center connection; a discovery profile; an API token for agent access; a model provider for the chat. |

Items tied to a **Use** choice - prefixes and discovery (IP address
management, monitoring), racking devices (racks, floor plans), floor plans,
monitoring - are left out when the tenant picked other uses; with no choice
made, the whole list shows. Who may see an item is decided on the server,
with the same rights its page needs.

## Showing them again

- **User menu → Getting started** opens the list, also after you dismissed it.
- **Run setup again**, at the foot of that list, opens the setup.

Running setup again shows the steps you may edit, filled with the current
values. It is also how to look at the wizard on an install long past its
first run.

## API

| Endpoint | Who | Body | Answer |
|---|---|---|---|
| `GET /api/setup/` | Signed in | - | `{auto_open, steps, deployment, tenant, interest_choices}`. `auto_open`: `"deployment"`, `"tenant"` or null. `steps`: the steps this user may edit, in order (`welcome`, `connectivity`, `use`, `site`, `access`, `library`, `integrations`, `done`). `deployment` (deployment admins, else null): `{completed_at, online, auto_update_enabled}`. `tenant` (tenant admins, else null): `{dismissed, has_sites, interests, netbox_import, site_access}` (`site_access`: `all`, `own` or null, see [Local IT per site](../access/local-it.md)). |
| `POST /api/setup/` | Deployment admins for `online` and `auto_update_enabled`; tenant admins for `interests` and `netbox_import` | Any of `online` (bool), `auto_update_enabled` (bool, only when online), `interests` (ids from `interest_choices`), `netbox_import` (bool) | The GET answer. `400` with a message per field for an unknown field, a wrong type, an unknown interest or automatic updates while offline - nothing is saved then; `403` for a field the user may not change. Deployment fields go through the Settings → Updates serializer; both are in the change log. |
| `POST /api/setup/complete/` | Signed in | - | The GET answer. Marks the deployment complete (deployment admins) and dismisses the tenant's wizard. Idempotent. |
| `GET /api/setup/checklist/` | Signed in | - | `{items, done, total, dismissed}`; each item `{id, title, detail, to, docs, done}`, only those the user may act on. |
| `POST /api/setup/checklist/dismiss/` | Signed in | `{"dismissed": true}` (default) or `false` to show it again | The checklist answer. |

`GET/POST /api/onboarding/` still answers `{dismissed, has_sites}` and
dismisses the tenant's wizard, as before 0.21. `GET /api/me/` carries
`setup_completed` (whether the install's setup was completed or skipped)
beside `onboarding_dismissed`.
