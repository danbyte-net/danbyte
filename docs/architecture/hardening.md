---
icon: lucide/shield-plus
---

# Hardening: how it works

What [protects the server](../getting-started/hardening.md), and why it is made so. For developers of Danbyte.

## TLS

The site has Mozilla's *intermediate* settings: TLS 1.2 and 1.3, and on 1.2 only suites with forward secrecy and AEAD. They are written in the site and not left to the distribution's `nginx.conf`, which may allow more.

They hold for the whole server block. When another site on the same nginx is the default for port 443, a client that sends no name gets that one's settings.

## Limits on signing in

Django counts failures for each account and client. But every try costs a web worker a password hash, and a flood that changes the name each time never reaches the limit of an account. So nginx also limits by address.

| Where | Limit |
|---|---|
| Sign-in, second factor, password reset and set-password, together | 1 a second, 5 at once |
| `/api/csp-report/`, which needs no sign-in | 2 a second, 20 at once, 16 KB |

Single sign-on is left out, because a redirect from an identity provider must never fail here. The Docker image has none, because what address nginx sees there depends on how the ports are published.

## Two script policies

The browser enforces both, so a script must pass each.

| From | On | Covers |
|---|---|---|
| The Node server | Each HTML page | Scripts and workers, with a nonce |
| nginx | Every answer | All else: maps, styles, frames |

- Each page has a nonce of 128 random bits on the scripts that Danbyte puts there. `'strict-dynamic'` trusts what those load, so no list of files is needed. A script that somebody gets into a page has no nonce and doesn't run.
- `'self' 'unsafe-inline'` are for browsers that know neither. The others ignore them.
- `'wasm-unsafe-eval'` lets WebAssembly compile and allows no `eval()`. It is needed for compressed 3D models, for **Simplify** and for STEP and IGES files.
- Styles keep `'unsafe-inline'`, because charts write their own. A style can't run code.
- A page is sent with `Cache-Control: private, no-cache`, so that no cache gives one visitor's nonce to another.
- Vite's development server has none by default. It puts in scripts without a nonce.

## systemd

`scripts/unit-hardening.sh` links a file from `services/hardening/` to each unit, and writes the paths from `.env`. It first starts a trial unit with the same rules. A file that this systemd refuses is replaced by `base.conf`, and if that is refused too, the unit gets none, with a warning in the log.

| File | Units | What |
|---|---|---|
| `base.conf` | Automatic upgrade, certificate renewal | `NoNewPrivileges`, `LockPersonality`, `RestrictRealtime`, `RestrictSUIDSGID`, native system calls, `UMask=0027` |
| `service.conf` | Web, WebSocket, frontend, docs, fast lane, scheduler, backups, prune | The same, and read-only files, own `/tmp`, four address families, `@system-service` calls |
| `workers.conf` | Workers | The base, the address families, and a wider list of calls |

**Why the workers get less.** Scripts and the DWG converter run in bubblewrap, which makes its own namespaces, so `RestrictNamespaces` would stop it. The lines for files would put the worker in a user namespace of systemd's. On Ubuntu 24.04 and later, AppArmor then holds it to a profile where bubblewrap can't start. Scripts would lose their sandbox to give
the worker one.

### What a user unit can do

The units are `systemctl --user` units, which have no capabilities.

| Lines | Work |
|---|---|
| System calls, address families, privileges, umask | Everywhere, on systemd 249 to 259 |
| Files, `/tmp`, kernel settings | Only where a user namespace may mount, such as Debian 13. On Ubuntu 24.04 and later systemd skips them **without saying so** |
| `PrivateDevices`, `ProtectClock`, `CapabilityBoundingSet` and others that drop capabilities | The unit doesn't start on Ubuntu 26.04. Not used |
| `ProtectProc`, `ProtectControlGroups` | Do nothing in a user unit, and only improve the score. Not used |

`systemd-analyze security` counts the skipped lines too, so its score is too good. On Ubuntu 26.04 it goes from 9.8 to 5.9 for the web unit, and to 7.5 for the workers.

Real system units with `User=danbyte` would make the file rules work everywhere. That isn't done yet.

### What each unit needs

| Unit | Writes | Connects to |
|---|---|---|
| `danbyte-web` | Media, plugins, upgrade files, certificates, logs | PostgreSQL, Redis, mail, LDAP, HTTPS, the user's bus for restarts |
| `danbyte-ws` | Logs | PostgreSQL, Redis, devices over SSH |
| `danbyte-frontend-prod` | `node_modules/.vite-temp` | Web |
| `danbyte-docs` | `site/`, `.cache/` | – |
| `danbyte-workers` | Media, backups, plugins, logs | All that checks and syncs reach |
| `danbyte-fastlane` | Logs | Ping, TCP, HTTP |
| `danbyte-scheduler` | Media, backups, logs | PostgreSQL, Redis, the systems it syncs |
| `danbyte-backups`, `danbyte-prune` | Media, backups, logs, old upgrade files | PostgreSQL, Redis |
| `danbyte-auto-upgrade` | The application's directory | GitHub, the user's bus |
| `danbyte-acme-renew` | The directory for certificates | The ACME server |

An upgrade keeps a copy of the old rules, and a rollback puts them back.

## Redis

The installer doesn't set a password by itself, because the distribution's Redis may be used by other software. Scripts in the sandbox reach neither its port nor a socket.

## Going out {#outbound}

What a user types as an address is checked in `core/ssrf.py`, or a tenant could read internal services through a webhook.

- The name is looked up, and all its addresses must be public. Refused are private, shared (`100.64.0.0/10`), link-local with the metadata of clouds, documentation, test and multicast ranges, and every IPv6 form with one of them inside: mapped, translated, NAT64, 6to4 and Teredo.
- The connection goes to the address that was checked. A second lookup could give another one (DNS rebinding). The name is kept for TLS and `Host`.
- Redirects aren't followed.
- What an administrator of the installation sets is trusted: mail, LDAP, sign-in, and certificate authorities. A sign-in provider at an internal address is written to the log.
- Allowing `64:ff9b::/96` doesn't allow the internal IPv4 addresses inside it.

Checks are the exception, since watching internal hosts is what they are for. The metadata address `169.254.0.0/16` is refused everywhere. `DANBYTE_CHECK_BLOCK_INTERNAL` closes the rest for the server, and an Outpost stays open.

## Stored passwords {#stored-secrets}

`EncryptedJSONField` encrypts with the first key of `MONITORING_SECRET_KEY` and tries all when reading. It is a key of its own, so that a leaked `DJANGO_SECRET_KEY` opens nothing and changing one doesn't touch the other. It covers the logins of every connection, tokens of engines, notification channels, single sign-on, mail, LDAP, the local secret store and backups.

When the address, the port or the check of the certificate of a connection changes, its secret must be typed again. Whoever may edit a connection could otherwise have it sent to their own server. Secrets that only sign aren't sent, so they stay.

## What a browser keeps {#browser-storage}

People share computers, and one person works in several tenants. So names and texts of records must not wait in the browser for whoever comes next. `frontend/src/lib/kept-here.ts` sees to that:

| Kept | How |
|---|---|
| Recent searches, the topology map and its role order, what is hidden or folded on a map, the user name for a terminal, the project on a report, the dashboard's layout | In `localStorage`, under a key that ends with the person and the tenant. It is there again after signing out and in |
| The change set somebody works in, drafts of forms and blueprints | In `sessionStorage`. Gone when they sign out, switch tenant, or somebody else signs in |
| Widths, theme, sort, open panels | In `localStorage`, for everybody at that browser. They hold no names |

Use `readKept` and `writeKept` for anything new that has a name or a text in it. This doesn't hide it from somebody who opens the browser's own tools on the same account of the computer.

A tab keeps to the tenant it was loaded in. When another tab switches, this one still shows the old data, and must not keep it under the new tenant.

Before 0.22 the first group was one for everybody. Nothing in it said whose it was, so it is dropped, except the topology map (`components/topology/old-map.ts`). That one holds the ids of its devices: it goes to the first person who opens the map and may view all of them. Somebody who may view only some gets the places of those and the look of the diagram, without zones and notes.

## The converter for DWG {#cad}

It reads files that many can upload. So it runs in bubblewrap, as `nobody`, without network, capabilities or unix sockets, and sees only itself, the drawing and one folder to write in. There are limits for 5 minutes, memory and 256 MB of output. An own converter also sees the system's folders and its own, read-only. If it is in Danbyte's folder, it is refused. The path comes only from the environment. The reader of DXF is Python in a process of its own.

## Headers {#headers}

nginx sends them, so that they are on every answer, also when Django is down. Django sends its own for paths without nginx in front, and nginx takes those away, or a browser gets two.

- Other sites can't frame Danbyte. The report of a topology draws maps in a hidden frame of its own origin, so `DENY` would stop it.
- There is no `preload` for HSTS. That is for the owner of the domain to decide, and hard to undo.
- Answers of `/api/` for a signed-in user have `no-store`, so nothing stays on a shared computer or in a proxy.
- `/api/csp-report/` needs no sign-in, because the browser sends no cookie with it. It only writes to the log.
