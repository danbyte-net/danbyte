---
icon: lucide/arrow-up-circle
---

# Upgrades: how it works

How an [upgrade](../getting-started/upgrading.md) runs, and why. For developers of Danbyte. The code is in `scripts/upgrade/`, with `scripts/install.sh` and `scripts/danbyte-upgrade*.sh` as ways in.

## The new release upgrades itself

Every way in, the page, a bundle, the automatic update, `danbyte upgrade` and `install.sh`, fetches the new release and runs **its** `scripts/upgrade/stage.sh`. A fault in the upgrade can then be fixed in the release that people upgrade to.

It runs as the unit `danbyte-upgrade.service`, as the service account. It lives on through every restart it causes, and when a terminal closes.

## The download

A server from a bundle has no git. `core/upgrade_download.py` fetches the release's bundle, some 500 MB, before the launcher runs. It is the first part of the same unit:

1. The request takes the lock, writes the status and starts `danbyte-upgrade.service` with `manage.py upgrade_download`. It answers at once. gunicorn ends a request after 60 seconds, and nginx waits no longer than that either.
2. The process writes its PID and start time into the lock. Whoever reads the status sees at once when it was killed, marks the run as failed and frees the lock.
3. When the file is complete and its SHA-256 is the published one, the process **becomes** the bundle launcher with `exec`. The unit, the PID and the lock stay the same. The launcher gets the environment the unit started with, not the one that has `.env` in it.

The page, the timer and `danbyte upgrade online` all go this way.

- **Time.** Only silence has a limit, 60 seconds. A lost connection is tried again up to five times, and the count starts over when a try got at least 1 MB further.
- **Going on.** `Range` with `If-Range`, on the ETag or the date of the file. A weak ETag doesn't count. A server that can't do that, or that has another file now, sends it from the start. The checksum is of the whole file, never of parts.
- **The part** is `.upgrade-bundle.tar.gz.part`, with a `.json` that says of what. It stays when the connection or the process ended, for a day. It goes when it can't be continued, was wrong, or was cancelled.
- **Room.** The rest of the file and three times its size to unpack it. It is checked before the download, so that nobody waits for a file that can't be used.
- **Cancel** is a mark in the lock and a SIGTERM. The hand-over takes the same guard, so a download is either cancelled or an upgrade, never both. A cancelled one isn't tried again by the timer.
- **The token** of a private repository is read from the database in the process. It is on no command line and in no file. It goes to `api.github.com` only: httpx drops it when that redirects to another host.
- **The bar.** The download fills the first 30%. `DANBYTE_UPGRADE_PCT_BASE` tells the launcher and the new release's stage, which share the rest. Without it they count as before.

The status document has `download` with `done`, `total` and `retrying` in that step. Older readers skip it.

## The steps

| Step | What happens | The site |
|---|---|---|
| preflight | Refuses an older release, too little disk, a missing Redis, a running restore, prefixes that can't be repaired. Installs the recovery unit | up |
| backup | The backup, with the running code. A missing `pg_dump` stops it. `DANBYTE_SKIP_BACKUP=1` skips it, but never for an automatic update | up |
| prepare | Builds the frontend and a copy of the virtualenv beside the old ones. Each package is checked by its hash | up |
| quiesce | Waits up to 20 minutes for the system's own package updates, which could restart PostgreSQL. Then stops timers, workers and web | maintenance |
| swap | New code, frontend, static files and units. The old are kept beside | maintenance |
| check | `manage.py check` and the plan of migrations | maintenance |
| snapshot | `pg_dump`, only when there are migrations | maintenance |
| migrate | All in **one transaction** when possible | maintenance |
| static | `bootstrap`, `collectstatic`, files readable for nginx | maintenance |
| verify | The new code reads every table and some lists | maintenance |
| start | Web and workers start. `/api/health/` must answer with the new release | 503 |
| resume | The site opens, and the scheduler starts | up |
| done | Search index, list summaries and the list of steps after | up |

What takes long, downloading and building, is done before anything stops. The time without the site is the dump, the migrations and the checks.

### Why nothing is lost when it fails

Between *quiesce* and *resume* nothing but the upgrade writes to the database. Putting the snapshot back therefore loses nobody's work. After *resume* people write again, so a later fault keeps the new release and is only a warning.

One transaction isn't always possible. A migration that isn't atomic, such as `api.0262`, makes them run one by one, and so does a limit in the database, such as too many locks. A failure then restores the snapshot.

An upgrade that is killed leaves a journal. A recovery unit finishes or undoes it when the server starts, before any service, and every five minutes.

### Restoring the database

Dropping a schema of Danbyte's size in one statement locks some 3,000 tables, indexes and sequences at once. An ordinary PostgreSQL has no room for that many locks. So:

1. Every object moves, one at a time, from `public` to the schema `danbyte_pre_restore`.
2. `pg_restore` loads the snapshot into `public`, one object for each transaction. Everything in the snapshot must then be there.
3. Only then is the old schema dropped, a table at a time.

If step 2 fails, the old objects move back. The database is never half restored.

If all of it fails, the services are left **disabled**. The files are of the old release and the database of the new one, and nothing may start them, not even a restart of the server.

## Automatic updates

A failure before a service was stopped is tried again after 1, 4 and 12 hours. A release that was rolled back isn't, until somebody asks or a newer one comes. An automatic update with migrations stops when the database couldn't be put back, because its role isn't the
owner or `pg_restore` is missing. A person may still go on, with a warning.

## Knowing about releases

The list of releases is never fetched while a page loads. The job `update-check` does it every 6 hours, so the page is quick on a server without internet access too.

The same job reads Danbyte's published security advisories from GitHub (`core/advisories.py`). The whole list is read, and the running version is compared on the server, so the version is never sent. Only advisories with the state `published` are kept, because GitHub also shows drafts to a token with enough rights. When the list can't be read, the last one is kept and the release list isn't affected. A version range that isn't understood is left out.

## Code and database apart

`/api/health/` says `code_behind_db` when the database has migrations that the running code doesn't know, and `db_behind_code` for the opposite. Both are otherwise hard to understand from the errors they give. The check is cached only while the migrations stay the same.

## Steps for root

The application never has root, so some steps can't be done by it. Each release has a list (`core/upgrade_notes.py`). A step has a test when it can tell that it is done. `host-sync.sh` writes what it did to `/etc/danbyte/host-sync.json`.

It replaces an nginx site only while it is exactly what Danbyte wrote, and puts the old one back when `nginx -t` refuses the new.

Nothing that root runs comes from the application's directory. The Makefile's targets for root refuse a tree that belongs to neither root nor you.

## Bad prefixes

Migration `api.0265` writes prefixes the way the API would, such as a netmask instead of a length. It stops for what can't be written, and deletes nothing. The version in 0.19.0 and 0.19.1 deleted them (#501).

## Search index and list summaries

Migrations only make the tables. The rows are built in the background after *resume*, 5,000 at a time, and a build that is cut off goes on where it stopped. See [Stored list summaries](data-model.md#stored-list-summaries).

```bash
manage.py rebuild_search_index
manage.py list_summaries --check
```

## Before the stage {#before-the-stage}

An upgrade from 0.16 is started by 0.16's own upgrader. 0.17's `migrate` takes over what it can: it stops the services itself, migrates in one transaction and leaves a unit that starts them again. That unit also removes files that 0.17 added when the old upgrader has put its own code back, because it
unpacks over the tree and removes nothing.

## Backups {#backups}

Code: `backups/`. A backup (`.dbk`) is a header and an AES-256-GCM stream, with a key made from `MONITORING_SECRET_KEY`. There is no way to make one without encryption. A check in the header tells at once that the key is wrong. Otherwise the database would come back with passwords that can't be read.

`manifest.json` in it has the release, the migrations and the counts. A restore reads it first.

A restore runs in a worker:

1. It takes the lock of the upgrade, so that only one of them runs.
2. It makes the backup *Before restore* and protects it.
3. It turns on maintenance: every request gets a 503. The progress is read from Redis, because the database has no tables for a while.
4. It puts the database back as an upgrade does, and migrates it forward.
5. The restored database is older than the restore itself, so the rows about the target, the backups and this run are written again. Backups made later than the one restored are found and added.
6. The files are unpacked beside the old ones and changed over.
7. The queues are emptied. The search index is rebuilt afterwards, because doing it during maintenance took over an hour on a large database.

Nothing restarts: Django keeps nothing about the tables between requests.

Files go to the server as `.part` and are renamed when complete, so that half a file never looks like a backup. SFTP uses nothing from the account's `~/.ssh`. nginx takes the whole file before Danbyte does, so that a slow connection doesn't hold a web worker.

## Tests

`core/tests_upgrade_*.py`: the bridge from 0.16, the download, the migration, the notes and the scripts. The download is tested against a local HTTP server that is slow, drops and lies, and as the real process.
