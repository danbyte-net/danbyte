---
icon: lucide/server-cog
---

# Server: how it works

How a [server](../getting-started/run-the-server.md) runs Danbyte, and why it is made so. For developers of Danbyte. The units are in `services/`, the installer in `scripts/`.

## Several small services

gunicorn answers HTTP and daphne only `/ws/`. **daphne is never put in front of all requests.** An ASGI server there makes ordinary requests hang. For the same reason daphne and channels aren't in
`INSTALLED_APPS`, where they would take over `runserver`.

The pages are drawn by a Node server. The hashed files under `/assets/` are served by nginx directly, kept by browsers for a year and never asked for again: a new release has new names. `npm run build` writes a
`.gz` beside each, which nginx sends as it is. A file that nginx can't find comes from the Node server, without a cache time.

nginx compresses only files. Django compresses the API's answers and adds a random length, against attacks that read a secret from the size of an answer (BREACH). nginx would leave that out.

## The scheduler

`manage.py run_scheduler` reads `core/schedule.py`, loads Django once and forks a child for each run.

Until 0.22 each job was a systemd timer that started Python and Django for itself. That took 1.5 seconds of CPU each time, close to 800 times an hour, all on the same second of the minute. A fork takes a few milliseconds.

- A job that still runs when it is due again skips that turn. A lock in Redis holds the same for a second scheduler and for a run by hand.
- *Run checks* has short rounds between its runs. See [Monitoring](monitoring.md#short-rounds).
- Each run is a process of its own, so a slow or failing job holds up no other.
- What has run is remembered in Redis. A restart doesn't send this morning's summary again.
- Four jobs keep a timer of their own: backups, prune and the renewal of certificates write where the scheduler may not, and the automatic upgrade stops the scheduler.

In a container the scheduler runs those too, except the upgrade: there the image is what is upgraded.

### Who watches the scheduler {#scheduler-watch}

`run_scheduler` (`core/beat.py`) starts the jobs of `core/schedule.py`. It can't
report its own end, so others look (`core/scheduler_watch.py`).

| Who looks | When | Why it |
|---|---|---|
| Worker pool, its parent process | Every minute | Runs on every installation |
| Fast lane, in a thread of its own | Every minute | Still there when the workers are not |
| Web server | On `/api/health/`, `/api/me/` and an Outpost's hello, at most once a minute per process, in a thread | These requests come by themselves |

The WebSocket service does not look: it does nothing while no page is open. There
is no extra service for this either, as that could stop just the same.

What is kept, and where:

| Key or column | Holds |
|---|---|
| Redis `danbyte:schedule:alive` | What the scheduler says of itself, written every 15 seconds, gone after 60 |
| Redis `danbyte:schedule:last` | When it last wrote that. Stays |
| Redis `danbyte:schedule:watched` | Taken by the first who looks in a minute |
| Redis `danbyte:schedule:missing` | Since when the watchers see no scheduler. Gone after five minutes without a look |
| `DeploymentSettings.scheduler_down_since` | Set while the administrators know of the stop |

- The stop must be seen for ten minutes, not only be old. A server that was off all
  night has an old last run and a scheduler that is just starting.
- An upgrade or a restore sets the count back. A restore also empties
  `scheduler_down_since`, which is from the day of the backup.
- The stop is in the database because Redis can be emptied, and because one
  conditional `UPDATE` lets exactly one of several web servers tell it.
- The email goes out from the process that looked, not through a queue.
- Without Redis nothing is told. The page and `/api/health/` say `unknown`.
- `run_scheduler --once` from cron is never there for long, so a last run of less
  than ten minutes ago counts as running.

While Redis is away the scheduler keeps the slots in memory and takes no locks. It
looks for Redis every 30 seconds and when a job is due, and then hands both over
(`Beat._hand_over`), so nothing runs twice after a restart.

`ScheduledTask.is_late` decides about one job. It gets the later of the job's last
start and the scheduler's own start (`since` in the alive key).

## Workers

The number of web workers is twice the CPU count and one, at most 8. Each holds a connection, and above that a large server used up PostgreSQL's 100. A connection is kept for `DB_CONN_MAX_AGE`, 60 seconds.

Redis can be slow or gone without stopping the pages. The one value each request reads from the cache is then read from the database, and a call to Redis gives up after 2 seconds.

### Queues {#queues}

| Queue | For |
|---|---|
| `default` | Checks, and what a person waits for: imports, bulk edits, merges, reports |
| `high` | Syncs that a person started |
| `low` | Webhooks, deploys, vulnerability matching, scheduled syncs, compliance |
| `discovery` | Runs of Discovery, up to six hours |

- Every worker takes `default` first. A quarter of them, at least one, never takes `low` or `discovery`.
- When Discovery holds all that take `low`, one more worker starts. It stops when `low` is empty or after 25 jobs.
- A long import gives its worker back after a minute when others wait, and goes on from `low`.
- A tenant has at most a third of the workers of `low` for one kind of follow-up, and vulnerability jobs run one at a time. A worker that is killed keeps its place for a few minutes, until the others clean up.
- The page of services leaves out units that are installed but neither run nor are turned on. A server links units of development too, and starting those would put two programs on one port.

## Logs

All processes write the same `danbyte.log`, so none of them can rotate it. logrotate does, with `copytruncate`, so that no process needs to be told. Without its file Danbyte rotates by itself, which can lose lines, and gunicorn writes to the journal
instead.

## Room for an upgrade

```text
need = (.venv + database + 200 MB + frontend/node_modules in a git checkout) × 1.2
```

It follows the installation and isn't a fixed number, because the database is most of it. The 20 % is for what grows meanwhile.

## Root and the service account

Danbyte runs as `danbyte` and never as root. That account can write in the application's directory, so nothing from there may run as root. The installer runs what it unpacked itself, and the unit that installs a certificate has a copy of its script in
`/usr/local/libexec/danbyte/`, which root owns. It answers in `/var/lib/danbyte-tls/`.

## The DWG converter

The bundle has `dwg2dxf` in `vendor/cad/bin`, linked statically, so that it runs on any x86-64 Linux. It is LibreDWG, which is GPLv3, and runs as a separate program for each file. Its licence and exact source are beside it. Debian has no package of it, so
`deploy/cad/build-dwg2dxf.sh` builds one version, checked by its SHA-256.

The ODA File Converter also works, but its licence doesn't allow Danbyte to ship it.

## Containers

- The scheduler, the workers, the fast lane and the WebSocket service wait for the backend's health check, which passes after the migration. It may take 30 minutes. Until 0.18.0 it was 60 seconds, and a long migration then left those services stopped (#441).
- The base images come from ECR Public, not from Docker Hub, which limits how often an address may download. The Dockerfile has no `# syntax=` line for the same reason.
- `DANBYTE_INTERNAL_URL` is where scripts reach the API. The workers' container has nothing on port 8000 itself. Its name is added to `ALLOWED_HOSTS` and nowhere else.
- bubblewrap needs user namespaces, which Docker's own profiles refuse. Scripts then run with Landlock and Danbyte's own filter.
- An upgrade from inside a container can't work: the process can't rebuild its image. It would leave a new database with old code.

## The Azure template {#azure-template}

`deploy/azure/` makes the server of [Install in Azure](../getting-started/azure.md).

| File | What |
|---|---|
| `azuredeploy.json` | The template, written by hand. Azure makes the form from its parameters |
| `first-boot.sh` | Installs Danbyte on the VM. The template carries a copy of it: run `python3 deploy/azure/embed.py` after a change |

For a new release, change `danbyteVersion` and `danbyteSha256` in the template. The second is the SHA-256 of the bundle on the release's page. `core/tests_azure_template.py` tests all of it with stand-ins for the downloads and the installer.

**The release is fixed** by its version and its SHA-256, so what is tested is what is installed. The checksum beside the bundle on GitHub only finds a broken download, and whoever could change one could change both.

### First boot

cloud-init writes the script, its settings and a unit, and starts the unit. It doesn't run the installer itself: cloud-init runs a command once, and a restart in the middle would end it. The unit is turned off when it is done or has failed.

- **Half an installation is taken away before another try.** With `manage.py` and `.env` there, `install.sh` takes it for a working one and upgrades it. A complete `.env` stays, because the database may have its password already.
- **`/etc/danbyte/host-sync.json` says that it is installed.** It is the last file the installer writes. With it there, the installer is never run again.
- **Limits:** 6 downloads and 4 installations, also counted over restarts. Then it says `failed` until somebody runs `retry`.
- **needrestart** restarts services after `apt`. The unit has `RefuseManualStop`, so that it isn't one of them.
- **Under 4 GB of memory,** or with `danbyte` as the name of the person, it stops before the download. That account would get the rights of the person, who can use `sudo`.

### The first password

The installer prints it. cloud-init's log, the journal and the serial console can be read by more people than root, and Azure keeps outputs and custom data. So the unit has no output, and all goes to a log with mode `0600` in a folder with `0700`. Afterwards the script moves the password out of `.env` and the log to a file of its own. That file is deleted an hour after it is first shown, and not at once: Run Command can run the script and still lose the answer. A restart loses the timer, so a rule in `/etc/tmpfiles.d` deletes it at the next start.

Run Command leaves the answer in `/var/lib/waagent/run-command/download/*/stdout`, mode `0600`, and hands it to Azure as the status of the extension. The activity log shows who ran a command. Its documented fields hold no output, but that is not promised. So the page says to change the password at once.

The user `admin` is made before the web server starts, and there is no page to make a first user. So nobody else can take over a new installation.

### Two firewalls

Azure's own decides who reaches port 22. `danbyte-harden` runs with `--allow any --allow-ssh any`, so its firewall closes all other ports but leaves SSH to Azure's. With the same list in both, a person whose address changes would open the one in the portal and still be locked out by the other. SSH takes only keys, and fail2ban blocks who guesses.

It runs after the installer and not through `--harden`, so that a fault there is tried again without another installation. With `-y` nobody has to confirm. A restart in the middle leaves the [way back](hardening.md#the-way-back) armed: the script puts all back first and starts over.

### Names

The site always has a name, because Danbyte can get a certificate from Let's Encrypt for a name and not for an address. `cloudapp.azure.com` isn't on the Public Suffix List, so Let's Encrypt counts the names under it to the limit of `azure.com`, which all customers share. It also means that other hosts under `azure.com` can set cookies that a browser sends to this one. Your own domain avoids both.

## The database of a new installation {#new-installation}

There are more than 900 migrations, and Django redraws all models after each one: about ten minutes on an empty database.
So `manage.py migrate` fills an empty database from `core/schema/new_install.sql.gz` in a few seconds. That file is what the
migrations end in. Migrations that came after it are applied as usual, so an older file only makes the installation slower.

- A database that has any table is never touched by this. Upgrades work as before.
- The file is loaded in one transaction. When something doesn't fit, nothing is kept, `migrate` says why, and applies all
  migrations one by one. `DANBYTE_SLOW_MIGRATE=1` asks for that.
- It holds the tables, the list of migrations and the three built-in groups. The ids of those groups' permissions are the same
  on every installation made from the same file.
- `make new-install-schema` makes it again, in a scratch database next to the configured one. It needs `pg_dump` and a
  database user with `CREATEDB`. Do it before a release, and never edit the file.
- `manage.py new_install_schema --check` compares it with a database that was migrated one by one. CI does that on every run.

## Tests

`core/tests_schedule*.py` for the scheduler and `core/tests_upgrade*.py` for upgrades.

## Settings {#settings}

`danbyte/settings.py` reads the [variables](../reference/settings.md). A value that can't be right stops the service at start. An installation that quietly does something else than what is written is harder to find.

**The database.** Only PostgreSQL: the uniqueness of addresses needs `nulls_distinct=False`.

- JIT is off for Danbyte's own sessions. The full list of devices took 4 seconds to compile and 0.15 to run.
- The limit for waiting on a row is only for the web. A few such requests would otherwise hold every web worker. It answers 409 and nothing is saved. Workers wait as long as it takes.
- Only gunicorn keeps connections (`danbyte/wsgi.py` marks the process). Signing in to the database was most of the time of a small call: 20 ms became 7. It doesn't raise the peak.
- `pg_stat_statements` in Danbyte's own database would be in its backup, and the role that restores may not make it.

**Redis.** All parts read one connection from `danbyte/redis_conf.py`, and two settings that name different servers are refused. Before 0.20 the cache and the queues could end up on two. A password is never put in a URL that Danbyte builds, so it can't be in an error message.

**The API** is closed unless a view says otherwise: without `permission_classes`, one must be signed in. There are sessions and tokens, and no JWT. `api.renderers.FastJSONRenderer` uses `orjson` if it is there, with the same bytes.

- An answer has 100 rows, because 10,000 held a worker for seconds. Large pages are counted for a user over all tokens, so more tokens don't help. The count is in Redis for two minutes at most. Without Redis, they are let through.

**Rendering.** Templates have a limit for time, size and loops, so one can't hold a worker until gunicorn stops it. The limits are checked from the sandbox's own hooks, without a thread. Renders at the same time are counted in a lock file, so a worker that dies gives its place back. All together are one fewer than the web workers, so that one stays free.

**Patterns.** A regular expression can be written so that it takes hours. Each is stopped after a fifth of a second and all in a request after two. In the background a slow one matches nothing, is named in the log, and is left alone for a minute after five times.

## danbyte-admin {#danbyte-admin}

`scripts/danbyte-admin` is one file of Python without packages, so it runs when the virtual environment is broken. It reads systemd, `/proc`, Redis and the health address directly, and asks Django only once and on `R`.

- **User units.** There are no system units. `systemctl --user` as root talks to root's own manager and does nothing, without an error. So it runs through `sudo -u` with `HOME`, `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS`.
- **The list of units** comes from the server, not from `services/`. A server can have units that the repository doesn't know. Development units are left out: `danbyte-infra` would start a second PostgreSQL on the same port.
- **Off stays off.** `systemctl --user disable` deletes a linked unit file, so the link is put back and the name kept in `~/.config/danbyte/units-off`. Upgrades read that.
- **Health** is the field `status` and not the HTTP code. That is 200 also when something is wrong, or a watcher would restart an upgrade that is half done.
- **Upgrades** go through `manage.py start_upgrade`, with the same lock and unit as the page.
- **Certificates.** The paths are read from the nginx that runs, never guessed: a key in another folder than its certificate is normal, and a pair that doesn't fit only fails at the next reload. Only Danbyte's own site is touched. A pair that certbot links isn't written over. The copies in the application's folder are renewed too, or the next upgrade would bring the old one back.
- **No shell.** Commands are lists of arguments, and secrets go through the environment, since `/proc` shows arguments to all.
- It always works from the application's folder, because Django reads `.env` from there.
