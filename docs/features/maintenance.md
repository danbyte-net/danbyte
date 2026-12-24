---
icon: lucide/wrench
---

# Maintenance and outages

Write down work that will stop something, and outages while they last. Danbyte then holds back the alerts of the devices they touch and leaves the time
out of your SLAs. Find them under **Organization → Maintenance**.

## Plan maintenance {#events}

1. Open **Organization → Maintenance** and add an event.
2. Choose maintenance or outage.
3. Pick the **Provider** and its reference, if it comes from one.
4. Set the start and end, and the **Status**.
5. Save, and press **Mark impact** to add what it touches: devices, circuits, sites, prefixes, power or cooling.

You need *add* on maintenance events. An outage can be open, with an estimated time for the repair (**ETR**).

Each object gets a level: no impact, reduced redundancy, degraded or outage. Its page then shows the event at the top.

You can also start from what will stop. **Plan maintenance** is on:

- the **Affected** tab of a power panel, power feed, cooling source or cooling feed
- **What if this fails?** on the **Dependencies** tab of a device

The event then has everything that goes down with it.

## What each status does {#statuses-come-from-the-catalog}

The statuses are in your [catalog](catalogs-and-settings.md#statuses). Two switches on a status decide what it does:

| Switch | Does | On from the start |
|---|---|---|
| **Suppresses alerts** | Holds back the alerts of the devices it touches | *Confirmed*, *In progress*, and all open outages |
| **Closes the event** | The event is over | *Completed*, *Cancelled*, *Rescheduled*, *Resolved* |

!!! warning "Tentative holds back nothing"
    Set the event to *Confirmed* before the work begins, or you will get the alerts.

### Alerts {#alert-suppression}

- Alerts are held back only for the devices you marked. Without a device, nothing is held back.
- They are still recorded, but not sent. Danbyte makes a [silence](../monitoring/alerts.md#silences-and-maintenance-windows) for them, and ends
  it with the event.
- With [Zabbix](../monitoring/zabbix.md#maintenance-windows) or [PRTG](prtg.md), the hosts can be paused there too.

## Work that repeats {#repeating-windows}

Set **Repeat** to **Daily** or **Weekly**, for example for a patch night.

| Field | Worth knowing |
|---|---|
| **From**, **To** | From 5 minutes to 24 hours. If **To** is earlier than **From**, it ends the next morning |
| **Time zone** | 21:55 stays 21:55 when the clock changes |
| **Valid from**, **Until** | Empty **Until** goes on until you change it |

An outage can't repeat.

## From the emails of your providers {#ingesting-provider-notifications}

A script can read the emails and add the events through the [API](../reference/api/maintenance.md#ingest). A new email about the same work changes the same
event. `contrib/provider-notices/ingest_mail.py` is an example that reads a mailbox.

## Many at once

Tick events for **Export**, **Edit** (status and description) and **Delete**. Deleting an event also ends its silence.

They are also on the [calendar](planning.md#calendar).
