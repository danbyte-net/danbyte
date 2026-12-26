---
icon: lucide/target
---

# SLAs: how it works

How [SLAs](../features/sla.md) are worked out, with the numbers and the reasons. For developers of Danbyte. The modules
are `monitoring/sla*.py`.

| Module | What it does |
|---|---|
| `sla.py`, `sla_time.py` | The figure, and time: hours, holidays, cuts |
| `sla_analysis.py`, `sla_metrics.py`, `sla_report.py` | Charts, export, reports |
| `sla_burn.py`, `sla_notify.py`, `sla_schedule.py` | Messages |
| `sla_objectives.py`, `sla_template.py`, `sla_followup.py` | One subject each |
| `sla_stale.py` | Changes SLAs from before 0.22 to the new rule |

## From a check to a figure {#from-a-check}

1. **Check**: its status changes become segments of time. They are cut to the service hours and to the member's time in
    the agreement. Maintenance, exclusions and gaps are taken out, and short outages forgiven.
2. **Object**: its checks, combined.
3. **Unit**: one member, or a redundancy group, which is only down while all are.
4. **Agreement**: the mean over time, the worst, or all in a row.

The figure is worked out from the same status changes as the history, never from the hourly figures. It is exact to the
second.

*Ignore outages under* judges the whole outage, also when it crosses the end of a period. Otherwise a long one that
begins a minute before midnight would be forgiven.

Hours are real hours. A month with the change to summer time is an hour shorter.

## Periods {#periods}

`refresh` runs every 15 minutes. It works out the open period, closes the one that ended, goes on with that for seven
days (`GRACE`), and then freezes it. A frozen figure stays the same after the raw data is deleted, which is why it is
stored.

Every change of a rule is a revision, and a period names the one it ran under. That way a contract that changes doesn't
change the past. Fee and credit tiers are part of it.

## Stale {#stale}

*Stale* means down for a long time. It counted as not measured until 0.22, as if a probe had gone blind. SLAs with the
old rule get `stale_down_from`: the end of their period, or the upgrade itself for a rolling one. `sla_stale.switch`
then changes the rule as a new revision. Choosing a rule clears the date.

## Stacks {#stacks}

A stack is folded into one member when the chassis is a member, or when one of its devices has no address. It is
measured on the master's address, else on the first member that has one, which is also what SNMP reads. Membership is
read as it is now, as for a selector, so an open period follows it.

## A reset {#reset}

A [reset](../features/monitoring.md#excluding-an-address) never reaches into a period that ended before it was made.
Last month's report was already sent. A reset with a date in a closed period does change it, until that is frozen.

It rewrites figures, so it needs *change* on the SLA. The journal of the address says how many SLAs it touched but not
which: its readers may not be allowed to know.

## Burn rate {#burn-rate}

*burn = (100 − availability in the window) / (100 − target)*. A rule fires only while both windows are at or above its
limit. The long one shows that it is real, the short one that it still goes on, so the alert ends minutes after the
outage.

| | Long | Short | Limit | Of a 30-day budget |
|---|---|---|---:|---|
| Fast | 1 h | 5 min | 14.4 | 2 % in an hour |
| Slow | 6 h | 30 min | 6 | 5 % in six hours |

It runs every minute. A rule that starts again within an hour is quiet (`REFIRE_AFTER`). It isn't over while a member is
stale or a gap is open.

The forecast weighs the figure so far with that of the last seven days. It shows only after a tenth of the period.

## Latency objectives {#latency}

They count answers, not time, from the histogram in the hourly and daily figures. So the limits are fixed (1 to 5000
ms), and service hours can't be applied. Only answers count. One that never came is down time, and that is already
charged.

## Limits

| | |
|---|---:|
| Incidents kept per period | 500 |
| Members in *Members over time* | 150 |
| Periods in the metrics export | 60 |
| Burn rules, latency objectives | 4 and 8 |

## Tests

`tests_sla*.py`.
