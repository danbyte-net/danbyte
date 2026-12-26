---
icon: lucide/monitor-check
---

# Zabbix: how it works

How [Zabbix](../monitoring/zabbix.md) is built, and why. For developers of Danbyte. The modules are in `zabbix/`. What
it shares with PRTG is on [External monitors](external-monitors.md).

| Module | What it does |
|---|---|
| `client.py` | The JSON-RPC API |
| `driver.py`, `checker.py`, `severity.py` | Answers `zabbix` checks |
| `status.py` | Reads problems and reachability for the panel |
| `matching.py`, `provision.py`, `templates.py`, `interfaces.py` | Pairs, and works out what to write |
| `adopt.py`, `facts.py`, `maintenance.py`, `acks.py` | One feature each |
| `sync_tasks.py` | The jobs |

Zabbix is a monitoring *engine*, not a mode. It is chosen per device, location, prefix and site like an Outpost. An
engine is linked to its connection by hand, so a second Zabbix can never answer for the first.

## Reading

- Unknown is never down. A host that Zabbix doesn't know, has disabled or has in maintenance isn't measured, and that is
  all we can say.
- Two hosts with one address give no answer. Picking one would hide the question behind a likely answer.
- Problems and reachability come from the call that reads the status, so they cost nothing extra. The panel's own read
  (`status.py`) is two calls per pass.
- A failed call doesn't mark the engine as seen, so a Zabbix that is down still raises the alarm of its engine.

## Writing

Reading somebody's monitoring is one decision and writing to it is another. Every write has its own switch, off from the
start, and each job looks at the switches again when it runs.

**Review** and **Auto** use the same pass. What runs by itself is exactly what you would have approved.

| Rule | Why |
|---|---|
| A wrong pair is worse than none | Nothing later would notice that one host's problems show on another device. A missing pair can be seen |
| Address before serial number before name | The serial number survives both a new name and a new address. Names are used again |
| Templates by technical name, never by id | An id means nothing on the next Zabbix |
| Only add templates, groups and interfaces | One that was added by hand belongs to that user |
| No proposals when the list of hosts can't be read | We can't say that a host is missing when we couldn't see |
| Only fields that differ are sent | |
| A login is written only where the macro is missing | A secret macro is never given back, so *is it there* is the only question we can ask |

The beat runs every minute, and queues only the connections whose interval has passed. A failed pass is stamped too, so
a broken connection waits for its interval.

## Maintenance periods {#maintenance}

Danbyte compares with what it last wrote, not with Zabbix. A period that somebody changed there stands. One that was
deleted is written again.

- The name of a period is the event's name and the first eight characters of its id. Zabbix keeps names unique. So a
  pass finds its own period again when the id was lost, and takes it over.
- A pass holds a lock in the database for its connection. The timer, an edit and **Sync** never write at the same time,
  and Postgres frees the lock if a worker dies.
- Zabbix has one fixed time of day in its server's zone, and its API doesn't say which zone. The start is worked out for
  the next time the event happens, on each pass. Where the two zones change their clocks on different days, the period
  then follows within one interval.

## Not built {#not-yet}

Comparing interfaces. Zabbix has no object for a host's ports, so the list would have to be put together from discovered
items, the heaviest read there is. It could also only work one way: templates leave ports out, so a missing one means
nothing.

## Tests

`zabbix/tests_*.py`.
