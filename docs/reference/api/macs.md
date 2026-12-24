---
icon: lucide/fingerprint
---

# MAC addresses and search API

The endpoints behind [MAC addresses](../../ipam/mac-addresses.md) and [search](../../features/search.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `GET /api/search/?q=` | Search. `type`, `limit` (20, at most 100) and `cursor` |
| `GET /api/macs/` | One row for each MAC address, in pages. Needs *view* on MAC addresses |
| `GET /api/macs/<mac>/` | One, with `location`, `ips_observed`, `names` and `name` |
| `POST /api/macs/bulk-remove/` | Removes several. `values`, `remove_objects`, `clear_interfaces`, `unpair_ips`, `dry_run` |
| `/api/mac-addresses/` | The MAC objects |
| `POST /api/mac-addresses/bulk-delete/` | `{"ids": […]}` |
| `GET /api/monitoring/mac-sightings/` | The learned ones. Filters `site`, `device`, `vlan`, `state`, `kind`, `q`. Pages of at most 500 |

- `<mac>` can be in any notation.
- The bulk calls take at most 2,000 at a time. `dry_run: true` only counts.
- `location` is `null` or has `kind` (`access` or `behind_uplink`), `site`, `device`, `interface`, `vlan`, `since`, `last_seen` and `stale` (not seen for
  a day).
- `state` is `present`, `gone` or `all`.
- `ordering` of `/api/macs/` is `mac` or `location`. `summary.building` is true while the list is built after an upgrade. It then has only a part.
- Ids of another tenant, or outside your sites, are left alone.
