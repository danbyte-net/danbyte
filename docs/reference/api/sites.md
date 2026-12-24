---
icon: lucide/building-2
---

# Sites and places API

The endpoints behind [sites](../../models/site.md), [regions and locations](../../features/regions-locations.md), [rooms](../../dcim/rooms.md), [deliveries](../../features/deliveries.md),
[contacts](../../features/contacts.md) and [users' pages](../../features/people-pages.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

## Sites

| Call | What it does |
|---|---|
| `/api/sites/` | `code` is the short name. `address` and `location` are the same field |
| `GET /api/sites/<id>/capacity/` | The racks added up: `floor_plans`, `unplaced` and `totals` |
| `GET /api/sites/<id>/equipment/` | `arriving`, `ready` and `installed`. `?ready=` names the statuses that count as not installed |
| `POST /api/sites/<id>/equipment/add/` | `name` with a range, `device_type_id`, `status_id`, `expected_on`, `order_ref`, `rack_id`, `position`. `dry_run` only checks |
| `POST /api/sites/<id>/equipment/receive/` | `rows` (`id`, `kind`, `serial_number`, `asset_tag`), `status_id`, `part_status_id` |
| `POST /api/sites/<id>/equipment/install/` | `rows` (`id`, `rack_id`, `position`, `face`), `status_id` |

Receiving and installing take at most 500 rows. All are saved or none, and a refused call answers 400 with the errors by row in `rows`.

### Overview {#overview}

`GET /api/sites/overview/` answers all sites at once. `site` and `region` limit it. `risk` has the `level` and the `reasons`. A number is `null` when you may not view what it counts.

## Locations {#locations}

| Call | What it does |
|---|---|
| `/api/regions/`, `/api/locations/`, `/api/location-types/` | `/api/locations/?location_type=<id>` or `none` |
| `GET /api/locations/<id>/plan/` | Its part of a floor plan |

## Rooms {#rooms}

| Call | What it does |
|---|---|
| `/api/rooms/` | Filters `site`, `location` (with `include_descendants=1`), `status`, `tag` |
| `GET /api/rooms/<id>/plan/` | Its part of a floor plan. `area` picks one of several, and `margin` adds 0 to 50 cells |
| `GET`, `POST /api/rooms/<id>/images/` | Photos |

With `room_id` alone, a device gets the room's location too. A room in another location answers 400.

## Deliveries {#deliveries}

| Call | What it does |
|---|---|
| `GET /api/deliveries/` | Filters `state`, `open`, `site`, `device`, `part`, `responsible` |
| `POST /api/deliveries/send/` | `destination_id`, `devices`, `parts`, `status_id` or `keep_status`, `expected_on`, `carrier`, `tracking`, `note`, `tell_user_ids`, `tell_group_ids` |
| `POST /api/deliveries/<id>/send/` | Sends one that was saved with `prepare` |
| `POST /api/deliveries/<id>/confirm/` | `rows` (`id`, `kind`, `outcome`, `serial_number`, `asset_tag`, `note`), `status_id`, `part_status_id` |
| `POST /api/deliveries/<id>/cancel/`, `decline/` | `reason` |
| `GET /api/deliveries/<id>/activity/` | What happened |
| `GET /api/deliveries/destinations/`, `recipients/` | Where you may send, and who can be told |
| `GET`, `PUT /api/deliveries/contacts/<site id>/` | Who is always told at a site |

- `dry_run: true` answers what would happen, also what is in the way of each row (`blocked`). A send that isn't possible answers 400 with the same body.
- `outcome` is `delivered`, `missing` or `damaged`.
- `supplier` in place of a site records something that comes from outside.

## Contacts {#contacts}

| Call | What it does |
|---|---|
| `/api/contacts/`, `/api/contact-groups/`, `/api/contact-roles/` | Contacts |
| `POST /api/contact-assignments/` | `{"contact_id" or "user_id", "object_type": "api.site", "object_id", "priority"}` |

- `open_now` is `null` when the contact has no working hours.
- `name` and `email` of a contact that is a user can't be changed here. It answers 400.

## Users' pages {#people}

| Call | What it does |
|---|---|
| `GET /api/people/<id>/page/` | The page. The id can be `@username`. 404 for someone you don't see |
| `GET /api/people/<id>/access/` | Administrators only |
| `GET`, `PUT /api/me/working-hours/` | Your own hours. A night is two days: `"0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]]` |
