---
icon: lucide/server
---

# Devices API

The endpoints behind [devices](../../dcim/devices.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

| Call | What it does |
|---|---|
| `GET /api/devices/<id>/` | One device, with the number of things on each tab |
| `POST /api/devices/bulk-create/` | One device for each number of a range in `name`, at most 128, with `application_group_ids` and `profile_ids`. All or none |
| `POST /api/devices/bulk-delete/` | Deletes several |
| `GET /api/devices/<id>/port-utilization/` | Connected, reserved and free ports of one device |
| `GET /api/devices/port-utilization/` | The same for many, `?ids=` with at most 100. Without it, for all |
| `GET /api/port-utilization/` | The list under **DCIM → Ports → Port utilization**, in pages |
| `GET /api/devices/face-ports/?ids=` | The marked ports of several devices. `drift=1` adds what SNMP reports differently |
| `GET`, `POST /api/devices/<id>/locate/` | The beacon. `{"on": true, "minutes": 30}`, 1–480 minutes, or `{"on": false}` |
| `GET`, `POST`, `DELETE /api/devices/<id>/model/` | The 3D model |
| `GET`, `PUT /api/devices/<id>/model-ports/` | The ports on the model. `null` uses the type's |
| `GET`, `PUT /api/deployment/device-fields/` | Which fields the form shows |

## Rules

- Writes use `*_id` fields, such as `device_type_id` and `site_id`.
- `os_updated_on` is the day of the newest [update](../../features/windows-updates.md) on the device, and
  `?os_updated_older_than=60` lists those with an older one. Virtual machines have both too.
- `POST /api/devices/` refuses a name with a range. Use `bulk-create/`.
- A failed `bulk-create/` answers 400 with `failed`, a list of names and their errors.
- Bulk calls exist for each component, such as `POST /api/interfaces/bulk-update/` with `{"ids", "fields"}`. See
  [Bulk calls](../api.md#bulk-calls).
- A value left out of `width_mm`, `height_mm`, `depth_mm`, `airflow` or `cooling_method` is taken from the device type. The one in use is in
  `effective_width_mm`, `effective_airflow` and so on.
- `local_context_data` is a JSON object or `null`.
- `prtg_sync` is `inherit`, `always` or `never`. `prtg_host` is the address PRTG polls instead of the primary one.
- `lifecycle_next` is the first end date of the device, with its `source`.
- In the list, `f_expected_on=due,late` finds equipment on order, and `arrival` tells which it is.
- `locate` is also in the device's own answer. Turning the beacon on or off doesn't change `updated_at`.

```bash
curl -X POST https://danbyte.example/api/devices/bulk-create/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "sw-[1-10]", "device_type_id": "…", "site_id": "…"}'
```
