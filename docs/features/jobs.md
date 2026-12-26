---
icon: lucide/list-checks
---

# Jobs

What Danbyte does in the background: checks, syncs, imports, reports and everything that runs by the clock. Under **Governance → Jobs** you see if it works, and start or stop things.

You need the permission **Manage background jobs**. Administrators have it.
{ #who-can-see-it }

## Nothing happens? {#when-to-reach-for-this}

| You see | Do this |
|---|---|
| **0 workers** at the top | The workers are stopped. On the server: `danbyte services restart danbyte-workers` |
| The scheduler hasn't run | [Start it](#when-the-scheduler-is-not-running) |
| Many jobs **Running** | It is busy. A large scan is many small jobs |
| Many jobs **Queued** for long | Add [workers](#worker-pool-size), if the CPU isn't full |
| A job **Failed** | Open it and read the traceback. **Requeue** runs it again |

## What runs by the clock {#scheduled-tasks-the-periodic-beat}

The tab **Scheduled** has each job with how often it runs, how it went and when it is next. Failed and late ones are first. Click a name for its last 20 runs.

A red **Late** means that a job missed three turns, or is an hour past its time of the day.
{ #late }

- **Run now** starts a job at once, also one that is off. Superusers have it, except for jobs that mail people.
- The switch turns a job off. Danbyte first says what will stop then. Only superusers can.

| A job without a switch | Because |
|---|---|
| Continue interrupted work, Delete old data, Renew certificates | Danbyte doesn't work without them |
| Start backups | Each [schedule](../getting-started/backup-restore.md#schedules) has its own |
| Automatic updates | It is set under [**Settings → Updates**](../reference/app-settings.md#install-source) |
| One that says **Off on the server (.env)** | It is in [`DANBYTE_SCHEDULER_OFF`](../getting-started/run-the-server.md#switch-a-job-off) |

What a job missed while it was off isn't done later.
{ #switch-a-job-on-or-off }

### The scheduler has stopped {#when-the-scheduler-is-not-running}

The tab then says so at the top, with the command to start it. No check runs until then. After ten minutes the superusers also get a message, and another one when it runs again.

If it says that Redis doesn't answer, look at Redis first. To watch it with a program of your own, see [Watch it from your own monitoring](../getting-started/run-the-server.md#watch-the-scheduler).

## The queue {#what-youll-see}

The tab **Queue** has jobs that somebody or something started. Click one for its arguments, its result or its error.
{ #job-detail }

| State | |
|---|---|
| **Queued** | Waits for a worker |
| **Waiting its turn** | The tenant already has [many of the same kind](#one-tenants-follow-ups) running |
| **Running**, **Finished**, **Failed** | |
| **Deferred**, **Scheduled** | Waits for another job, or for a time |

**Cancel** takes a job away, **Requeue** starts a failed one again. Tick several to do it for all.
{ #acting-on-a-job }

A job that is **unreadable** is from a program that isn't there any more. Cancel it.

## More workers {#worker-pool-size}

A superuser sets the number under [**Settings → Updates → Services → Background workers**](../reference/app-settings.md#install-services). Only the workers are restarted. See [How many you need](../getting-started/run-the-server.md#background-workers).

A quarter of them, at least one, never does slow work such as syncs or Discovery. So a check or an import doesn't have to wait long. With only one worker there is none to keep free, so have at least two.
{ #workers-that-are-kept-free }

One tenant can use at most a third of the workers for webhooks, deploys and pipelines at a time. The rest waits, and nothing is lost.
{ #one-tenants-follow-ups }

## Restart services {#services}

Under **Settings → Updates → Services**, a superuser sees each service of Danbyte and can restart one or all.

The calls are on [Jobs API](../reference/api/jobs.md). How it works inside: [Server: how it works](../architecture/server.md#workers).
