---
icon: lucide/key-round
---

# Logins and terminal API

The endpoints behind [Connect to a device](../../features/device-access.md) and its logins. Every field with its type is
in the [OpenAPI reference](../api.md) on your own Danbyte. This page has the rules and limits that one can't say.

In the API a login is a *credential*. A password or key is write-only: no list or detail ever has it.

## Logins for everyone

| Call | What it does |
|---|---|
| `/api/monitoring/device-credentials/` | Logins of one device or VM |
| `/api/monitoring/shared-credentials/` | Shared logins. With `?device=<id>`, those for one device, with the reasons in `why` |
| `POST /api/monitoring/shared-credentials/preview/` | How many hosts a rule covers |
| `GET /api/monitoring/shared-credentials/<id>/used-on/` | The hosts. `search`, `kind`, `site`, `role`, `by=hand` or `by=rule`, `page`, `page_size` |
| `GET /api/monitoring/shared-credentials/<id>/who/` | Who may use it. For administrators |
| `POST /api/monitoring/shared-credentials/<id>/hosts/` | Adds hosts: `device_ids`, `virtual_machine_ids`. With `remove`, takes them away |

- When you write `device_ids` or `virtual_machine_ids` on the login itself, that is the whole list. Hosts you can't see
  stay in it.
- `secret_path` is only read for a login you keep yourself. Only an administrator of all tenants may set it.
- Showing a secret needs *reveal*, and a user who [proves who they are](../../access/prove-its-you.md) or a token that
  may read stored secrets.

## Your own logins {#my-logins}

Only for a signed-in browser. An API token gets a 403.

| Call | What it does |
|---|---|
| `GET /api/me/logins/`, `POST /api/me/logins/` | Your logins in this tenant, and the rules |
| `PATCH /api/me/logins/<id>/`, `DELETE /api/me/logins/<id>/` | Changes or deletes one |
| `GET /api/me/logins/here/?device=<id>` | What is offered on this host. `PUT` with `login` picks one, `DELETE` takes that away. `virtual_machine` works too |
| `POST /api/me/logins/<id>/show/` | Shows it, where that is allowed |
| `GET /api/people/<id>/logins/`, `DELETE /api/people/<id>/logins/<login>/` | For administrators: name, kind and last use, and deleting |

You can have 50 logins.

## SSH host keys {#ssh-host-keys}

`/api/monitoring/ssh-host-keys/` lists, adds and deletes.

- To add one, send `public_key_line` with a `device`, `virtual_machine` or `ip_address`. The answer is 201 for a new key
  and 200 for one that was there.
- A private key or a certificate is a 400.
- A key can't be changed: `PUT` and `PATCH` are a 405. Delete it and add it again.
- `POST /api/monitoring/ssh-host-keys/<id>/accept-observed/` accepts one.
- `accepted_here` and `accepted_for` say where it counts.
- Filters: `device`, `virtual_machine`, `origin` (`observed`, `uploaded`, `both`) and `key_type`.
- `GET /api/monitoring/checks/?sign_in=waiting` lists SSH checks that wait for an accepted key.

## Terminal {#terminal}

| Call | What it does |
|---|---|
| `GET /api/monitoring/terminal-logins/?device=<id>` | The logins you may use there. For a signed-in browser only |
| `GET /api/devices/<id>/addresses/`, `GET /api/virtual-machines/<id>/addresses/` | Where it can be reached: `addresses`, the usual one first, and the `nat_rules` that lead to it |
| `GET /api/terminal-sessions/` | Open terminals. `user=<id>` gives those of one user |
| `POST /api/terminal-sessions/<ref>/end/` | Closes one, with a `reason` |

Both of the last two answer 503 when the service `danbyte-ws` or Redis can't be reached. Open terminals go on.

`GET /api/monitoring/connect-protocols/?enabled=1&virtual_machine=<id>` lists the Connect buttons of a VM.
