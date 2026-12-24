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
