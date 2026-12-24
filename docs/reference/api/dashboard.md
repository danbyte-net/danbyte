---
icon: lucide/layout-dashboard
---

# Dashboard API

The endpoints behind the [dashboard](../../features/dashboard.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte.

| Call | What it does |
|---|---|
| `GET /api/dashboard/?include=` | The figures. `include=recent_ips,latency_by_kind` works out only those. Without it, all. An unknown name answers 400 |
| `GET /api/dashboards/` | The dashboards you can see. `built_in` has those from Danbyte |
| `GET /api/dashboards/sites/` | The built-in **Sites**. 404 for a user with fewer than two sites |
| `POST /api/dashboards/<id>/duplicate/` | A copy of your own |
| `POST /api/dashboards/bulk-delete/` | `ids`, `dry_run`. Only your own are deleted |
| `GET`, `PUT /api/dashboards/home/` | Which one opens first. `{"id": null}` goes back to your own layout |
