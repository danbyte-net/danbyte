---
icon: lucide/download
---

# Installer options

The options of `install.sh`, used in the [installation](../getting-started/installation.md) and when you run it again. After `bash -s --` they are passed on:

```bash
curl -fsSL https://danbyte.net/install.sh | bash -s -- --host danbyte.example.com --no-nginx -y
```

## Options

| Option | What it does | Default |
|---|---|---|
| `--host <name>` | The name or address of the server. Goes into `ALLOWED_HOSTS`, nginx, the certificate and the admin's mail address | – |
| `--service-home <path>` | Where it is installed. Danbyte is in `<path>/danbyte`. Found by itself on a second run | `/opt/danbyte` |
| `--no-nginx` | Leaves out nginx and TLS, for your own proxy. Sets `DANBYTE_HTTPS=False` | nginx is on |
| `--redis-password` | Gives Redis a random password. Only on a new installation, and not when `redis.conf` has one. See [Redis](../getting-started/hardening.md#redis-authentication) | off |
| `--without-bubblewrap` | Doesn't install `bubblewrap`. DWG files are then refused, and scripts run with less separation | installs it |
| `--unattended`, `-y` | Asks nothing | asks |

On a server that has Danbyte already:

| Option | What it does |
|---|---|
| `--force` | Upgrades over a git checkout, or past a lock that nothing holds. Never goes to an older release |
| `--skip-backup` | Takes no backup before the upgrade |
| `--host-only` | Only the steps that need root: logrotate, nginx, TLS and the certificate unit |
| `--adopt` | Replaces an nginx site that you have edited, and keeps a copy. Without it the new one is put beside it as `danbyte.conf.new` |

`--with-script-sandbox` is accepted and does nothing.

## Variables

Set them before the command, instead of options.

| Variable | What it is | Default |
|---|---|---|
| `DANBYTE_HOST` | As `--host` | – |
| `SERVICE_USER` | The account Danbyte runs as | `danbyte` |
| `SERVICE_HOME` | As `--service-home` | `/opt/danbyte` |
| `DANBYTE_LOG_DIR` | Where the logs are | `/var/log/danbyte` |
| `DANBYTE_VERSION` | The release to download. Only with the one-line command | the latest |

## What it does

1. Installs PostgreSQL, Redis, nginx and bubblewrap from the distribution. It waits up to 15 minutes when the server is installing its own updates.
2. Makes the account `danbyte`. Nothing in Danbyte runs as root.
3. Puts the application in place, with its own Python.
4. Makes the keys and passwords and writes `.env` with mode `600`.
5. Makes the database and the user `admin`.
6. Starts the services, and sets up nginx with a self-signed certificate.
7. Shows the admin password.

On a second run it upgrades instead of steps 3 to 6, with the release's own upgrade. It keeps `.env`.

!!! warning "Unpack the bundle as root"
    What runs as root comes from the unpacked bundle and never from the application's directory, because the account `danbyte` can write there.

## Where things are

| Path | What |
|---|---|
| `/opt/danbyte/danbyte` | The application and `.env` |
| `/var/log/danbyte` | Logs |
| `/usr/local/libexec/danbyte/` | The part that installs certificates as root |
| `/etc/nginx/sites-available/danbyte.conf` | The nginx site |

An installation uses the PostgreSQL and Redis of the distribution, never containers. To use your own database server, set `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `DB_PASSWORD` in
`.env` and run `manage.py migrate`.
