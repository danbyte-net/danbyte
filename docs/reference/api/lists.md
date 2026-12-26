---
icon: lucide/table
---

# Lists API

The endpoints behind [lists and columns](../../features/table-preferences.md), [saved views](../../features/saved-views.md) and preferences. How to page, sort and filter a list is on
[REST API](../api.md).

| Call | What it does |
|---|---|
| `GET /api/prefs/columns/`, `<table>/` | Your layouts. `source` says where one is from: `user`, `preset`, `default`, `tenant_forced` or `none` |
| `/api/prefs/presets/` | Presets: `name`, `everyone`, `weight`, `user_ids`, `group_ids`, `capture` (`"all"` or a list of tables), `remove_tables` |
| `POST /api/prefs/presets/<id>/reset/` | Removes the users' own layouts. `"dry_run": true` only counts |
| `/api/saved-filters/` | Views. `?object_type=device` |
| `POST`, `DELETE /api/saved-filters/<id>/pin/` | `scope` is `me` or `tenant` |
| `GET /api/list-fields/` | The fields a list has |
| `GET`, `PUT /api/me/prefs/` | Your preferences |
| `GET /api/notifications/` | Your 30 newest notifications, and how many are `unread`. `?limit=` takes 1 to 200 |
| `POST /api/notifications/read/` | Marks them read: `{"ids": […]}` or `{"all": true}` |
| `GET`, `PUT`, `DELETE /api/prefs/sidebar/default/` | The menu that the tenant starts with |

`PUT /api/prefs/columns/<table>/` takes `order` and `hidden`, and if you want `pinned` (a list) and `widths` (`{"name": 220}`, whole pixels from 48 to 2000). If you leave
out `pinned` or `widths`, they stay as they are. Send them empty to clear them.

Two keys of `/api/me/prefs/` hold more than a value:

- `tab_pins`: `{"/devices/$id": ["snmp", "routing"]}`. `null` removes all.
- `sidebar`: `{"v": 1, "order": […], "hidden": […], "items": {section: [pages]}, "bottom": […], "main": […]}`. `null` resets it.
