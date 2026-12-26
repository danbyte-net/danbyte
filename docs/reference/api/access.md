---
icon: lucide/shield
---

# Users and permissions API

The endpoints behind [users](../../features/sign-in.md) and [permissions](../../features/permissions.md). Every field with its type is in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules that one can't say.

Changing users, groups and permissions needs an administrator without a limit to tenants.

| Call | What it does |
|---|---|
| `POST /api/users/bulk-update/` | `{ids, fields: {is_active}}` |
| `POST /api/users/bulk-delete/`, `POST /api/groups/bulk-delete/`, `POST /api/object-permissions/bulk-delete/` | `{ids, dry_run}`. Names what is kept, and why |
| `POST /api/object-permissions/bulk-update/` | `{ids, fields}` with `enabled` and `description` |
| `GET /api/groups/start-dashboards/?group=<id>` | The starting dashboard of a group, and those to choose from. Set it with `start_dashboard` on the group |
| `GET`, `POST /api/rbac/site-access/` | [Local IT per site](../../access/local-it.md). `POST` takes `sites` (ids or `"all"`), `see` (`all` or `own`), `head_office`, `directory`. `preview: true` changes nothing |
| `GET`, `POST /api/rbac/site-access/directory/` | Groups from a directory: `source`, `group_id`, `value` |
| `GET`, `POST /api/auth/prove/` | [Confirm it's you](../../access/prove-its-you.md), with `password` or `code`. Only from a browser |
| `GET`, `PUT /api/deployment/prove/` | How often it asks: `ask` is `always`, `secrets` or `off`, and `minutes` |
| `GET`, `PUT /api/working-site/` | The [working site](../../access/working-site.md) of a browser session: `{"site": "<id>"}` or `{"home": "<id>"}`, `null` for all |

- `can_make_superusers` on a user or group, and `server_locked` on a directory or provider, say what is guarded. Changing it without [the right](../../features/permissions.md#grant-superuser) is a 400 on the field.
- A weak password is a 400 with the reasons under `password`.
- `403` with the code `proof_required` means that somebody must confirm it in a browser. `token_no_secrets` means that the token may not read stored passwords.
- Something you may not see answers 404, not 403.

## People {#people}

| Call | What it does |
|---|---|
| `GET /api/people/` | People who can work in the tenant, for lists to pick from |
| `GET /api/people/<id>/page/` | A person's page. `<id>` can be `@username` |
| `GET /api/people/<id>/access/` | The Access tab, for administrators |
| `POST`, `DELETE`, `PATCH /api/me/avatar/` | Your picture (`file`) and color (`{"color": "teal"}`) |
| `GET`, `PUT /api/me/working-hours/` | `hours` and `tz`. A night is two days: `"0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]]` |

Somebody whose name you may not see reads `{"hidden": true, "name": "Another user"}`, without an id.

## Local catalogs {#local-catalogs}

| Call | What it does |
|---|---|
| `POST /api/<catalog>/<id>/assign-site/` | `{"site_id"}` makes it local. 400 with `used_elsewhere` while others use it |
| `POST /api/<catalog>/<id>/promote/` | Makes it global |
| `GET /api/<catalog>/<id>/used-elsewhere/?site=<id>` | Who uses it |
| `POST /api/<catalog>/<id>/copy/` | `{"site_id", "name"}` makes a local copy |
| `GET /api/<catalog>/?usable_at=<site id>` | What a site can use |

A row that names an entry of another site from before the rule has `local_elsewhere` with the entry's name and site.

## Passwords {#passwords}

These are for the sign-in page. They need a browser session and its CSRF token, and refuse API tokens.

| Call | What it does |
|---|---|
| `POST /api/auth/password/change/` | `current_password`, `new_password`. Answers `sessions_ended` |
| `POST /api/auth/password-reset/` | `identifier`. Always the same answer. 404 when [it is off](../../features/sign-in.md#forgot-password-reset-by-email) |
| `POST /api/auth/password-reset/confirm/` | `uid`, `token`, `password` |

`GET /api/me/` has `password_source`: `local`, `ldap`, `sso` or `none`.
