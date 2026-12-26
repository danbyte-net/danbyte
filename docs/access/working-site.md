---
icon: lucide/map-pin
---

# Working site

Shows only one site in the lists. Pick it in the menu, under the tenant's name. You then see what belongs to that site and what belongs to none.

!!! warning "It is a filter, not a protection"
    Everybody can pick every site they may see. Who may see what is decided by [permissions](../features/permissions.md).

- The site's name is at the top of the page. Press the **×** beside it to see all sites again.
- It lasts until you sign out, in every tab. Changing it reloads the page, so save forms first.
- **Set as home site**, at the bottom of the list, makes it the one you begin with.
- If you may see only one site, it is chosen and locked.

| It changes | It doesn't change |
|---|---|
| Lists, numbers, downloads and reports | Pages of single objects, and what you save |
| The dashboard, search and the lists you pick from | Topology, site map, circuits, tunnels |
| The change log and journals | SLAs, compliance, certificates, monitoring engines |
| The site that is filled in on a new object | Device types, roles and tenants |

In search and when you pick an object, **Show all sites** looks everywhere that one time.

## API

A token isn't affected. Ask for a site with `working_site`:

```
GET /api/devices/?working_site=<site id>
```

It answers what is at the site and what has no site. `site=<id>` answers only what is at it. An unknown site is a 400.
