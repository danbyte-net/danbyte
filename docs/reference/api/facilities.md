---
icon: lucide/zap
---

# Power and cooling API

The endpoints behind [power](../../features/power.md) and [cooling](../../features/cooling.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't
say.

## Power

| Call | What it does |
|---|---|
| `/api/power-panels/`, `/api/power-feeds/` | Panels and feeds. `?location=` finds the panels of a location |
| `GET /api/power-panels/<id>/affected/`, `/api/power-feeds/<id>/affected/` | The racks and devices behind it, each with `level`. `impacts` has the form that a maintenance takes |
| `POST /api/power-feeds/bulk-update/`, `bulk-delete/` | All or none. On panels, `"with_feeds": true` deletes their feeds too |

## Cooling {#cooling}

| Call | What it does |
|---|---|
| `/api/cooling-sources/`, `/api/cooling-feeds/` | Units and feeds. Deleting a source with feeds answers 409. Both have `affected/` |
| `/api/cooling-intakes/`, `/api/cooling-outflows/` | `cooling_feed_id` or `outflow_id` on an intake, never both. `intake_id` on an outflow |
| `GET /api/devices/<id>/cooling-path/` | The way to each intake. `status` is `fed`, `open`, `loop` or `truncated` |

| Filter | Keeps |
|---|---|
| `/api/racks/?cooling_capability=liquid` | Racks with this cooling. `none` for those without |
| `/api/racks/?cooling_free_w_gte=5000` | Racks that can take 5 kW more |
| `/api/devices/?cooling_method=liquid` | Devices with this cooling, also from the type |
| `/api/devices/?cooling_mismatch=1` | Devices their rack doesn't take |
| `/api/devices/?cooling_unconnected=1` | Liquid-cooled devices without a connected intake |

- Watts are whole numbers. `max_flow_lpm` is a decimal in text.
- On a rack, `cooling` has `available_w`, `heat_allocated_w`, `heat_maximum_w`, `supply` (`budget`, `feed` or `null`) and `mismatched`. `cooling_free_w` is what is left.
- On a feed, `capacity.basis` is `intakes` when devices name the feed, and else `rack`.
- `upstream_hidden: true` means that something feeds the intake that you may not view.
