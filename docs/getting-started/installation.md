---
icon: lucide/rocket
---

# Installation

The quick install is a **single command** - that's the path most people want.
The other tabs cover building from source and a local dev checkout.

??? info "Requirements"
    - **Linux** - for the user-level systemd services (the app itself runs
      anywhere Django does).
    - **PostgreSQL 15+** (17 or 18 recommended) and **Redis**.
    - Everything else - Python 3.13, Node, all dependencies - is **bundled** with
      the quick installer, so a fresh box needs nothing else.
    - **Minimum:** 2 vCPU, 4 GB memory, 30 GB disk. That is enough for 5 people at
      once, 500 devices and 1,000 checks. For more, see [Sizing](sizing.md).

## Install

=== "Quick (recommended)"

    Every release ships a **self-contained bundle** - Python, Node, all
    dependencies and the prebuilt frontend baked in. On a fresh Ubuntu/Debian
    box, **one line** does everything:

    ```bash
    curl -fsSL https://danbyte.net/install.sh | bash -s -- --host danbyte.example.com
    ```

    The bootstrap script resolves the **latest** release automatically (so
    there's no version to fill in), downloads the offline bundle, **verifies its
    published SHA-256**, unpacks it, and runs the bundled installer - everything
    after `--` is passed straight through to it. Pin a specific version with
    `DANBYTE_VERSION`:

    ```bash
    curl -fsSL https://danbyte.net/install.sh | DANBYTE_VERSION=0.9.10 bash -s -- --host danbyte.example.com
    ```

    It creates the `danbyte` service user, installs to `/opt/danbyte`, generates
    all secrets, sets up the database, starts the services, writes logs to
    `/var/log/danbyte`, and puts nginx + TLS in front.

    When it finishes it prints the **admin password** - open
    `https://danbyte.example.com/`, sign in as `admin`, and change it under
    [**Preferences → Sign-in & keys → Password**](../reference/app-settings.md#prefs-password).

    ??? note "Manual bundle download (airgapped / offline)"
        Prefer to fetch the bundle yourself - e.g. to carry it onto an airgapped
        host? Download the release asset, verify it, and run its bundled
        installer. Replace `<version>` with the latest release number:

        ```bash
        base=https://github.com/danbyte-net/danbyte/releases/latest/download
        curl -fsSLO $base/danbyte-<version>-linux-x86_64.tar.gz
        curl -fsSLO $base/danbyte-<version>-linux-x86_64.tar.gz.sha256
        sha256sum -c danbyte-<version>-linux-x86_64.tar.gz.sha256
        sudo tar xzf danbyte-<version>-linux-x86_64.tar.gz    # as root, so root owns what it runs
        cd danbyte-<version>-linux-x86_64
        sudo ./install.sh --host danbyte.example.com
        ```

        The bundle needs **no** PyPI / npm / python.org access. Only the OS
        packages it builds on - `postgresql`, `redis-server`, `nginx` - come from
        your distro; on an airgapped host, point `apt` at a local mirror or
        pre-install them.

    ??? info "All installer options - flags, environment variables & what it does"

        The one-liner and the manual bundle run the **same** installer
        (`install.sh` inside the bundle). Everything after `--` in the one-liner
        is passed straight to it:

        ```bash
        curl -fsSL https://danbyte.net/install.sh | bash -s -- --host db.example.com --no-nginx -y
        #                                                 │  │  └──────────── passed to install.sh ─────────────┘
        #                                                 │  └─ end of bash options; the rest are the script's args
        #                                                 └─ run the piped script from stdin
        ```

        **Installer flags** (`install.sh`)

        | Flag | What it does | Default |
        |---|---|---|
        | `--host <name>` | Hostname/IP the server answers on. Sets `ALLOWED_HOSTS` (`<host>,127.0.0.1,localhost`), the nginx `server_name`, the TLS cert name, and the admin email (`admin@<host>`). | - (set it) |
        | `--host=<name>` | Same, `=` form. | - |
        | `--service-home <path>` | Install location (app lands in `<path>/danbyte`). On a re-run it **auto-detects** the existing install, so you rarely set this. | `/opt/danbyte` |
        | `--no-nginx` | Don't install/configure nginx or TLS - for running your own reverse proxy. Also sets `DANBYTE_HTTPS=False` so Secure cookies/HSTS don't break login without a TLS terminator. | nginx **on** |
        | `--force` | On a re-run: upgrade over a git checkout, or past an upgrade lock nothing holds any more. Never a downgrade. | off |
        | `--skip-backup` | On a re-run: no pre-upgrade backup. | off |
        | `--host-only` | On a host that runs Danbyte: only the root steps an upgrade ends with (logrotate, nginx + TLS, the certificate unit), from the bundle of the release that runs, with no upgrade stage. It changes no code, so a git checkout takes it too. | off |
        | `--adopt` | On a re-run or with `--host-only`: replace a Danbyte nginx site edited by hand with the new render, keeping a backup. Without it the new render lands beside the site as `danbyte.conf.new`. | off |
        | `--without-bubblewrap` | Don't install `bubblewrap`. By default the installer installs it and checks it works for the service user: DWG [floor-plan drawings](#dwg-converter) are converted only inside it, and sandboxed [scripts](../features/scripts.md#what-a-sandboxed-script-cannot-do) run in their own namespaces with it. Without it DWG is refused and scripts run under Landlock alone. On a re-run that adds bubblewrap, scripts stay on Landlock (`DANBYTE_SCRIPT_SANDBOX=landlock` goes into `.env`) unless `.env` already sets a script sandbox. `--with-script-sandbox` is still accepted and changes nothing. | installs |
        | `--redis-password` | Fresh installs only: give the distro's Redis a random password (`/etc/redis/danbyte-auth.conf`, included from `redis.conf`) and put it in `.env` as `REDIS_PASSWORD`. Refused on a host that already runs Danbyte, and when `redis.conf` already sets a password or ACL users. See [Hardening](hardening.md#redis-authentication). | off |
        | `--unattended`, `-y` | Skip interactive confirmation prompts (scripted / CI installs). | prompts on |

        **Environment variables** (set before the command; alternative to flags)

        | Variable | Same as / purpose | Default |
        |---|---|---|
        | `DANBYTE_HOST` | `--host` | - |
        | `SERVICE_USER` | OS account the app runs as | `danbyte` |
        | `SERVICE_HOME` | `--service-home` | `/opt/danbyte` |
        | `DANBYTE_LOG_DIR` | log directory | `/var/log/danbyte` |
        | `DANBYTE_VERSION` | **bootstrap only** - pin a specific release instead of the latest (put `DANBYTE_VERSION=0.9.10` right before `bash` in the one-liner) | latest |

        **What the installer does**, in order:

        1. Installs OS services from your distro - `postgresql`, `redis-server`, and (unless `--no-nginx`) `nginx`. On a host that just booted and is still installing its own updates, it waits up to 15 minutes for the package lock instead of failing.
        2. Creates the dedicated **`danbyte`** service user (rootless), home = the install path.
        3. Deploys the app to `<service-home>/danbyte` and builds the venv from the bundle's vendored CPython 3.13 + wheelhouse (no internet needed).
        4. **Generates secrets** with Python's CSPRNG and writes a `chmod 600`, service-user-owned `.env` - `DJANGO_SECRET_KEY` + `MONITORING_SECRET_KEY` (~400-bit), a 24-char DB password, and a 20-char admin password.
        5. Creates the PostgreSQL role + database, runs migrations, and bootstraps the `admin` superuser.
        6. Installs the systemd units (web, workers, websocket, docs, the scheduler and four timers), writes logs to `/var/log/danbyte`, and - unless `--no-nginx` - puts nginx + TLS in front, with the root unit that applies a certificate the app drops ([Settings → Network → Site certificate](../reference/app-settings.md#network-certificate)). That unit runs a root-owned copy of its script from `/usr/local/libexec/danbyte/`, never the one in the app directory, and answers in `/var/lib/danbyte-tls/`.
        7. Prints the generated **admin password** at the end.

        Run again on a box that already has Danbyte, the installer **upgrades**
        it with the release's own upgrade stage instead of steps 3-6 - see
        [Upgrading → Offline bundle](upgrading.md). Everything it runs as root
        comes from the unpacked bundle, never from the app directory the
        service account owns, and what it puts in that directory - the code,
        `.env` - the service account writes; unpack the bundle as root.

        !!! note "PostgreSQL and Redis are native, not containers"

            A production install uses the distro's `postgresql` and
            `redis-server` and creates the role and database with `psql`. The
            `docker-compose.yml` in the repo and the `danbyte-infra` unit that
            runs it are **development only** - they are never installed on a
            production host. If you already run PostgreSQL, the installer uses
            it: point `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` /
            `DB_PASSWORD` in `.env` at your server and re-run
            `manage.py migrate`.

            Installs made before this was fixed may have a stray
            `danbyte-infra` unit and an unused Postgres container. Remove them
            with:

            ```bash
            sudo -u danbyte systemctl --user disable --now danbyte-infra
            rm -f ~danbyte/.config/systemd/user/danbyte-infra.service
            ```

        7. Prints the generated **admin password** at the end.

        **Where things land**

        | Path | Contents |
        |---|---|
        | `<service-home>/danbyte` | the application + `.env` (`600`, owned by `danbyte`) |
        | `/var/log/danbyte` | service logs (`make logs` / `make logs-file`) |
        | systemd `--user`/system units | `danbyte-web`, `danbyte-workers`, `danbyte-ws`, `danbyte-scheduler`, four timers |

        **Re-running = upgrade.** Running the installer again (same or newer
        bundle) finds the existing install by the service user's home, **reuses
        the existing `.env`** (secrets and DB password are preserved), and just
        redeploys + migrates + restarts. It never regenerates secrets on an
        upgrade. (The in-app updater under [**Settings → Updates**](../reference/app-settings.md#updates) does the same
        thing from the UI.)

        **After first login:** change the admin password (**Preferences → Sign-in & keys → Password**) and
        remove `DJANGO_SUPERUSER_PASSWORD` from `.env`. The long machine keys
        (`DJANGO_SECRET_KEY`, `MONITORING_SECRET_KEY`, `DB_PASSWORD`) stay in
        `.env` permanently - don't just replace `MONITORING_SECRET_KEY` once
        credentials are stored or existing ciphertext becomes unreadable;
        [rotate it](../reference/settings.md#rotating-the-monitoring-key) instead.

=== "From source"

    A start-to-finish install on a fresh Ubuntu/Debian box.

    **1 · Packages + service user.** Danbyte runs rootless under a dedicated
    `danbyte` account whose home is `/opt/danbyte`:

    ```bash
    sudo apt update && sudo apt install -y postgresql redis-server git curl
    curl -LsSf https://astral.sh/uv/install.sh | sh          # Python 3.13 manager

    sudo adduser --disabled-password --gecos "Danbyte" --home /opt/danbyte danbyte
    sudo loginctl enable-linger danbyte                      # start at boot, no login
    sudo install -d -o danbyte -g danbyte -m 755 /var/log/danbyte
    ```

    **2 · Secrets - generated in your browser.**

    !!! tip "The blocks below are pre-filled with secrets generated on this page"
        Every secret in the steps below (`DJANGO_SECRET_KEY`,
        `MONITORING_SECRET_KEY`, the database password, the admin password) is
        **randomly generated in your browser** when this page loads - so no two
        installs share a "default". The same value is reused consistently across
        steps (the DB password in the SQL matches the one in your `.env`), so you
        can copy each block as-is. Hit **↻ Regenerate** for a fresh set, and
        **store them somewhere safe** - you can rotate any of them later (see
        [Rotating secrets](#rotating-secrets)).

    **3 · Database** - create the role + database (the password is your
    generated one):

    ```bash
    sudo -u postgres psql <<SQL
    CREATE ROLE danbyte LOGIN PASSWORD 'GENDBPASSWORD';
    CREATE DATABASE danbyte OWNER danbyte;
    SQL
    ```

    **4 · Code + venv.** Switch to the service user
    (`sudo machinectl shell danbyte@`) and clone into its home:

    ```bash
    git clone …/danbyte ~/danbyte && cd ~/danbyte
    uv python install 3.13 && uv venv --python 3.13 .venv
    VIRTUAL_ENV=$PWD/.venv uv pip install --require-hashes -r requirements.lock
    ```

    **5 · `.env`.** Write `~/danbyte/.env` - the secret key, monitoring key, DB
    password, and admin password below are pre-filled with your generated
    values. Set `ALLOWED_HOSTS` to your server's hostname or IP. `DEBUG=False` in
    production; `MONITORING_SECRET_KEY` encrypts stored SNMP/SSH/SMTP/LDAP
    credentials (required when `DEBUG=False`); the `DJANGO_SUPERUSER_*` line
    seeds the admin on first `bootstrap`.

    ```ini
    DJANGO_SECRET_KEY=GENDJANGOKEY
    DEBUG=False
    ALLOWED_HOSTS=your-server.example.com
    DB_NAME=danbyte
    DB_USER=danbyte
    DB_PASSWORD=GENDBPASSWORD
    DB_HOST=127.0.0.1
    DB_PORT=5432
    REDIS_URL=redis://localhost:6379/0
    DANBYTE_LOG_DIR=/var/log/danbyte
    MONITORING_SECRET_KEY=GENMONITORINGKEY
    DJANGO_SUPERUSER_USERNAME=admin
    DJANGO_SUPERUSER_EMAIL=admin@your-org.example
    DJANGO_SUPERUSER_PASSWORD=GENADMINPASSWORD
    ```

    <button type="button" data-secret-regen>↻ Regenerate all secrets</button>

    Keep it private: `chmod 600 ~/danbyte/.env`.

    **6 · Migrate, build, and start.** `bootstrap` seeds the default
    organization, tenant, and status catalog, and creates your admin user.
    It stops with an error if `DJANGO_SUPERUSER_PASSWORD` fails the password
    checks (too short, too common, all digits, or too close to the username):

    ```bash
    .venv/bin/python manage.py migrate
    .venv/bin/python manage.py bootstrap
    make frontend-install frontend-build collectstatic
    make install-services install-prod-services
    systemctl --user enable --now danbyte-web danbyte-ws danbyte-frontend-prod danbyte-workers danbyte-fastlane
    ```

    **7 · nginx + TLS.** These steps run as root, so not from
    `~danbyte/danbyte`: the service account owns it, and a file changed there
    would run as root. From your own login, with a copy of the same code that
    root owns:

    ```bash
    sudo apt install -y nginx
    sudo git clone …/danbyte /root/danbyte-src      # what ~danbyte/danbyte runs
    sudo make -C /root/danbyte-src host-sync APP=/opt/danbyte/danbyte HOST=danbyte.example.com
    ```

    That is what the bundle installer does as root: the nginx site with a
    self-signed certificate, logrotate for `/var/log/danbyte`, and the root
    unit that applies a certificate dropped from the app, which runs a
    root-owned copy of its script in `/usr/local/libexec/danbyte`. After an
    upgrade, run it again from a copy of the new release (see
    [After an upgrade](upgrading.md#after-an-upgrade)).

    Open `https://danbyte.example.com/` and sign in as `admin`. The
    certificate is self-signed; for a public host get a real one from
    [**Settings → Network → Site certificate**](../reference/app-settings.md#network-certificate) - Let's Encrypt is one click,
    or upload a pair (see [the site's own
    certificate](../monitoring/certificates.md#the-sites-own-certificate)).

    ??? note "The services (and why there are a few)"
        Danbyte runs as a handful of small user-level systemd units:

        | Unit | Serves |
        |---|---|
        | `danbyte-web` | HTTP - the Django app (gunicorn) on `127.0.0.1:8000` |
        | `danbyte-ws` | WebSockets / presence (daphne) on `127.0.0.1:8002` |
        | `danbyte-frontend-prod` | the built SSR frontend (node) on `127.0.0.1:3000` |
        | `danbyte-workers` | background jobs - scans, deploys (RQ) |
        | `danbyte-fastlane` | sub-minute checks, from an in-memory schedule |
        | `danbyte-scheduler` | the periodic jobs - dispatch, materialise, syncs, digests, … |
        | `danbyte-backups`, `-prune`, `-acme-renew`, `-auto-upgrade` timers | the four jobs that keep a timer of their own |

        gunicorn serves all plain HTTP; daphne serves **only** `/ws/`. Keeping the
        ASGI server off the HTTP path is deliberate - putting it in front of
        everything wedges ordinary requests. See
        [Periodic jobs](#periodic-jobs) for the scheduler.

    ??? tip "Shortcut: `make service-user`"
        With the repo checked out, `make service-user` does all of step 1 (creates
        the account + `/opt/danbyte` home, enables linger, adds your login to the
        group, creates `/var/log/danbyte`). Relocate with
        `make service-user SERVICE_HOME=/var/lib/danbyte`.

=== "Local development"

    ```bash
    git clone …/danbyte && cd danbyte
    uv python install 3.13 && uv venv --python 3.13 .venv
    VIRTUAL_ENV=$PWD/.venv uv pip install --require-hashes -r requirements.lock

    # Postgres role + db (dev creds are fine locally)
    sudo -u postgres psql <<SQL
    CREATE ROLE danbyte LOGIN PASSWORD 'danbyte';
    CREATE DATABASE danbyte OWNER danbyte;
    SQL

    export DB_HOST=127.0.0.1 DB_USER=danbyte DB_PASSWORD=danbyte DB_NAME=danbyte
    .venv/bin/python manage.py migrate
    .venv/bin/python manage.py bootstrap
    make install-services backend-up
    ```

    Open `http://localhost:8000/prefixes/`.

    ??? tip "Optional demo data"
        With the dev DB vars exported (above) and after `bootstrap`:

        ```bash
        .venv/bin/python manage.py seed_demo       # Acme demo (IPAM)
        .venv/bin/python manage.py seed_demo_172   # 172.16 net + devices + monitoring
        .venv/bin/python manage.py seed_fabric     # leaf/spine EVPN fabric (routing)
        ```

---

## Advanced

Reference material - you don't need any of this for a first install.

### Disk space for upgrades

Before an upgrade stops anything it checks the free space where it works
(`.danbyte-upgrade` beside the install folder). It needs room for a copy of
the virtualenv and a backup of the database, so the figure follows your
install rather than a fixed number:

```text
need = ( size of .venv
       + size of the database
       + 200 MB headroom
       + size of frontend/node_modules    (git installs only)
       ) × 1.2
```

The ×1.2 covers growth while the upgrade runs. A refused upgrade says what
the figure is made of:

```text
not enough free space in /opt/.danbyte-upgrade: 4200 MB free, 10920 MB needed
= (venv 900 + database backup 8000 + headroom 200) MB x 1.2
```

The database is usually the large part. Free space on that filesystem; older
upgrade backups go with a lower [**Settings → Backups & retention → Retention → Disk cleanup →
Upgrade backups to keep**](../reference/app-settings.md#backups-cleanup). An uploaded bundle also needs about three times its
archive size to unpack.

### Logs

With `DANBYTE_LOG_DIR` set (the quick installer points it at `/var/log/danbyte`),
the app writes log files there **in addition to** the systemd journal:

| Where | What |
|---|---|
| `/var/log/danbyte/danbyte.log` | Application log - Django, workers, monitoring/LDAP |
| `/var/log/danbyte/gunicorn-{access,error}.log` | The web server's request + error logs |
| `journalctl --user -fu danbyte-web` | Per-service process output, still in the journal |

`make logs` follows the journal; `make logs-file` tails the files. Leave
`DANBYTE_LOG_DIR` unset in dev to keep logs on the console only.

**Rotation.** Every web and background process writes `danbyte.log`, so the
processes do not rotate it themselves: the installer puts
`/etc/logrotate.d/danbyte` in place (from `deploy/logrotate/danbyte`), which
rotates every `*.log` there at 10 MB, keeps five, and uses `copytruncate` so
no process needs a signal. Without that file the app falls back to rotating
`danbyte.log` itself - which loses lines between processes - and gunicorn
keeps its logs in the journal, because an access log nothing rotates only
grows.

### Web workers

gunicorn starts twice the CPU count plus one sync workers, capped at **8**.
Each holds a database connection, and RQ workers and daphne hold theirs, so
past that a large host ran out of Postgres's default 100 connections. Set
`WEB_CONCURRENCY` in `.env` to go higher, and raise `max_connections` in
Postgres with it ([sizing](../reference/settings.md#persistent-connections)).
Each worker keeps its connection open between requests (`DB_CONN_MAX_AGE`,
default 60 s). `GUNICORN_TIMEOUT` (default 60 s) is how long one request
may run before its worker is replaced. A web worker takes about 200 MB of memory;
[Sizing](sizing.md) says how many to start with.

A stalled or restarting Redis no longer takes the web tier down: the one
cache read every request makes falls back to the database, and Redis calls
give up after two seconds.

### Background workers

Workers do the jobs that run beside the pages: checks, syncs, imports, discovery,
webhooks. The default is **8** (Docker: **4**).

One worker is one process. It does one job at a time and uses at most one CPU core
while it does. Most jobs mainly wait for another system to answer, so a few more
workers than cores is fine.

| Server | Workers to start with |
|---|---|
| 2 vCPU, 4 GB | 4 |
| 6 vCPU, 8 GB | 8 |
| 16 vCPU, 16 GB | 12 |

These are starting points from [Sizing](sizing.md), not limits. For each worker, count on:

- **CPU:** nearly nothing while idle, up to one core while it works something out
  (vulnerability matching, a large import, a PDF).
- **Memory:** around 25 MB while idle, 100 to 200 MB at work, more for a very large
  import. A pool of 12 took about 300 MB idle.
- **PostgreSQL:** one connection. Workers and web workers together must stay below
  `max_connections`, 100 by default
  ([sizing](../reference/settings.md#persistent-connections)).

**To change the number,** open [**Settings → Updates → Services → Background
workers**](../reference/app-settings.md#install-services) as a superuser, set it (1 to 64) and press **Save**. Only the workers
restart. On Docker set `RQ_WORKERS` in `.env` and run `docker compose up -d`.

**Do you need more?** Look at **Jobs**. When jobs wait on **Queue** while every
worker on **Workers** is busy, and the server has CPU to spare, add some. When the CPU
is already full, more workers make everything slower. A quarter of them is
[kept free](../features/jobs.md#workers-that-are-kept-free) for checks and for what
people start.

### Frontend files and compression

The frontend server (`danbyte-frontend-prod`, `vite preview`) renders each
page's HTML. The JavaScript, CSS and fonts that HTML loads are files under
`/assets/` named by their content hash, and nginx serves those straight from
`frontend/dist/client/assets/` with `Cache-Control: public, max-age=31536000,
immutable`: a browser keeps them a year and never asks again, and a new
release brings new names. `npm run build` (and `make frontend-build`) writes
a `.gz` beside each, which nginx sends as it is (`gzip_static`). A file nginx
cannot find or read still comes from the frontend server, uncached.

nginx compresses only files on disk (`/assets/`, `/static/`). API responses
are compressed by Django's `GZipMiddleware`, which pads each response with a
random length against BREACH-style attacks on compressed HTTPS; nginx's own
gzip has no such padding, so it stays off for them.

### DWG converter

[Floor-plan drawings](../features/floor-plans/backgrounds.md#cad-drawings) read DXF
natively; DWG goes through a converter program. The release bundle ships one:
LibreDWG's `dwg2dxf`, statically linked so it runs on any x86_64 Linux,
installed at `vendor/cad/bin/dwg2dxf` in the app directory. A fresh install
and an upgrade from a bundle both put it there, and Danbyte uses it while
`DANBYTE_CAD_CONVERTER` is unset, so DWG works with nothing else to set up,
airgapped hosts included, once bubblewrap is there.

The converter runs in a bubblewrap sandbox (no network, no access to the app
directory, `.env` or media), and without a working `bwrap` DWG uploads are
refused. The installer installs it unless you pass `--without-bubblewrap`
(or `sudo apt install bubblewrap` yourself); its DWG step checks it works for
the service user and warns when it does not, for example when AppArmor
refuses unprivileged user namespaces. See
[`DANBYTE_CAD_SANDBOX`](../reference/settings.md#converter-sandbox-danbyte_cad_sandbox).

Beside it, `vendor/cad` holds LibreDWG's licence (`LICENSE.libredwg`), a
`NOTICE` and the exact source it was built from (`src/libredwg-<v>.tar.xz`).
LibreDWG is GPLv3. Danbyte does not link it: it runs `dwg2dxf` as a separate
program, one run per upload, so its licence covers that binary alone.

**Source checkout.** A git clone has no `vendor/`. Build the same binary
there with:

```bash
sudo apt install build-essential pkg-config curl xz-utils file bubblewrap
make cad-tools          # deploy/cad/build-dwg2dxf.sh → vendor/cad
make restart
```

It downloads the pinned LibreDWG release from `ftp.gnu.org`, checks its
SHA-256 and links `dwg2dxf` statically. `GNU_MIRROR=<url>` picks another
mirror; `LIBREDWG_TARBALL=<path>` builds from a tarball already on disk (the
checksum still has to match). `vendor/` is git-ignored and survives upgrades.

**Another converter.** Set `DANBYTE_CAD_CONVERTER` in `.env` and
`make restart`; an explicit value always wins over the bundled one:

```ini
DANBYTE_CAD_CONVERTER=/opt/oda/ODAFileConverter
```

The ODA File Converter is a free download from the Open Design Alliance (its
licence does not allow bundling it). It runs in the same sandbox, with the
system libraries and its install directory added. `DANBYTE_CAD_CONVERTER=off` refuses DWG
uploads even with the bundled converter present. See
[`DANBYTE_CAD_CONVERTER`](../reference/settings.md#cad-drawings-danbyte_cad_converter).

### Rotating secrets

Any of these can change later without a reinstall:

- **Admin password** - **Preferences → Sign-in & keys → Password** (or `manage.py changepassword`).
- **`DJANGO_SECRET_KEY`** - edit `.env`, `make restart` (signs everyone out).
- **DB password** - `ALTER ROLE danbyte PASSWORD '…';`, update `.env`, `make restart`.

### Security checklist

- [ ] `DEBUG=False` and `ALLOWED_HOSTS` set to your real host(s).
- [ ] nginx + TLS in front; Danbyte not exposed directly on `:8000`.
- [ ] Admin password changed after first login; `DJANGO_SUPERUSER_PASSWORD` removed from `.env`.
- [ ] Runs as the dedicated non-login `danbyte` user, with linger enabled.
- [ ] `.env` is `chmod 600`, owned by `danbyte`, never committed.
- [ ] Postgres / Redis bound to localhost (or firewalled); on a shared host, Redis behind a password or socket (`--redis-password`).

The nginx site's TLS settings and what else narrows the attack surface:
[Hardening](hardening.md).

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `DB_HOST` / `DB_PORT` | `127.0.0.1` / `5432` | PostgreSQL host / port |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis for the cache, queues and WebSockets; `rediss://` or `unix://` too ([details](../reference/settings.md#redis-redis_url-redis_password-redis_socket)) |
| `REDIS_PASSWORD` / `REDIS_USERNAME` | - | Redis credentials, sent by every consumer |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `danbyte` | Database name / role / password |
| `DB_CONN_MAX_AGE` | `60` | Seconds a gunicorn worker keeps its database connection ([sizing](../reference/settings.md#persistent-connections)); `0` opens one per request |
| `DB_JIT` | `off` | `off` turns PostgreSQL JIT off for Danbyte's sessions; `on` keeps the server's setting ([why](../reference/settings.md#database-postgres-only)) |
| `DB_LOCK_TIMEOUT` | `10` | Seconds a web request waits for a row somebody else is saving, before it says so ([why](../reference/settings.md#waiting-for-a-row)); `0` waits as long as it takes |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated; set on a server |
| `DJANGO_SECRET_KEY` | `dev-key-change-in-prod` | **Required when `DEBUG=False`** |
| `DEBUG` | `True` | Disable in prod |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000` | Frontend origin(s) |
| `DANBYTE_LOG_DIR` | - (console only) | Writable dir for file logs, e.g. `/var/log/danbyte` |
| `DJANGO_SUPERUSER_USERNAME` / `_EMAIL` / `_PASSWORD` | - | `bootstrap` creates this admin when set |

See `danbyte/settings.py` for the full list.

### Verifying

```bash
make status       # all services
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/prefixes/   # expect 200
```

Next: **[Upgrading](upgrading.md)** when a new release lands.

## Periodic jobs

Most of Danbyte's background work is periodic: dispatching due checks every
minute, materialising check assignments, the Zabbix, PRTG and Windows syncs,
SLA burn alerts, rollups, the digest, discovery. On bare metal one long-lived
unit runs them, `danbyte-scheduler`, with `manage.py run_scheduler
--bare-metal`; a container install runs the same command as the `scheduler`
service (see [Docker](docker.md#the-scheduler)). The schedule itself is
`core/schedule.py`.

The scheduler loads Django once and forks a child for each run. Before 0.22
each job was a systemd timer that started its own Python and Django - about
1.5 s of CPU per run before the job did anything, and close to 800 start-ups an
hour on a full install, all landing on the same minute boundaries. A fork costs a
few milliseconds.

- **One run of a job at a time.** A job still running when its next slot comes
  round skips that slot and logs `… is still running; this run is skipped`, as
  a systemd oneshot did. A Redis lock holds the same rule across a second
  scheduler and a run by hand.
- **A slow or failing job holds up no other.** Each run is its own process; the
  scheduler only starts and reaps them. A failure is logged with the job's name
  and exit code, and the job runs again at its next slot.
- **Daily jobs run once a day.** Occurrences are recorded in Redis, so a restart
  or an upgrade does not repeat this morning's digest, and a run missed while
  the scheduler was stopped happens when it is back.
- **Times are the host's clock**, as they were for the timers.

Four jobs keep a timer of their own: `danbyte-backups`, `danbyte-prune` and
`danbyte-acme-renew` run under a different sandbox (they write the app tree or
the backups), and `danbyte-auto-upgrade` starts the upgrade that stops the
scheduler.

```bash
# as the service user, from the app directory
.venv/bin/python manage.py run_scheduler --list --bare-metal   # every job, its cadence, where it runs
.venv/bin/python manage.py run_scheduler --run dispatch       # one job now, in the foreground
.venv/bin/python manage.py run_scheduler --request digest     # ask the running scheduler to start it now
journalctl --user -u danbyte-scheduler -f                     # every run, by job name
```

`--run` waits for the job and exits non-zero when it fails; it refuses while the
scheduler is running the same job. `--request` says after a few seconds when no scheduler
answers. The plain management commands
(`manage.py dispatch_checks`, …) still work as before.

The log names each job: the scheduler logs `dispatch started (pid …)` and
`dispatch finished in 0.8s` (or `failed (exit 1)`), and every line a job prints
starts with `[dispatch]`. The **Jobs** page shows each job's last runs as
before.

### The scheduler is not running {#scheduler-not-running}

Look at what it says, and start it as the service user:

```bash
systemctl --user status danbyte-scheduler
journalctl --user -u danbyte-scheduler -n 50
systemctl --user restart danbyte-scheduler
```

With Docker it is the `scheduler` service: `docker compose -f
docker-compose.prod.yml --env-file .env up -d`.

#### Watch the scheduler {#watch-the-scheduler}

Danbyte tells its superusers [when the scheduler has
stopped](../features/jobs.md#when-the-scheduler-is-not-running). To have your own
monitoring watch it, read `scheduler` in `/api/health/`:

```bash
curl -s https://danbyte.example.com/api/health/
# {"status": "ok", …, "scheduler": {"state": "running", "age_seconds": 7}, …}
```

| Field | |
|---|---|
| `state` | `running`, `stopped`, or `unknown` when Redis does not answer |
| `age_seconds` | Seconds since it last ran, null when that is not known |
| `last_run` | The time, only when you are signed in or send an API token |

Set the alarm on the content, such as `state` is not `running` for ten minutes. The
HTTP status stays 200 and `status` stays `ok`, because the website still works
and a load balancer must not take it away.

#### Switch a job off {#switch-a-job-off}

Use the switch on **Jobs → [Scheduled](../features/jobs.md#switch-a-job-on-or-off)**.
The scheduler follows within a minute.

If you manage the server by files, name the jobs in `DANBYTE_SCHEDULER_OFF` in `.env`
(`DANBYTE_SCHEDULER_OFF=digest,discover`) and restart `danbyte-scheduler`
and `danbyte-web`. This wins:
the switch then says **Off on the server (.env)** and can't be changed. To give the
switch back, remove the name and restart. An upgrade from a release with one timer
per job adds a timer you had switched off to this list. The four jobs with a timer of
their own don't read it.
