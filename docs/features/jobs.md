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

## Scheduled {#scheduled-tasks-the-periodic-beat}

The **Scheduled** tab lists the jobs that Danbyte runs by the clock: running
checks, discovering addresses, the syncs, alerts, the summary email and cleaning
up. The scheduler starts them, not the queue. Each row has:

- the name and what the job does,
- how often it runs,
- the result, start and duration of the last run,
- when it runs next, by the clock of the Danbyte server,
- whether it is on.

Failed and late jobs come first. Choose a name to see its last 20 runs and what each said.

### A job is late {#late}

A red **Late** takes the place of the last result when a job that is on missed its
turns:

| Job | Late after |
|---|---|
| Runs every few minutes | Three missed turns |
| Runs at a time of the day | One hour past its time |

A job that still runs is not late. After a restart of the scheduler, or when you
switch a job on, the count starts again.

### Switch a job on or off

A superuser can switch a job with the switch in its row. Before it is off, Danbyte
says what stops, such as "New addresses are no longer found." The scheduler follows
within a minute, without a restart. What a job missed while it was off is not
done later: a daily job runs again at its next time. A job that is running now
finishes. The [change log](change-log.md) has each change as an access entry.

- **Off on the server (.env)**: the job is in
  [`DANBYTE_SCHEDULER_OFF`](../getting-started/run-the-server.md#switch-a-job-off).
  That wins, and the switch can't change it.
- **Always on** or **Own setting**: Danbyte needs the job itself, or the job is set
  somewhere else:

| Job | Why it has no switch |
|---|---|
| Continue interrupted work | An interrupted import or job would never finish |
| Delete old data | The disk fills up without it |
| Renew certificates | An expired certificate can lock everyone out |
| Start backups | Each [backup schedule](../getting-started/backup-restore.md) has its own switch |
| Automatic updates | Set under [**Settings → Updates → Release source**](../reference/app-settings.md#install-source) |

A page that needs a job says at the top when that job is off and what stops, for
example **Alerts**, **Scripts**, **Certificates** and **Zabbix**.

### Run now

**Run now** starts a job at once, also one that is switched off. Superusers have it
for every job of the scheduler except the ones that email people, and not for a job
that is off on the server. A job that is already running is not started twice.

### When the scheduler is not running

The tab says at the top how long it hasn't run, with the command to start it.
Nothing on the tab runs until then. When it says that Redis does not answer,
Danbyte can't tell: look at Redis first.

After ten minutes every superuser gets a notification under the bell and an email,
and another one when the scheduler runs again. The email goes to the recipients of
the [summary email for all tenants](../reference/app-settings.md#email-digest), or
to the superusers when there are none. A restart, an upgrade and a restore tell
nobody.

Your own monitoring can [watch it too](../getting-started/run-the-server.md#watch-the-scheduler). [Periodic jobs](../getting-started/run-the-server.md#periodic-jobs) has more
about the scheduler.

### Who sees what

Who may open **Jobs** sees the tab. The jobs work for all tenants, so a tenant
administrator sees when a job ran and how it ended, and not its messages.

### API

| Request | |
|---|---|
| `GET /api/jobs/periodic/` | The jobs with `late`, `scheduler_running` (null: Redis does not answer) and `scheduler_last_run` |
| `GET /api/jobs/periodic/<name>/` | One job with its last runs |
| `PATCH /api/jobs/periodic/<name>/` with `{"on": false}` | Switch it (superusers) |
| `POST /api/jobs/periodic/<name>/run/` | Run it now (superusers) |
| `GET /api/jobs/periodic/off/` | The jobs that are off, for every signed-in user |

`<name>` is the short name, such as `discover`. `manage.py run_scheduler --list`
prints the names and the same on and off.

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
running nor enabled reads *not used here* rather than as a fault, and
gets no restart: a dev box links the gunicorn and SSR units it never runs,
a production box the dev runserver, and starting the other one would have
two processes bind the same port. *Restart Danbyte* skips those too.

## Worker pool size

The number of RQ worker processes decides how many jobs run in parallel - more
workers clear a backlog of queued scans/imports faster, at the cost of more
RAM/CPU. Superusers can change it under **Settings → Updates → Services →
Background workers**: set a value (1–64) and **Save**. That writes a systemd
drop-in (`RQ_WORKERS`) and restarts *only* the worker pool - the web, database,
and other services are untouched. The default is **8**. On installs where the
worker unit isn't managed by systemd, the value is saved but must be applied by
hand.

How many your server can take, and what one worker needs, is under
[Installation → Background workers](../getting-started/run-the-server.md#background-workers).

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
