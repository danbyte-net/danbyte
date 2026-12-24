---
icon: lucide/app-window
---

# Applications API

The endpoints behind [Applications](../../features/applications.md) and
[Application flows](../../features/application-flows.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

## Applications and installs

| Call | What it does |
|---|---|
| `/api/applications/` | `parent=none` gives the roots, `ancestor=<id>` all below one, `eol_product` those of one product |
| `/api/installed-software/` | `cycle=none` gives those without a cycle |
| `/api/application-groups/` | `members` is the whole ordered list: `application_id`, `version`, `include_children`. What you leave out is removed |
| `/api/application-group-assignments/` | `POST` assigns, `DELETE` takes away and says what happened: `removed`, `kept`, `moved` |
| `POST /api/application-group-assignments/set/` | Makes the groups of one host exactly `group_ids` |

- Deleting an application that is installed, or has children or flows, is a 409. So is deleting a group in use.
- `service_ids` sets all services of an install. `service_id` still works: it sets exactly that one, and `null` clears them
  all. Reading gives `services`, and in `service` the first of them. Send one of the two; both together are a 400 unless
  `service_id` is among `service_ids`.
- `license` must be an SPDX expression, else it is a 400.
- `observed_version` is what Discovery reads. It never changes `version`.

```sh
curl -X POST https://danbyte.example.com/api/installed-software/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"application_id": "…", "device_id": "…", "version": "16.4"}'
```

## Import files

| File | Matched by | Good to know |
|---|---|---|
| `application` | `slug` | `parent` by slug, `manufacturer` by name |
| `installedsoftware` | `application`, `device` or `virtual_machine`, and `version` | `group` by slug. `services` by name with `;` between them |
| `applicationgroup` | `slug` | Its applications aren't in the file |
| `applicationflow` | `application` and `name` | An address by address, a prefix by CIDR, a range by id. `source_any` and `destination_any` are `True` or `False` |

```csv
application,name,source_ip,source_any,destination_prefix,destination_any,protocol,ports
shop,web to db,10.1.0.10,False,10.2.0.0/24,False,tcp,5432
shop,ping,,True,,True,icmp,
```

## Flows {#flows}

`/api/application-flows/` filters with `application`, `ip`, `device`, `vm`, `prefix`, `range`, `protocol`, `direction`,
`status`, `service`, `requirement`, `generated` and `search`. `ip` also finds flows with a prefix or range that holds
the address, in the same VRF.

- Write one kind for each end: `source_ip_id`, `source_range_id`, `source_prefix_id` or `source_any`, and the same with
  `destination_`. Two kinds are a 400.
- An end you leave out stays as it is.
- An end you may not view has `"hidden": true` and the label *Hidden*.
- Changing the ends, name or application of a generated flow is a 400. `POST …/<id>/detach/` makes it ordinary,
  `POST …/<id>/follow/` drops your changes, and `DELETE` leaves the pair out.

## Requirements {#requirements}

| Call | What it does |
|---|---|
| `/api/application-flow-requirements/` | `source_kind` and `destination_kind` are `self`, `app`, `ip`, `range`, `prefix` or `any` |
| `POST …/preview/` | What it would make: `pairs`, `hosts`, `state`, `gaps`. Saves nothing |
| `POST …/<id>/resolve/` | Works it out again now |
| `GET …/<id>/gaps/` | The hosts without an address that fits. Those you may not view are only counted |
| `/api/application-flow-requirements/<id>/exclusions/` | The pairs left out |

`source_address` is `primary`, `service`, `role` or `all`. `pairing` is `all` or `same_site`. A large one answers with a
`job`.

```sh
curl -X POST https://danbyte.example.com/api/application-flow-requirements/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"application_id": "…", "name": "WMS to Broker",
       "source_kind": "self", "destination_kind": "app",
       "destination_application_id": "…", "pairing": "same_site",
       "protocol": "tcp", "ports": "5672"}'
```
