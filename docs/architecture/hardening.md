---
icon: lucide/shield-plus
---

# Hardening: how it works

What [protects the server](../getting-started/hardening.md), and why it is made so. For developers of Danbyte.

## TLS

The site has Mozilla's *intermediate* settings: TLS 1.2 and 1.3, and on 1.2 only suites with forward secrecy and AEAD. They are written in the site and not left to the distribution's `nginx.conf`, which may allow more.

They hold for the whole server block. When another site on the same nginx is the default for port 443, a client that sends no name gets that one's settings.

## danbyte-harden {#danbyte-harden}

`scripts/danbyte-harden` sets up [the firewall and fail2ban](../getting-started/hardening.md#firewall). It is Python with the standard library only, because it reads addresses from people and must run before Danbyte's own Python is there.

### Who runs what

If somebody breaks into the web part, opening the firewall is what they do next. So the app can't.

- Only a copy that root owns runs as root: `/usr/local/libexec/danbyte/danbyte-harden`. `scripts/host-sync.sh` puts it there from the bundle.
- The command is `sudo danbyte-harden` and not `sudo danbyte harden`. `/usr/local/bin/danbyte` is a link into the app's directory, so with `sudo` root would run a file that the account `danbyte` can change. `danbyte harden`, without `sudo` before it, starts the root copy with `sudo` itself. It refuses when somebody else than root can change that copy.
- From the app's directory it takes one thing: `deploy/harden/ports.json`, on `update`. It follows no link, accepts only the known fields, shows a person what changes, and writes the list again itself.
- No command goes through a shell.

| File | Who reads it | What |
|---|---|---|
| `/etc/danbyte/harden.json` | All | The answers. The server is hardened when it is there |
| `/var/lib/danbyte-harden/state.json` | All | What is on, the open ports, who is blocked. A root timer writes it every hour. The app only reads it |
| `/var/lib/danbyte-harden/origin.json` | Root | How the server was before, for `undo` |
| `/var/lib/danbyte-harden/before/` | Root | Copies for the way back, until `keep` |

**Settings → Network → Server protection** shows these files to superusers (`core/server_protection.py`). It takes only the fields that it knows, and leaves out what has another shape. It has no button, because the app must not be able to open the firewall. An Outpost counts as quiet since the hardening when its last contact was after it, and Danbyte can't reach it now.

### The way back

The files that change are copied, and a timer is started, before anything changes. If the timer doesn't start, nothing is changed.

The timer is a real unit that is enabled, not one from `systemd-run`, because that one is gone after a restart. It counts from its own start (`OnActiveSec`), so a wrong clock doesn't matter and a restart begins the 5 minutes again. If putting back fails, systemd tries again every 20 seconds.

A step that fails, Ctrl+C, or an SSH session that drops puts all back at once. The timer is for the rest, such as `kill -9`.

`keep` in the same SSH session proves nothing, so it asks again there. With `-y` there is nobody to run it: the way back is on while it works, and off after Danbyte and SSH answered.

`undo` can come months later. It doesn't use the copies, but takes away its own things: rules with the comment `danbyte`, and files with its first line.

### fail2ban

- **A log of its own.** nginx writes `/var/log/nginx/danbyte-watch.log` with the address, the time, a word and the status, and nothing that the visitor typed. So nobody can get another address blocked with a trick in a name. The usual log has the path as it was sent, so `/api/auth/%6cogin/` would not be seen, and its format may be another on some servers.
- **Not the app's log,** for the same reason.
- **401 and 403 aren't counted.** An open tab with an old session makes many of them.
- **10 tries.** An office can share one address. The app's own limit for each account is stricter and comes first.
- **Not the whole list is spared,** only this server, the proxy and the address of the SSH session. A PC on the network that guesses passwords must be blocked.
- **Blocks are in fail2ban's own nftables table,** before `ufw`. That one lets open connections go on, and this cuts them.
- **Behind a proxy** the firewall only sees the proxy. nginx then refuses the address. The jails for Danbyte are off when nginx trusts another proxy than the one you gave.
- **`dbpurgeage` is 8 days,** because fail2ban forgets after a day by default, and a block of a week would be gone after a restart.
- **OpenSSH 9.8** and later log as `sshd-session`. The jail reads both names from the journal. Debian 12 and 13 have no `auth.log`.

### Room for connections

With a firewall, the kernel remembers each connection, and a ping without an answer for 30 seconds. How many fit depends on the memory: a server with less than 1 GB has room for a few thousand, and a sweep of 8,000 addresses fills that. New connections then fail, and checks go down that are up. So `net.netfilter.nf_conntrack_max` is raised to 262144 where it is lower. `/etc/modules-load.d/danbyte-harden.conf` loads the module early, because otherwise the setting doesn't exist yet when the server starts.

### What it leaves as it is

- An SSH setting that is stricter already.
- Sign-in as root with a password, when that is how you are signed in and root has no key.
- A strict return path check. Else it is loose (2), because strict breaks a server with two networks.
- Security updates with settings of your own. On Debian its own settings take only the security archive.

There is no auditd, no AppArmor profile, no CIS profile and no rule for outgoing traffic. Checks, SNMP and discovery must reach everything, and the others break more than they help here.

### A new port

`deploy/harden/ports.json` is the one list of what Danbyte needs open. `core/tests_harden.py` fails when nginx or a unit listens on the network and isn't in it. Give a new port the release in `since`: the after-upgrade step takes its id from the newest one.

| How the server is upgraded | What happens |
|---|---|
| Installer, or `--host-only` | The new rules go in by themselves, with the lists that are there. What you turned off by hand stays off |
| From the application | It has no root. The port stays closed, and an after-upgrade step gives the command `sudo danbyte-harden update` |

### On an Outpost {#outpost}

It is the same script, with `--outpost`. The web parts drop out: no list for Danbyte, no proxy, no nginx, no jails for sign-in. `harden.json` has `"kind": "outpost"`, so later commands know it without the option. It refuses on a server where Danbyte itself runs.

| Address | Gives |
|---|---|
| `/api/outpost/install.sh?harden=1` | The installer, with the script inside |
| `/api/outpost/harden.sh` | Only the hardening, for an Outpost that is there already or that Danbyte reaches over SSH |

- **How it gets there.** The script is inside the one that root runs already, so it comes in the same answer over the same TLS connection. There is no second download that needs a check. Root writes it to a new directory in `/run` that only root can open, and never to `/opt/danbyte-outpost`, which belongs to the service account. The lines that run it come last, so half a download runs nothing.
- **Without the tick** the installer is the same as before, to the byte. It ignores options that it doesn't know, so `--harden` without `?harden=1` does nothing. The page always writes both.
- **It asks first,** before anything is installed, and hardens after the Outpost runs. With `-y`, a missing answer stops it before any change.
- **Over SSH** the address of Danbyte comes from the route to the host (`outpost_ssh.own_address`). fail2ban never blocks it. Sign-in as root with a password stays, because Danbyte may use it. Without a service and without `--danbyte`, it asks for the address.
- **`net.ipv4.ping_group_range`** isn't touched. `status` has a check that the Outpost runs, and not as root.
- **A port for an Outpost** goes in `OUTPOST_PORTS` in the script. There is none today.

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
| Recent searches, the topology map and its role order, what is hidden or folded on a map, the user name and address for a terminal, the project on a report, the dashboard's layout | In `localStorage`, under a key that ends with the person and the tenant. It is there again after signing out and in |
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
