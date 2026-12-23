---
icon: lucide/list-checks
---

# Jobs (background queue)

Some work in Danbyte doesn't finish in the moment you ask for it - discovering
every host in a large prefix, running scheduled health checks, sending
notifications. That work runs in the background on a **worker** pulling jobs off
a **queue**. The **Jobs** page (under **Governance** in the sidebar) is where you
watch it happen and step in when something is stuck.

!!! info "Where this lives"
    **Sidebar → Governance → Jobs.** It's only visible to people who hold the
    **Manage background jobs** permission (`jobs.manage`) - see
    [Who can see it](#who-can-see-it).

## What you'll see

The page polls live (every couple of seconds) so counts move on their own.

**Worker status** sits in the top-right: how many workers are connected and how
many are currently busy. This is the single most useful number on the page -
**if it reads `0 workers`, nothing in the queue will run**, no matter how many
jobs are waiting. When that's the case and jobs are queued, a red banner spells
it out and tells you how to start a worker:

```
systemctl --user start danbyte-workers
```

The **Workers** tab lists them: which queues each one takes, whether it is
[kept free](#workers-that-are-kept-free), and the job it is on.

**State tabs** let you filter the table, each showing a live count:

| State | Meaning |
|---|---|
| **Queued** | Waiting for a free worker to pick it up. |
| **Waiting its turn** | A follow-up past its tenant's [share of the workers](#one-tenants-follow-ups) (only shown when present). |
| **Running** | A worker is executing it right now. |
| **Finished** | Completed successfully (kept for a short while, then expires). |
| **Failed** | Raised an error. Open it to read the traceback. |
| **Deferred** / **Scheduled** | Waiting on another job or a future time (only shown when present). |

You can also narrow by **queue** (`default`, `high`, `low`, and `discovery` for
[Discovery](discovery-settings.md#queue-and-timer) runs). Each row shows the
job's function, queue, the worker handling it, when it was enqueued, and how long
it ran. Click any row to open its detail.

## Scheduled tasks (the periodic beat)

Not all background work goes through the queue. Much of Danbyte's routine
activity runs on a **timer** as a self-contained oneshot - the check engine
dispatch, config-drift dispatch, the Outpost driver, subnet discovery, interface
utilisation, the [scheduled SNMP polls](snmp-discovery.md#scheduled-polling)
(which queue one poll job per due device), the
[Oxidized node sync](oxidized.md#automatic-sync) (one job per due connection),
alert maintenance, certificate expiry, the daily **email
digest**, the backup schedule tick, scheduled scripts, the search-index
rebuild, the [end-of-life data](end-of-life-data.md) refresh, the
[package inventory](discovery-settings.md#queue-and-timer) beat, and the various
cleanup/prune jobs. These never appear in the RQ queue, so the **Scheduled
tasks** section surfaces them directly.

Each task shows its **cadence** (e.g. *every minute*, *daily 07:00*), the
outcome of its **last run** (OK / failed / skipped, or *never run*), a one-line
**summary** of what that run did (e.g. "sent 2 digest(s)", "created 5 IP(s)
across 2 prefix(es)"), and **when** it ran plus how long it took. Failed tasks
sort to the top. This is where you confirm a scheduled job actually fired -
"did last night's digest go out?" is now a glance, not a log dig.

Every task writes a line whether or not it did anything, so a task that runs but
has nothing to do reads as **skipped** rather than silently leaving no trace.

## Engines & Outposts

The **Engines & Outposts** section lists where checks actually run - the
built-in **local** engine plus any **Outposts** - with each one's last
**heartbeat**. An Outpost that has gone quiet shows **stale**; one checking in
normally shows **online**. It's the fastest way to confirm a remote site's agent
is alive and reporting.

## Services

**Settings → Updates → Services** (superusers) lists the systemd user units
this install has - web or dev runserver, workers, the fast lane, the
WebSocket process, the frontend, docs - with their live state and a
**Restart** each; **Restart Danbyte** cycles the core ones together. The
database is never on the list. A unit that is installed but neither
running nor enabled reads *not in use here* rather than as a fault, and
gets no restart: a dev box links the gunicorn and SSR units it never runs,
a production box the dev runserver, and starting the other one would have
two processes bind the same port. *Restart Danbyte* skips those too.

## Worker pool size

The number of RQ worker processes decides how many jobs run in parallel - more
workers clear a backlog of queued scans/imports faster, at the cost of more
RAM/CPU. Superusers can change it under **Settings → Updates → Services →
Background workers**: set a value (1–64) and **Apply**. That writes a systemd
drop-in (`RQ_WORKERS`) and restarts *only* the worker pool - the web, database,
and other services are untouched. The default is **8**. On installs where the
worker unit isn't managed by systemd, the value is saved but must be applied by
hand.

How many your server can take, and what one worker needs, is under
[Installation → Background workers](../getting-started/installation.md#background-workers).

### Which work goes where

| Queue | What it carries |
|---|---|
| `default` | Monitoring checks, and what a person started and waits for: an import, a bulk edit or a change-set merge, a PDF report |
| `high` | Syncs with another system that a person asked for |
| `low` | Follow-ups and upkeep: webhook calls, deploys and pipeline steps, vulnerability matching, scheduled syncs, compliance runs |
| `discovery` | Discovery runs, up to six hours each |

Every worker takes `default` first. A long import, export or bulk run gives its worker back
after a minute when other jobs wait, and then goes on from `low`.

### Workers that are kept free

A quarter of the pool, at least one worker, never takes `low` or `discovery`.
However long those queues are, a check or an import finds a worker.

| Workers | Kept free | Take every queue |
|---|---|---|
| 1 | 0 | 1 |
| 2 to 7 | 1 | the others |
| 8 | 2 | 6 |
| 12 | 3 | 9 |

With **one worker** nothing is kept free: it takes `default` first, but a job it
has begun is finished before the next one starts. Run at least two where checks
matter.

On a small pool discovery runs can hold every worker that takes `low`. Then
one extra worker starts, serves `low` until it is empty or 25 jobs are done, and
stops. It comes on top of the number you set.

### One tenant's follow-ups

One tenant's follow-ups of one kind (webhook calls, deploys, pipeline steps) hold at
most a third of the workers that take `low`, at least one. The rest wait as
**Waiting its turn** and other tenants' jobs pass them. Nothing is dropped and the
order is kept. Vulnerability jobs of a tenant run one at a time.

A worker that is killed holds its place until the workers clear up, a few minutes at most.

## Job detail

The detail page shows everything recorded for one job: its ID, function,
queue, the worker that ran it, timestamps, duration, and its arguments. Then,
depending on outcome:

- **Result** - the value a finished job returned.
- **Traceback** - the full error for a failed job, so you can see *why* it
  failed without digging through worker logs.

### Acting on a job

Two actions are available to anyone with `jobs.manage`:

- **Requeue** - put a **failed** job back on its queue to try again (for example
  after fixing whatever it depended on).
- **Cancel** - remove a **queued**, deferred, scheduled, or running job from the
  queue and delete it.

Tick rows in the **Queue** tab to do either for many jobs at once. **Requeue**
puts the failed ones back and **Cancel** - after a confirmation - removes
them; the toast says how many went through and why the rest did not (a job
that is not failed is not requeued, one that has expired is not found).
`POST /api/jobs/bulk-requeue/` and `POST /api/jobs/bulk-cancel/` take
`{ids}`, at most 500 per call, and answer `{done, skipped: [{id, reason}]}`.
Jobs have no export: they are queue entries, not records.

!!! tip "Clearing orphaned jobs"
    A job enqueued by code or an integration that no longer exists can't be read
    back - it shows as **unreadable** with its arguments unavailable (its
    timestamps are still accurate). These are harmless but clutter the queue;
    **Cancel** clears them out.

## Who can see it

Access is a single grantable permission, **`jobs.manage`** ("Manage background
jobs"):

- **Administrators hold it automatically** - no setup needed.
- To give it to anyone else, edit their account and grant **Manage background
  jobs** (it appears under the **Admin** group of permissions on the user form).

The same permission gates the API and the Requeue/Cancel actions, so it's
enforced on the server - not just hidden in the sidebar.

## When to reach for this

- **"I started a scan and nothing's happening."** Open Jobs. If workers read `0`,
  start the worker; if jobs are **Running**, they're just working through a
  backlog (a large sweep is many jobs, each taking a few seconds).
- **A scheduled check or notification didn't fire.** Look in **Failed** and read
  the traceback.
- **The queue looks huge.** Filter by state to see whether it's genuinely backed
  up or just full of recently-finished jobs that will expire.

See also: [Monitoring](monitoring.md) and the prefix
[auto-discovery](../ipam/index.md) that enqueue most of this work.
