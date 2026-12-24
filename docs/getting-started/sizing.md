---
icon: lucide/gauge
---

# Sizing

How big a server Danbyte needs. Everything runs on one server, also the database.

## Choose a size

Take the first column where all your numbers fit.

| | Small | Medium | Large |
|---|---|---|---|
| People working at the same time | 5 | 25 | 100 |
| Devices | 500 | 5,000 | 25,000 |
| IP addresses | 5,000 | 50,000 | 250,000 |
| Checks, every 5 minutes | 1,000 | 10,000 | 50,000 |
| **vCPU** | **2** | **6** | **16** |
| **Memory** | **4 GB** | **8 GB** | **16 GB** |
| **Disk** (SSD), for a year | **30 GB** | **120 GB** | **500 GB** |

- Not sure? Start with the smaller one. You can add vCPU, memory and disk later.
- Backups need their own space, on [another machine](backup-restore.md).

Then set the number of workers. They do the work behind the pages.

| Size | [Background workers](run-the-server.md#background-workers) | [Web workers](run-the-server.md#web-workers) |
|---|---|---|
| Small | 4 | As installed |
| Medium | 8, as installed. With Docker, set 8 | As installed |
| Large | 12 | 16 |

## Take one size bigger when {#what-makes-it-bigger}

- you check every minute instead of every 5 minutes
- you turn on SNMP polling for many switches, more often than once an hour
- you sync or import thousands of rows several times a day
- you keep check results for longer than 30 days

Or let an [Outpost](../monitoring/outposts.md) run the checks from another machine. Then this server has less to do.

## When it gets slow {#too-small}

| You see | Do this |
|---|---|
| Every page is slow and the CPU is full | Check less often, or add vCPU |
| Pages are slow, but the CPU isn't full | Add [web workers](run-the-server.md#web-workers) |
| Jobs wait on **Jobs → Queue**, but the CPU isn't full | Add [background workers](run-the-server.md#background-workers) |
| Services restart by themselves | Add memory |
| The disk fills up | Keep check results for fewer days, see below |

`top` shows how busy the CPU is, and `free -h` how much memory is left.

!!! warning "More workers don't help when the CPU is full"
    They make every page slower. Add vCPU first.

## Disk

Nearly all of the disk is used by check results. They are kept for 30 days.

| After a year | Small | Medium | Large |
|---|---|---|---|
| Database | 5 GB | 43 GB | 215 GB |
| Free space for an [upgrade](run-the-server.md#disk-space-for-upgrades) | 7 GB | 53 GB | 260 GB |
| One backup | 1 GB | 7 GB | 32 GB |

To use less, set `MONITORING_RESULT_RETENTION_DAYS` in `.env` to fewer days, for example 7. The database at Large is then about
80 GB. Graphs over months still work. See [Server settings](../reference/settings.md).

## The database on its own server {#postgresql-on-its-own-server}

You only need this above Large, or when someone else runs your databases.

1. Give the new server half of the vCPU and half of the memory, and fast disks.
2. Put it in the same network as Danbyte. A slow connection between them makes every page slow.
3. Set `DB_HOST` in `.env` to its address.
4. Check [`max_connections`](../reference/settings.md#persistent-connections) before you add workers.

How it works inside: [How the sizes were measured](../architecture/sizing.md).
