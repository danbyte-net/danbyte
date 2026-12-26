---
icon: lucide/layers-3
---

# Device profiles API

The endpoints behind [device profiles](../../features/device-profiles.md). Every field with its type is in the
[OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

| Call | What it does |
|---|---|
| `/api/device-profiles/` | `usable_at=<site>` gives those a site can use. `effective` on one profile has all it gives, with its parents |
| `POST /api/device-profiles/<id>/preview/` | What it would do to a `device_id` or `virtual_machine_id`: `create`, `change`, `present`, `skip` and `missing_permissions` |
| `/api/device-profile-assignments/` | `POST` gives one, `DELETE` takes it away and says what was `removed`, `kept` or `moved` |
| `POST /api/device-profile-assignments/set/` | Makes the profiles of one object exactly `profile_ids`, in that order |
| `POST /api/device-profile-assignments/<id>/reapply/` | Puts back what was removed |
| `POST /api/device-profile-assignments/bulk/` | `profile_id`, `action` (`assign` or `unassign`) and ids |

- `bulk/` answers at once for up to 25 objects, with an `outcome` for each. More run as a job (202 with `job_id`), which
  looks at the permissions again.
- Deleting a profile that is in use, or has children, is a 409.
- A missing permission is a 403 that names it.
- Writing `application_group_ids` replaces the whole list.

```sh
curl -X POST https://danbyte.example.com/api/device-profile-assignments/ \
  -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"profile_id": "…", "device_id": "…"}'
```
