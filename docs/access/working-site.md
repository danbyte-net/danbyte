# Working site

In a tenant with many sites, most work is about one of them. The **site
picker** under the tenant switcher in the sidebar holds **All sites** or one
site. With a site chosen, the app shows that site's objects and the ones that
belong to no site.

!!! warning "A filter, not security"
    The working site decides what a list shows, never what someone may see.
    [Permissions](../features/permissions.md) and
    [site separation](site-separation.md) are the only boundary. Anyone may
    switch to any site they can view, and an object at another site opens as
    always from its link.

## Choosing a site

- Pick a site in the sidebar. The list gets a search box from eight sites.
- The chosen site always shows in the top bar. Click its name to switch, or
  the **x** beside it to go back to **All sites**.
- The choice lasts for the session, in every tab. Switching tenant starts
  again at your home site, or **All sites**.
- The picker is not shown in a tenant where you can view fewer than two sites.
- Someone whose permissions reach exactly one site sees that site with a
  padlock and has nothing to pick. Someone limited to several picks among
  those, or all of theirs.
- If the chosen site is deleted, or you may no longer view it, you are back at
  your home site, or **All sites**.

### Home site

Your home site is where a new session starts. Choose a site and pick
**Set as home site** at the bottom of the site list; the home site has a
house beside its name. On **All sites**, **Start at All sites** removes it.
Setting it does not switch the site you are working in now.

The home site is kept on your profile and is read against your permissions
each time: if you can no longer view it, or it is in another tenant, you
start at **All sites**.

Switching reloads the page, so save a half-filled form first. Other open tabs
refresh their data and keep their forms.

## What it narrows

| | With a site chosen |
|---|---|
| Lists, their counts and facets, "Select all", downloads | The site's rows and the shared rows |
| Cables | Cables with an end at the site, and cables with no end at any site |
| Dashboard | The site, unless the dashboard has its own site or region scope. The [site widgets](../features/dashboard.md#site-widgets) and the built-in Sites dashboard show every site |
| Search | The site's objects first; **Search all sites** widens one search. A `site:` token wins |
| Object pickers | The site's objects; **Show all sites** under the list widens that one picker. Pickers for a far end (a cable's other side, tunnel and circuit ends, NAT, dependencies, stack members) offer every site |
| Change log and journal lists | Entries about the site's objects and shared ones |
| New objects | Their site field starts at the chosen site; you can change it |
| PDF and other reports of a whole list | The site the list showed when the report was started |

A list with nothing at the chosen site says **Nothing at** the site, with
**Show all sites** beside it.

Which site a row belongs to is the same as for permissions:
[Which rows belong to a site](site-separation.md#which-rows-belong-to-a-site).

## What it leaves alone

- Detail pages and everything on them. An object at another site says so next
  to its name.
- Saving, deleting and bulk actions on rows you picked.
- Lists of types that belong to no site: device types, roles, tenants, and the
  Sites list itself with its [Overview](../features/site-overview.md), which is
  there to compare sites. With site separation's local catalogs on, a catalog
  entry that belongs to a site follows it.
- Circuits, tunnels, L2VPNs, the topology, the site map and cable traces. They
  connect sites, and hiding one end would be misleading.
- SLA, compliance, certificates and monitoring engines.
- A list filtered to another site by its **Site** facet.
- Background jobs, schedules, webhooks and live updates.

## API

API tokens ignore the choice made in the app. A request can ask for a site:

```
GET /api/devices/?working_site=<site id>
```

It answers the site's rows and the shared ones. `working_site=all` answers
every row. A site that does not exist, belongs to another tenant or is hidden
from you is a `400` with the same message, `Unknown site.` The `site`
parameter is still there and answers only the rows at that site.

The app itself reads and sets the choice at `/api/working-site/`:

| Request | Answer |
|---|---|
| `GET` | `site` (or null), `home` (or null), `locked`, `count`, the first 200 `sites` by name, and the object `types` it narrows. `?q=` searches the sites |
| `PUT {"site": "<id>"}` | Chooses a site; `null` is All sites |
| `PUT {"home": "<id>"}` | Sets the home site; `null` removes it |

It answers session logins only; an API token gets a `403`.
