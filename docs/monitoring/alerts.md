---
icon: lucide/bell-ring
---

# Alerts

An alert opens when a check goes down, stale or degraded, and closes when it is up again. You find them under
**Monitoring → Alerts**. To get them by mail or chat, add a [channel](notifications.md).

Down and stale are critical and degraded is a warning, unless you add rules. When a check goes from down to stale it is the same alert, and nobody gets a second message. A check that is *unknown* never raises an alert.

## Handle an alert

- **Acknowledge** it to show that somebody is on it. Reminders and escalation stop. The alert stays until the check is up.
- **On call** says who [on call](on-call.md#mail) gets the next mail, and when. Click it for the mails so far.
- **Silence** it when you know about it, for example while you work on the device. See [Silences](#silences-and-maintenance-windows).

## Rules {#alert-rules}

A rule sets the severity for some alerts. Open the **Rules** tab and choose **Match check kinds**, statuses, tags on the address and a
prefix. All of them must match. Rules are tried in order and the first that matches is used.

### Rules for free ports

Under **Port utilization rules** you can be told when a device runs out of ports: when the share in use is at or above, or at or
below, a **Threshold (%)**, or when the device has no ports at all. Limit it to a device, a type or a role.

A rule sends one message when the limit is passed, and again only after it has been under it. See
[what counts as a port](../dcim/devices.md#what-counts-as-a-port).

## Silences and maintenance windows {#silences-and-maintenance-windows}

A silence stops the messages for some alerts for a time. The alerts still open and are marked *silenced*.

1. Open **Monitoring → Alerts → Silences** and add one.
2. Set when it starts and ends. A start in the future makes it a maintenance window.
3. Choose what it covers: check kinds, statuses, tags, a prefix or one address. Leave all empty to silence everything.

Planned work can silence the affected devices by itself. See [Maintenance & outages](../features/maintenance.md).

## One message for one failure {#root-causes}

When a core switch fails, everything behind it goes down too. With [device dependencies](../dcim/dependencies.md) recorded, you get one
message about the switch with the number of devices behind it, not one for each. The other alerts are open but marked *explained*, and
aren't sent.

- A device is explained when everything it depends on is down. When only one of two redundant switches is down, its alert is sent.
- An alert waits up to 60 seconds while Danbyte checks what the device depends on. Give core devices a short interval, so that they
  answer in time.
- When the switch is up again you get one message, with what is still down. Those alerts are then sent as usual.
- A device counts as down when a check on its primary address is down and none is up. A device that isn't monitored explains nothing.

See them under **Monitoring → Alerts → Root causes**. Tick **Show explained** to see the alerts behind them.

| Setting, under **Monitoring → Settings → Alerts** | |
|---|---|
| **Find the root cause** | On by default. Does nothing until dependencies are recorded |
| **Hold alerts for** | 60 seconds. At most 600 |
| **Always** or **Upstream not confirmed** | Hold every alert of such a device, or only while what it depends on hasn't answered |

## Hosts that go up and down {#flapping}

A check that fails 5 times within 30 minutes is **flapping**. You get one message about it. After that its changes and alerts aren't sent
until it is over.

It stays flapping until somebody presses **Confirm not flapping**, on the address, the device or under **Monitoring → Status → Flapping**.
This needs *change* on the address.

| Setting | |
|---|---|
| **Flapping after (failures)** and **Within (minutes)** | 5 and 30 |
| **End flapping automatically** | Off by default. Ends it after **Stable for (minutes)**, 30 |
| **Ignore flapping** on an address, or its status under **Never flapping with this status** | It is never marked as flapping |

## Fewer or more messages

These are under **Monitoring → Settings → Alerts**.

| Setting | What it does | Default |
|---|---|---|
| **Group alerts** | Sends one message when several alerts open at once | On, from 3 alerts |
| **Send reminders** | Sends it again while nobody has acknowledged it | Off, every 60 minutes |
| **Escalate old alerts** | Makes it critical and sends it again | Off, after 120 minutes |
