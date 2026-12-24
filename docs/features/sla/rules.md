---
icon: lucide/calculator
---

# SLAs: what counts

These are on the SLA's form, or on its tabs **Members**, **Check groups** and **Exclusions**.

## Periods {#periods}

A month, quarter or year of the calendar, or the last 7, 30 or 90 days.

| State | Means |
|---|---|
| Open | Now |
| Closed | It has ended. For seven days you can still add exclusions |
| Frozen | Final. Nothing changes the figure any more |

**Counts from** leaves out what was before a date.

## Service hours and holidays {#service-hours-and-holidays}

Turn off **Around the clock** to choose hours, such as Monday to Friday 08:00 to 17:00. Nothing outside them counts.

For holidays, make a calendar under **Setup → Holiday calendars…** on the page SLAs, and pick it under **Holidays**.

- Click a day to make it a holiday. **Every year** repeats it on the same date.
- **Import** takes a list of dates, or an `.ics` file. Holidays that move, such as Easter, must be added for each year.
- A calendar can have 1,000 days.

## What each status counts as {#counting-rules}

| Status | Counts as | You can change it to |
|---|---|---|
| Up | Up | |
| Degraded | Up | Down |
| Down | Down | |
| Stale: down for a long time | Down | Not measured |
| Unknown, skipped | Not measured | Down |

Change **Down for long counts as** only if a contract says so. A host that is down for days then stops counting.

- Time when [nobody could look](../monitoring.md#not-measured), such as when an Outpost had no connection, is never
  measured.
- **Ignore outages under** leaves out short outages, in seconds.
- **Exclude planned maintenance** leaves out [maintenance](../maintenance.md) of the member. Outages in the calendar
  always count.

A change counts for the open period at once. Closed ones keep the rules they had. The tab **Revisions** shows what
changed.

!!! note "SLAs made before 0.22"
    They counted *stale* as not measured. Such an SLA keeps that for its current period and changes with the next one.
    The page shows both figures until then. To keep the old rule, edit it and choose **Not measured**.

## Take time out {#exclusions}

On the tab **Exclusions**, add a time with a reason, for the whole SLA or one member. It is for example a test the
customer asked for. A frozen period can't be changed.

## Members and check groups {#check-groups}

A check group is a class of equipment with its checks, for example *Access switches* with ping. Make another group for
equipment with other checks.

| Setting | |
|---|---|
| **Addresses** | The primary address, or every address of a device |
| **Checks** | Which count. One can be shown without counting |
| **Checks combine as** | **All must pass**: down when one is down. **Weighted**: an average |
| **Devices join by selector** | All devices of a site, role, type, platform, tag or name. All that you fill in must match |

- An address without a check isn't counted, so you can add a large prefix.
- Removing a member doesn't change the periods it was in.
- A member without an address isn't measured. It lowers the coverage and never counts as down.

!!! note "A selector counts from the start of the period"
    A device that matches later is counted for the whole period, also for last month while that isn't frozen. To count
    one only from today, add the device itself.

### Circuits {#circuits}

A circuit is measured on the addresses of the interfaces at its ends. Better is the far end: enter the provider's
gateway as **Monitor address**. Without a cable or an address there is no data.

### Stacks {#switch-stacks}

In a stack often only the master has an address. Danbyte then counts the stack once, on that address, and the row says
*via* the other members. If each member has its own address, each counts.

### Equipment that backs each other up {#redundancy}

Give two members the same **Redundancy group**, such as `fw`. They then only count as down while both are down.

**Members combine as** says how all of them make one figure:

| Choice | |
|---|---|
| **Average** | Of all members |
| **Worst member** | The lowest one |
| **All must be up** | Down while any is down. For a service that needs all its parts |

An example: *Internet at Aarhus* is a circuit and two firewalls. Put the firewalls in one redundancy group and choose
**All must be up**. One firewall may fail. The circuit may not.

### An address gets a new host {#resetting-an-address}

[Reset the availability](../monitoring.md#excluding-an-address) of the address, and the SLA counts it from then on. You
need *change* on the SLA too. Frozen periods don't change.

## Speed {#latency-objectives}

Under **Latency objectives** you promise how fast it answers, such as *99 % of pings within 20 ms*. Each has its own
budget and state, and is measured around the clock, also outside the service hours.

It doesn't change the state of the SLA unless you tick **Objectives count in the state**.

**p95 latency alert** only sends a message.

## Credits {#service-credits}

If you owe the customer money for a miss, add **Tiers**, such as *below 99.9 % → 10 %* and *below 99.5 % → 25 %*. The
lowest one that is met counts. With **Fee per period** and **Currency** you see the amount.

## Templates {#templates}

A template holds these rules for many SLAs, such as *Gold*. Make them under **Setup → SLA templates…** and pick one when
you add an SLA.

A change in the template doesn't change its SLAs. They say **Differs**, and **Sync** copies the rules after showing you
what changes.
