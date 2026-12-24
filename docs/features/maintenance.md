---
icon: lucide/wrench
---

# Maintenance & outages

Danbyte tracks **provider maintenance windows** and **outages** as first-class
events (Organization → Work → Maintenance): what is happening, when, whose
ticket it is, and which of *your* objects it touches. Events show on the
[planning calendar](planning.md), can silence monitoring alerts for the
impacted devices while the window is open, and can be fed automatically from
provider notification emails through the ingestion API.

## Events

An event is either **maintenance** (planned work - a fiber splice, a carrier
line-card swap) or an **outage** (unplanned - reported, being worked). Both
kinds share the same record:

| Field | Meaning |
|---|---|
| **Kind** | Maintenance (amber wrench) or Outage (red zap). |
| **Status** | A row from your [Statuses catalog](catalogs-and-settings.md#statuses) - see below. |
| **Provider** | The carrier it came from; empty for internal work. |
| **Provider reference** | The provider's own ticket id (`MAINT-77031`). It is the dedup key for ingestion: re-delivering a revised notification updates the event instead of duplicating it. |
| **Starts / Ends** | The window. Maintenance always has an end; an outage may be open-ended. |
| **Repeat** | Maintenance only: **None**, **Daily** or **Weekly** on chosen days - see [Repeating windows](#repeating-windows). |
| **ETR** | Outages only: the estimated time to restore, while the real end is unknown. |
| **Raw email** | The original notification, kept verbatim next to what was parsed out of it. |

Tick rows in the **Maintenance** list - with the `change` or `delete` grant -
to reveal the bulk bar:

- **Export** downloads the selected events as CSV, Excel or JSON.
- **Edit** sets the **Status** or the **Description** on every selected event.
  A status is checked for each event as its own edit checks it, and starts or
  retires the event's alert silence the same way. The window, kind and impacts
  stay per event.
- **Delete** first shows what would happen, then deletes the events and the
  silences they drove.

## Statuses come from the catalog

Event statuses are **user-editable rows** in the shared Statuses catalog
(**Customize → Statuses**), available to the *Maintenance & outage events* type.
A fresh install (and every upgrade) seeds the two conventional workflows:

- **Maintenance**: Tentative → Confirmed → In Progress → Completed
  (or Cancelled / Rescheduled)
- **Outage**: Reported → Investigating → Identified → Monitoring → Resolved

Rename them, recolour them, or add your own - the *behaviour* of a status is
carried by two flags on the row, so it survives renames:

| Flag | Effect |
|---|---|
| **Suppresses alerts** | While an event carries this status, monitoring alerts for its impacted devices are silenced. Seeded on Confirmed, In Progress, and all active outage statuses - a *Tentative* window is a rumour and suppresses nothing. |
| **Closes the event** | The event counts as finished: it leaves the open list and the calendar's open count, and its silence is retired. Seeded on Completed, Cancelled, Rescheduled, and Resolved. |

## Impacts

Each event lists the objects it touches - circuits, devices, sites, prefixes -
with a level (*No impact*, *Reduced redundancy*, *Degraded*, *Outage*). You can
only mark impact on objects you can view, and the impact is site-stamped so
enhanced site separation keeps working after the fact.

**Mark impact** takes a type and a level, then a picker with checkboxes: tick
several objects and **Add** marks them all at that level. Objects already
marked are left out of the list. A refused object leaves the others marked,
and the toast says how many went through. Power panels and feeds and cooling
sources and feeds are types you can mark too.

### From a source or feed

Work on a power panel or feed, or a cooling source or feed, takes down what
it supplies. Its **Affected** tab ([Power](power.md#affected),
[Cooling](cooling.md#affected)) works that out - the feeds, the racks they
deliver to and the devices in them - and **Plan maintenance** opens a new
event with them as its impacts: the source and its feeds as *Outage*, each
rack and device *Outage* when nothing else feeds its rack, *Reduced
redundancy* when something does. The form shows what will be marked and lets
you drop it before saving; afterwards the impacts are edited as any others.

### From a device's dependents

A device's **Dependencies** tab has **What if this fails?**: the devices
that go down with it, or lose redundancy, through their
[dependencies](../dcim/dependencies.md). **Plan maintenance** there opens a
new event with the device as *Outage* and each of those devices at its
level. Several devices at once:
`GET /api/device-dependencies/impact/?device=<id>&device=<id>` answers the
same `impacts` list.

In the API a create takes the same `impacts` list `ingest` takes - what
`affected/` or a device's `impact/` answers - and writes them in the same
transaction: an object you may not view refuses the whole create.

## Repeating windows

Part of an estate that powers off every night, or a weekly patch window, is
one event with a rule rather than an event per night. Set **Repeat** to
**Daily**, or **Weekly** and pick the **Days**, then:

| Field | Meaning |
|---|---|
| **From / To** | The time of day each occurrence starts and ends. A **To** at or before **From** is the next morning: 21:55 to 07:00 runs overnight. At most 24 hours, at least 5 minutes. |
| **Time zone** | The zone those times are read in. Starts as the zone you see times in; the event keeps it. Blank over the API takes the tenant's display time zone. |
| **Valid from / Until** | The span the rule runs in. **Until** may stay empty: the window repeats until somebody changes it. An occurrence already running when the span starts, or still running when it ends, is cut there. |

The event reads *Every day 21:55-07:00 until 27 Nov* in the list, on its
page and on the object panels. Times are wall-clock times: 21:55 stays 21:55
when the clocks change, and the duration is elapsed time, so the night the
clocks go back ends an hour early on the clock. A start that falls in the
hour the clocks skip runs just after it.

Danbyte stores the rule, never a row per occurrence, and every reader asks
the same occurrence generator:

- **Alert suppression** - the event's silence is the occurrence open now or
  the next one, and moves on to the next a minute after one ends; once the
  rule has run out the silence is retired.
- **SLA** - only the occurrences are excused, never the hours between them.
- **Calendar** and the **iCal feed** - each occurrence is its own entry.
- `active_at=` on the API - an event counts only inside an occurrence.
- **Zabbix** - one maintenance period with a daily (`timeperiod_type` 2) or
  weekly (3, `dayofweek` bits) time period, active from **Valid from** to
  **Until**. Zabbix reads the start time in the Zabbix server's own time
  zone: set the connection's **Server time zone** and Danbyte converts it,
  or leave that blank and give the event that zone. See
  [Zabbix maintenance windows](../monitoring/zabbix.md#maintenance-windows).
- **PRTG** - each occurrence pauses the devices, as a one-off window does.

An outage never repeats. Turning **Repeat** back to **None** drops the rule.

## Alert suppression

Danbyte already has the "expected downtime" primitive -
[Silences](monitoring.md). A maintenance event does not grow a rival mechanism;
it **owns a silence**:

- When an event enters a status that *suppresses alerts* **and** has at least
  one impacted device, Danbyte creates a silence matching exactly those
  devices, mirroring the event's window.
- Alerts for those devices are still tracked during the window - just not
  delivered.
- An open-ended outage keeps a rolling one-day silence that each update pushes
  forward; an ETR bounds it when known.
- A [repeating window](#repeating-windows)'s silence covers one occurrence at
  a time.
- Closing the event (or removing all device impacts) retires the silence.
  No device impacts ever means no silence - a blanket mute is never implied.

## On the objects it touches

A device, circuit, power panel or feed, or cooling source or feed named in
an open event shows a **Planned maintenance & outages** panel at the top of
its Overview - the reverse of the event's impact
list, so "is there a window on this box?" is answered where the operator
already is. The panel disappears when nothing is planned.

## On the calendar

Events overlapping the window appear on the planning calendar for **every**
board - provider maintenance matters to everyone's schedule, so the board
filter deliberately does not hide them. The header counts open events
separately from tasks, milestones and planned changes.

Events not over yet are also on the [Planned](planning.md#planned) list,
on the day they start, and on the Planning tab of the objects and sites they
touch.

## iCal feed

`GET /api/planning/calendar.ics?token=<api token>[&days=60][&board=<id>]`
serves the same window as the calendar page - tasks, milestones, planned
changes and events - as an iCalendar feed Outlook/Google/Apple can subscribe
to. Calendar clients cannot send an `Authorization` header, so the feed takes
a normal Danbyte **API token** as `?token=`, validated exactly like the header
form (hash lookup, expiry, active user, `task:view` RBAC). Use a dedicated
token for a subscription: it rides in a URL, and revoking it kills just the
feed.

## Ingesting provider notifications

Parsing carrier emails stays outside Danbyte - any parser that can normalise a
notification can POST it in:

```
POST /api/monitoring/maintenance-events/ingest/
Authorization: Token <api token with maintenanceevent add+change>

{
  "provider": "carrierone",            // slug or id - must already exist
  "external_ref": "MAINT-77031",       // required: the upsert key
  "kind": "maintenance",
  "status": "confirmed",               // catalog slug or name
  "name": "Fiber splice, span DK-31",
  "starts_at": "2026-08-20T22:00:00Z",
  "ends_at":   "2026-08-21T02:00:00Z",
  "raw_email": "…the original notification…",
  "impacts": [                          // optional; replaces the event's set
    {"object_type": "circuit", "object_id": "…", "level": "degraded"}
  ]
}
```

- `(provider, external_ref)` is the identity: the first delivery answers
  `201`, a re-delivery updates the same event and answers `200`.
- Ingestion **never invents catalog rows**: an unknown provider or status is a
  `400` - add it under **Circuits → Providers** or **Customize → Statuses** first.
- Impact rows pass the token's own view RBAC per object, and the silence is
  resynced after every ingest. A site-limited token replaces only the impacts
  on objects it may view; another site's impacts on the event stay.
- An event, and the impacts list, show only the impacts on objects the reader
  may view. Editing or deleting an impact checks its object again.

### The reference parser

`contrib/provider-notices/ingest_mail.py` in the repository is a working,
stdlib-only starting point: it polls an IMAP mailbox (or takes one `.eml` via
`--file`, the development loop), runs each mail through per-provider parser
functions, and POSTs the result here - original mail preserved in
`raw_email`, carrier circuit ids mapped to Danbyte circuits. Adding a
provider is one function returning the payload above; everything else -
dedup, statuses, silences, RBAC - is the endpoint's job. Run it from cron or
a systemd timer; unparsed mail is left unread for the next pass.

## API

| Endpoint | Purpose |
|---|---|
| `GET/POST /api/monitoring/maintenance-events/` | List and create - a create may carry `impacts`, as `ingest` does. A repeating window sets `recurrence` (`""`, `daily`, `weekly`), `recurrence_weekdays` (0 = Monday), `recurrence_start_time` (`HH:MM`), `recurrence_duration` (minutes) and `timezone`; `recurrence_summary` is read-only. Filters: `kind`, `status` (id or slug), `provider`, `open=1`, `active_at=<iso>`, `object_type=&object_id=` (events touching that object) |
| `PATCH/DELETE …/{id}/` | Update (resyncs the silence) / delete (retires it) |
| `POST …/ingest/` | Upsert from an external parser (above) |
| `POST …/bulk-update/` | `maintenanceevent.change`; `{ids, fields}` with `status_id`, `description` (resyncs each silence) |
| `POST …/bulk-delete/` | `maintenanceevent.delete`; `{ids, dry_run}` (retires each silence) |
| `GET/POST /api/monitoring/event-impacts/` | Impacts; `?event=` or `?object_type=&object_id=` for the reverse "what maintenance touches this circuit?" |
| `GET /api/planning/calendar.ics` | The iCal feed |

Everything is tenant-scoped, default-closed, and audited; events use the
`maintenanceevent` RBAC type and impacts `eventimpact`.
