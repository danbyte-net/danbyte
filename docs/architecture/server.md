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
- Each run is a process of its own, so a slow or failing job holds up no other.
- What has run is remembered in Redis. A restart doesn't send this morning's summary again.
- Four jobs keep a timer of their own: backups, prune and the renewal of certificates write where the scheduler may not, and the automatic upgrade stops the scheduler.

In a container the scheduler runs those too, except the upgrade: there the image is what is upgraded.

## Workers

The number of web workers is twice the CPU count and one, at most 8. Each holds a connection, and above that a large server used up PostgreSQL's 100. A connection is kept for `DB_CONN_MAX_AGE`, 60 seconds.

Redis can be slow or gone without stopping the pages. The one value each request reads from the cache is then read from the database, and a call to Redis gives up after 2 seconds.

A quarter of the background workers never takes slow work, see [Jobs](../features/jobs.md#workers-that-are-kept-free).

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
