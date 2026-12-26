---
icon: lucide/activity
---

# Monitoring: how it works

How [monitoring](../features/monitoring.md) is built, with the numbers and the reasons. For developers of Danbyte. The modules are in
`monitoring/`, and the protocols in `danbyte_checks/`, which Outposts share.

See also [External monitors](external-monitors.md) for Zabbix and PRTG, and [Service monitoring](service-monitoring.md).

## From a policy to a check

| Step | Module | What it does |
|---|---|---|
| Resolve | `resolver.py`, `policy_scopes.py` | Which checks apply to an address, and with what settings |
| Materialise, every 5 minutes | `scheduler.py` | Writes one `CheckState` for each address and template |
| Dispatch, every 10 seconds | `scheduler.py` | Reads the due rows by `next_run` and makes RQ jobs |
| Run | `runner.py`, `worker.py` | Asks the address and hands over the outcome |
| Decide | `state.py` | Changes the status when enough answers agree |
| Tell | `alerts.py`, `notify.py` | Opens and closes alerts, sends messages |

Resolving walks the tree of prefixes, which is slow for a large one. That is why it runs on its own, and dispatch only reads flat rows.

Ping goes to many addresses in one call. A shard has 2,000 addresses at a concurrency of 2,000, other checks 200 at 100. A `/16` then takes seconds instead of minutes.

### Starting checks every 10 seconds {#short-rounds}

A check has its own second in its interval (`worker.next_turn`). Until 0.22 the scheduler only looked once a minute, so all checks of a minute still started at second 0. Now there are short rounds at :10, :20, :30, :40 and :50
(`ScheduledTask.between` in `core/schedule.py`, `scheduler.dispatch_between`).

| | Minute run | Short round |
|---|---|---|
| Hands out what is due | yes | yes, with the same code |
| Engines that are away, gaps, stuck checks, Zabbix and PRTG, digests | yes | no |
| Row on the **Jobs** page | yes | no |
| In the scheduler's log | start and end | only when it fails |

- A round is left out while the minute run or another round is going. The minute run never waits for a round: the round has a lock of its own, and `claim_states` gives a check to only one of the two.
- After a stop of three minutes a round does nothing until a minute run has ended. That run writes the gap and spreads the late checks.
- A round that fails is not tried again before the next minute run. Without Redis there are no rounds.
- The switch of **Run checks** on the **Jobs** page also stops the rounds.
- `dispatch_checks` from a timer or cron, and `run_scheduler --once`, have no rounds and work once a minute.
- Outposts are not part of this. They ask for work every 15 seconds. Outposts over SSH are still asked once a minute.

Measured with ping checks every minute, without a network:

| | Once a minute | Every 10 seconds |
|---|---|---|
| 6,000 checks: started together | 6,000 | about 1,000 |
| 6,000 checks: CPU of the workers in a minute | 5.4 s | 5.4 s |
| 60 checks: CPU of the workers in a minute | 0.08 s | 0.26 s |
| Time between two runs of a check | 59 to 119 s | 50 to 70 s |

About 1% of the runs are more than 2 seconds off: those of checks whose second is close to the start of a round.

A round with nothing due is one query on the index of `next_run`: 0.02 ms with 50,000 checks. With the fork and the database connection it takes 27 ms of CPU, so five rounds add 0.13 seconds of CPU a minute.

### Which policy wins

Each scope has a rank (`policy_scopes.py`), and the highest wins:

| Scope | Rank |
|---|---:|
| Region | 4 |
| Site | 6 |
| VRF | 10 |
| Platform | 18 |
| Device type | 20 |
| Device role | 21 |
| Device | 128 |
| Prefix | its mask length |

The rank of a prefix is its mask, so it can come before or after the others. This is known and has tests (`tests_resolver_precedence.py`). Region and site have low numbers, so that no real mask gets under
them.

All scopes are in one table. Before, the same list was in five places, and forgetting one failed without a sound.

A filter such as **Tags** only leaves devices out. As a scope it would need an answer to "is a tag more specific than a role", which nobody can guess.

A policy with **Monitor** on and nothing chosen pings, so that the switch always does something.

## Statuses

`state.py` counts answers in a row.

- Up needs *rise* answers, and a degraded answer counts as one. Down needs *fall* failures.
- Degraded shows at once. The host answers, so there is nothing to wait for.
- Unknown never makes a check down. It leaves the counters alone, so that a wrong setting isn't read as an outage.
- Stale ends only with up or degraded. More failures keep it, so that a long outage can be told from a new one. With both limits at 0, stale goes back to down.

`skipped` is a parked row: `next_run` is empty and nothing hands it out. An excluded address uses the same status, because every figure already leaves it out (`exclusion.py`). A result that arrives after the switch is dropped in
one place, `worker._persist`.

For several checks the worst status is shown: down, degraded, stale, unknown, up (`rollup.py`).

A status can be renamed, but the stored value stays. Rules and webhooks don't notice.

## Checks under a minute {#fast-lane}

Dispatch starts a process each time, and each run writes a row. For a check every second that is too slow and too many rows. `fastlane.py` is one process that stays, with its schedule in memory.

| | |
|---|---|
| Shortest interval | 200 ms for ping, 1 second for what opens a connection |
| Schedule read again | every 10 seconds |
| Written | a status change at once, else one row for each *record every*: 60 seconds, 5 at least |
| Heartbeat | gone for 45 seconds, and dispatch takes over at the check's ordinary interval |

- Rise and fall use the same code as other checks, so a change can't mean something else here.
- *Stale after failed checks* counts at the ordinary pace. Ten failed answers in ten seconds isn't a long outage.
- Each answer is only kept in Redis, for ten minutes, and only for an address that somebody looks at.
- An Outpost runs the same loop. It reports at each poll, or at once when an answer differs from the one before.

## Live pages

An open tab connects to `/ws/monitoring/` and writes its address to Redis for 90 seconds, renewed every 30 (`live.py`). The workers look there before they send. A thousand checks with nobody watching cost nothing. Without a
WebSocket the tab asks every 15 seconds.

## Availability

There are two ways to count, because the raw data isn't kept for ever.

| | From status changes | From stored figures |
|---|---|---|
| Module | `uptime.py`, `timeline.py` | `rollups.py` |
| Used for | The address's tab, strips, SLAs | Checks, Performance, dashboard |
| Reaches | 365 days | Always, by day |
| Exact | To the second | To the hour or day |
| Stale counts as | Down | Down |

Availability is measured in time and not in answers, so that a slow interval doesn't change it.

Stale is a label for *down for long*, not a third answer: it comes from failed answers only (`state.py`), so it counts as down in both. Until 0.22 the stored figures left it out, and **Checks** then showed a higher figure
than the address's own page. The seconds were always stored apart, so past figures changed with the rule and nothing was written again.

**Stored figures.** Every five minutes the open hour is written, and each day when it has ended, in UTC. A row has the seconds in each status, the incidents, the latency (lowest, average, p50, p95, p99, highest) and a histogram with
limits at 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000 and 5000 ms. Hours are kept 30 days and days for ever. Writing a row again is always safe.

- An incident counts when a check goes down. Going from down to stale is the same incident.
- Percentiles over a longer time are a weighted mean of those of each hour or day. That is near the real value but not equal.
- A period such as a month starts at local midnight. The hours at its ends come from the hourly rows, so once those are gone, the hours before the first UTC midnight aren't counted.

**Spikes.** An answer is a spike when it is slower than both the usual × factor, and the usual + a floor. The usual is the median of the hourly p50 over the last seven days. The factor is 3. The floor is 5 ms for ping, 20 ms for TCP and
UDP and 50 ms for the others. A new check has no usual value, so it has no spikes in its first hour.

**SLAs from before 0.22.** They had the old rule by default. The upgrade sets `SlaAgreement.stale_down_from` to the end of the running period, and `sla_stale.switch` changes the rule then, as a new revision. A period is always worked out
under the revision it ran with, so closed and frozen ones keep their figures. A person who chooses a rule clears the date.

**Gaps.** No answer isn't an answer. `MonitoringGap` has the time an engine or the scheduler was away (`gaps.py`). `check_engine_health` opens and closes the rows of engines against what is stored, so a restart loses nothing. `dispatch`
writes one when the round before it ended more than three minutes ago. `timeline.segments_for_pairs` lays them over the segments as `skipped` with the note `away`, and the stored rows are written from those segments. With no gap in the window
this costs one query.

- A check loses the time from its first missed turn, and only when it missed two. Its place in the interval is known (`worker.turn_in`).
- A check has the gaps of the engine that runs it, since `CheckState.engine_since`. When it moves, the gaps of the old engine are copied for the checks by id (`gaps.moved`), also when the engine is deleted.
- An Outpost with a fast lane keeps probes while it is cut off. When it reports them, the gap ends for those checks at the first one (`gaps.answered`).
- The fast lane of the server is its own service. A result from the middle of a stop shows that it ran.
- `gaps.rewrite` writes the hours and days of a gap again when it opens, ends or is taken back, 48 hours a run and never further back than raw results are kept.
- Not noticed: background workers that stand still while the scheduler runs, and an Outpost that is cut off from its network but not from Danbyte. The second can be marked by hand.

**Reset.** *Counts from* is a date on the address and is applied when figures are read (`counting.py`). Nothing is rewritten, so moving or clearing it is always safe. Stored figures count from the next whole hour.

**Pruning.** The newest status change of each check is kept however old it is, because it says which status the kept time begins with.

## Flapping

`flapping.py` counts how often a check turns bad within the window.

It doesn't end by itself, because "it stopped" and "it is fine" are two different claims, and the second is for a person to make. After **Confirm not flapping** only new changes count.

## Alerts

`alerts.py` runs after each batch. A change to a bad status opens one alert for the address and check. Rules are tried by weight and the first that matches is used. Without rules a built-in one applies, so that alerts work from the start.

Down and stale are one outage (`state.goes_on`). The alert takes the new status, and only a channel that asked for stale and not for down hears of it. The end goes to both. The same holds for status messages and for flapping. A burn-rate alert doesn't
end while a member is down for long or nobody can look.

Sending never stops a check: a channel that fails is logged. PagerDuty gets one event for each alert, tried three times within 30 seconds. Instant status messages are at least 60 seconds apart for each channel.

### Root causes

`root_cause.py` looks at the batch before any alert is opened.

- A device is **explained** when all members of one of its redundancy groups are down. Its alert points at the root, the highest device that is down and isn't explained itself.
- It is **held** when a device it depends on is failing or hasn't been confirmed up. That one is then checked again, at most once in 60 seconds.
- The message about the root is sent after one hold, so that it can count the devices behind it.
- Held alerts are looked at after each batch, at most every 5 seconds, and once a minute. A hold can therefore last up to a minute more.
- A device counts as down by the checks on its primary address, else on any of its addresses.
- **When something goes wrong, the alert is sent.** Without dependencies nothing is asked of the database.

## Address discovery

`discovery.py` pings IPv4 only, because an IPv6 prefix is too large to go through. A prefix is due after its interval, in the next round of five minutes, with a minute of slack. An Outpost asks every ten minutes.

An address that is found is marked `discovered`. The cleanup deletes only those, which is the line between what a tool made and what a person wrote. The status *Auto-discovered* is made the first time it is needed and not at the installation.

*Gone* counts addresses that answered the scan before this one but not this one (`sweeps.py`). A request to an Outpost is kept for a day.

## Reverse DNS

The list of nameservers never falls back to the server's own. A name from the wrong server looks right, so a setting that ignored itself would be worse than none. "No such record" is an answer, and the next server isn't asked.

## Port rules

A rule fires when the limit is passed and is ready again when the value is back. Each rule is evaluated alone: one that fails is logged, and the others in every tenant still run. The count comes from `api/port_utilization.py`, see
[Devices](devices.md#counting-ports). A threshold is also enforced in the database, for rules written past the form.

## Mail

Mails are tables with styles on the elements and a text part, which is what every mail program can show. The logo is inside the mail, because Gmail and Outlook remove `data:` pictures and a laptop at home can't reach the server. The page shows a mail in a frame
without scripts.

Links are never made from the address of a request. Anyone can send a request with a false `Host`, and the link would then go to them. That is why the address must be set, or be named in `ALLOWED_HOSTS`.

## Secrets

Community strings, passwords, webhook URLs and tokens are encrypted fields and are never sent back, also not to a superuser. `config` says `url_set` instead. The URL of a chat webhook is a secret too: who has it can post.

## Tests

`monitoring/tests_*.py`. The most telling ones are `tests_resolver_precedence.py` for which policy wins and those of `state.py`, `rollups.py` and `root_cause.py`.
