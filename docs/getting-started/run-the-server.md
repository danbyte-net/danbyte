---
icon: lucide/server
---

# Run the server

What to look at on the server, and what to change when it gets busy. The commands are for an [ordinary installation](installation.md). For containers, see
[Docker](docker.md).

Run them as the service account, in the application's directory:

```bash
sudo -iu danbyte
cd ~/danbyte
```

## Is everything running? {#services}

```bash
danbyte status
```

| Service | What it does |
|---|---|
| `danbyte-web` | Answers pages and the API |
| `danbyte-frontend-prod` | Draws the pages |
| `danbyte-ws` | Live pages and the SSH terminal |
| `danbyte-workers` | Checks, syncs, imports and other background work |
| `danbyte-fastlane` | [Checks under a minute](../monitoring/checks.md#fast-lane) |
| `danbyte-scheduler` | Starts everything that happens by the clock |

Restart them with `danbyte services restart`, or under [**Settings → Updates → Services**](../reference/app-settings.md#install-services). More commands
are in [`danbyte-admin`](../reference/danbyte-admin.md).

## Logs {#logs}

| Where | What |
|---|---|
| `/var/log/danbyte/danbyte.log` | Danbyte |
| `/var/log/danbyte/gunicorn-access.log`, `gunicorn-error.log` | Requests |
| `journalctl --user -fu danbyte-workers` | One service |

Five files of 10 MB are kept. Change that in `/etc/logrotate.d/danbyte`.

## The scheduler is not running {#scheduler-not-running}

Without the scheduler no check runs, nothing is synced and no summary is sent. **Jobs → Scheduled** says so.

```bash
systemctl --user status danbyte-scheduler
journalctl --user -u danbyte-scheduler -n 50
systemctl --user restart danbyte-scheduler
```

With Docker it is the service `scheduler`: `docker compose -f docker-compose.prod.yml --env-file .env up -d`.

### Watch it from your own monitoring {#watch-the-scheduler}

Danbyte tells its superusers [when the scheduler has stopped](../features/jobs.md#when-the-scheduler-is-not-running). To watch it
yourself, read `scheduler` in the health address:

```bash
curl -s https://danbyte.example.com/api/health/
# {"status": "ok", …, "scheduler": {"state": "running", "age_seconds": 7}, …}
```

| Field | What it has |
|---|---|
| `state` | `running`, `stopped`, or `unknown` when Redis doesn't answer |
| `age_seconds` | Seconds since it last ran. Null when that isn't known |
| `last_run` | The time. Only when you are signed in or send an API token |

Alert when `state` isn't `running` for ten minutes. Read the content, not the HTTP status: that stays 200, because the website still
works.

### Run or stop one job {#periodic-jobs}

Use **Jobs → Scheduled**. See [Jobs](../features/jobs.md). From the server:

```bash
.venv/bin/python manage.py run_scheduler --list --bare-metal
.venv/bin/python manage.py run_scheduler --run dispatch      # here, now
.venv/bin/python manage.py run_scheduler --request digest    # by the scheduler
```

To keep a job off by a file, name it in `DANBYTE_SCHEDULER_OFF` in `.env`, with commas between names, and restart `danbyte-scheduler` and `danbyte-web`. The switch in **Jobs** then
can't be used.
{ #switch-a-job-off }

Jobs run by the server's clock. A job that was missed while the scheduler was stopped runs when it is back.

## Background workers {#background-workers}

Add some when jobs wait under **Jobs → Queue** and the CPU isn't full. When the CPU is full, add vCPU instead. How many to begin with is in [Sizing](sizing.md).

Change the number (1 to 64) under [**Settings → Updates → Services → Background workers**](../reference/app-settings.md#install-services). With Docker, set `RQ_WORKERS` in `.env` and run
`docker compose -f docker-compose.prod.yml up -d`.

Each one needs up to 200 MB of memory.

## Web workers {#web-workers}

Add some when pages are slow and the CPU isn't full. Set `WEB_CONCURRENCY` in `.env` and restart `danbyte-web`. Each one needs about 200 MB of memory.

!!! warning "PostgreSQL has a limit"
    All workers together, and a few more, must stay under `max_connections`, which is 100. For more workers, raise it first. See
    [Persistent connections](../reference/settings.md#persistent-connections).

## Room for upgrades {#disk-space-for-upgrades}

Keep as much free as the database takes, and a quarter more. An upgrade that finds too little says how much is missing and changes nothing. Then free some room, or keep
fewer old backups under [**Settings → Backups & retention → Retention → Disk cleanup**](../reference/app-settings.md#backups-cleanup).

A bundle that you upload also needs about three times its own size.

## Change passwords and keys {#rotating-secrets}

| What | How |
|---|---|
| Your own password | [**Preferences → Sign-in & keys → Password**](../reference/app-settings.md#prefs-password), or `manage.py changepassword <user>` |
| `DJANGO_SECRET_KEY` | Change it in `.env` and restart. Everybody is signed out |
| The database password | `ALTER ROLE danbyte PASSWORD '…';`, then change `.env` and restart |
| `MONITORING_SECRET_KEY` | [Rotate it](../reference/settings.md#rotating-the-monitoring-key). Never just replace it |

How it works inside: [Server: how it works](../architecture/server.md).
