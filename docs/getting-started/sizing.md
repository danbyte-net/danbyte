---
icon: lucide/gauge
---

# Sizing

What server to order. Take the column where **none** of your numbers is higher.

| | Small | Medium | Large |
|---|---|---|---|
| People working at the same time | 5 | 25 | 100 |
| Devices | 500 | 5,000 | 25,000 |
| IP addresses | 5,000 | 50,000 | 250,000 |
| Checks, every 5 minutes | 1,000 | 10,000 | 50,000 |
| **vCPU** | **2** | **6** | **16** |
| **Memory** | **4 GB** | **8 GB** | **16 GB** |
| **Disk** (SSD), after a year | **30 GB** | **120 GB** | **500 GB** |
| [Web workers](installation.md#web-workers) | 5 (default) | 8 (default) | 16 (set it) |
| [Background workers](installation.md#background-workers) | 4 | 8 | 12 |

Danbyte, PostgreSQL and Redis are on this one server. Backups come on top of the
disk, see [below](#disk).

This is a starting point, not a promise. Your devices, integrations and habits
differ from [what was measured](#how-this-was-measured), so look again after a few weeks.

!!! warning "Two things that are slow with many devices in 0.22"
    More vCPU doesn't help much with either.

    - **SNMP drift.** With SNMP polling on, the device list also works out the drift of
      every polled device: 10 seconds with 1,100 of them, two minutes with 5,500. It holds a
      web worker that long, and other pages wait. Beyond a few hundred polled devices, leave
      [scheduled polling](../features/snmp-discovery.md#scheduled-polling) off or poll
      only the devices you need it for.
    - **Site map** on the dashboard. With 30,000 cables it takes 10 seconds and more, and keeps
      two web workers busy. At Large, take it off the dashboard people start on.

## What makes it bigger

- **Checks and polling, more than people.** At Medium the work in the background
  took more CPU than 25 people did. Twice the checks, or the same checks twice as
  often, is twice that work and twice the history on disk.
- **Integrations and imports** come in bursts. A sync or an import of 5,000 rows
  keeps one worker and part of a core busy for a minute or two.
- **SNMP polling** is off until you switch it on. Every switch then adds its ports to
  each poll. Hourly is included above; every 15 minutes is four times as much.
- **People** count when they click. The table assumes a new page every 30 seconds
  from each of them. A page somebody only reads costs next to nothing.

[Outposts](../monitoring/outposts.md) run checks from another machine and take that
part off this server. The results still land here.

## Too small?

| What you see | Look at | Change first |
|---|---|---|
| Every page is slow, all day | `top`: the CPU is full | Fewer checks or longer intervals, then more vCPU |
| Pages are slow, the CPU has room | `top`: every `gunicorn` process is busy | More [web workers](installation.md#web-workers) |
| Jobs wait on **Jobs → Queue**, the CPU has room | **Jobs → Workers**: all busy | More [background workers](installation.md#background-workers) |
| Services restart, or the server swaps | `free -h`, `journalctl -k` | More memory, or fewer workers |
| The disk fills up | Size of the database | Keep [check results](../reference/settings.md) for fewer days |

More workers don't help when the CPU is full. They make everything slower.

## Memory

| Part | Takes about |
|---|---|
| One web worker | 200 MB |
| Background workers | 200 to 600 MB for all of them, more during a large import |
| Everything else Danbyte runs | 600 MB to 1 GB |
| PostgreSQL, as installed | 200 to 600 MB |

What is left over is used to keep the database at hand, so it is not wasted. Small also ran
in 3 GB with 3 web workers and 2 background workers, but its slowest pages took
half as long again.

## Disk

Nearly all of it is monitoring history. One check every 5 minutes is 288 results a
day, kept for 30 days.

| After a year | Small | Medium | Large |
|---|---|---|---|
| Check results, 30 days | 3.5 GB | 35 GB | 177 GB |
| Hourly figures, 30 days, and daily ones | 0.5 GB | 5 GB | 25 GB |
| SNMP port counters, 3 days | 0.1 GB | 1.5 GB | 7 GB |
| Change log, 40 changes per person and working day | 0.2 GB | 1 GB | 3 GB |
| Everything else | 0.2 GB | 0.6 GB | 2.5 GB |
| **Database** | **about 5 GB** | **about 43 GB** | **about 215 GB** |
| Room an [upgrade](installation.md#disk-space-for-upgrades) asks for | 7 GB | 53 GB | 260 GB |
| One backup | 1 GB | 7 GB | 32 GB |

To work out your own: a result takes about 410 bytes with its indexes, so
`checks × 288 × days kept × 410`. A check every minute takes five times as much.

`MONITORING_RESULT_RETENTION_DAYS` in `.env` sets the days
([settings](../reference/settings.md)). With 7 instead of 30, the database at Large is about
80 GB. Graphs over longer periods use the hourly and daily figures, which stay.

The change log grows by what people change. The figures are for **Change log
detail** on *Changes*, the default; it is kept for two years.

Keep backups on [another machine](backup-restore.md). Seven of them at Large are more than
200 GB.

## PostgreSQL on its own server

One server is fine up to Large. Think about a second one when:

- you are past Large in people or checks
- the database is many times larger than the memory, and pages wait for the disk
- somebody else runs your databases anyway

Give it half of the vCPU and memory, and fast disks. Keep the two servers in the same
network: a page asks the database many small questions, and every
millisecond between them counts for each one. Point `DB_HOST` at it in `.env`. Before you raise the web
or background workers any further, check
[`max_connections`](../reference/settings.md#persistent-connections).

## How this was measured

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

Not in it: the two slow spots named at the top, checks that time out, which hold a worker longer, slow networks, scripts and
the assistant.
