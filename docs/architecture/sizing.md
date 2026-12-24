---
icon: lucide/gauge
---

# How the sizes were measured

The numbers behind [Sizing](../getting-started/sizing.md).

## The measurement

With version 0.22, on tenants made up for each size: sites, racks, devices with
ports and cables, prefixes, addresses, VMs and a year of changes.

- **People** opened the pages used most (device list and page, prefixes, addresses,
  search, racks, topology, dashboard) and saved devices. The requests were the ones a
  browser sends, through nginx and gunicorn as installed.
- **Beside them** ran the checks (half ping, half a TCP port, all answering at once), hourly SNMP
  polls of the switches and routers, a Zabbix status sync, every periodic job and one import of 5,000
  addresses.
- **The processor** was an AMD Ryzen 9 9950X, held to half its speed to be closer
  to an ordinary virtual machine. A vCPU in the table is one such half-speed core.
- **The size** is the smallest one where 95 of 100 lists and pages showed their main
  content within about half a second.

Medium was run again with 11 days of check results (12 GB) and was as quick. Large was
not run with a full 30 days.

Not in it: checks that time out, which hold a worker longer, slow networks, scripts and
the assistant.

## What takes the time

- **Checks and polling** need more CPU than people. At Medium the background work took more CPU than 25 people did. The work and the
  history on disk grow in step with the number of checks, and with how often they run.
- **A sync or an import** of 5,000 rows keeps one worker and part of a core busy for a minute or two.
- **SNMP polling** is measured once an hour. Every 15 minutes is four times as much.
- **People** open a new page every 30 seconds in the measurement. A page that is only read costs nearly nothing.
- **Config drift → SNMP** is the slowest page at Large. It compares every polled device, which takes ten seconds and more for 6,000.

Workers in the measurement: 5, 8 and 16 web workers, and 4, 8 and 12 background workers. 5 and 8 are what the installer sets on 2 and 6 vCPU.

## Memory

| Part | Takes about |
|---|---|
| One web worker | 200 MB |
| Background workers | 200 to 600 MB for all of them, more during a large import |
| Everything else Danbyte runs | 600 MB to 1 GB |
| PostgreSQL, as installed | 200 to 600 MB |

PostgreSQL uses what is left over as a cache. Small also ran
in 3 GB with 3 web workers and 2 background workers, but its slowest pages took
half as long again.

## Disk

A check every 5 minutes gives 288 results a day.

| After a year | Small | Medium | Large |
|---|---|---|---|
| Check results, 30 days | 3.5 GB | 35 GB | 177 GB |
| Hourly figures, 30 days, and daily ones | 0.5 GB | 5 GB | 25 GB |
| SNMP port counters, 3 days | 0.1 GB | 1.5 GB | 7 GB |
| Change log, 40 changes per person and working day | 0.2 GB | 1 GB | 3 GB |
| Everything else | 0.2 GB | 0.6 GB | 2.5 GB |
| **Database** | **about 5 GB** | **about 43 GB** | **about 215 GB** |
| Room an [upgrade](../getting-started/run-the-server.md#disk-space-for-upgrades) asks for | 7 GB | 53 GB | 260 GB |
| One backup | 1 GB | 7 GB | 32 GB |

To work out your own: a result takes about 410 bytes with its indexes, so
`checks × 288 × days kept × 410`. A check every minute takes five times as much.

With its own database server, the time between the two servers counts for every query. One page can ask many.
