---
icon: lucide/locate
---

# Address discovery

Danbyte can ping your prefixes now and then and add the addresses that answer. It only pings. To read what runs on a host, see
[Discovery](../features/discovery.md).

## Turn it on

1. Open **Monitoring → Settings → Discovery** and turn on **Find new addresses**.
2. Turn on **Auto-discover** on a prefix. It also covers the prefixes inside it, in the same VRF. Or turn on **For all prefixes**.

| Setting | Default |
|---|---|
| **Largest prefix** | `/22`. Larger prefixes are skipped |
| **Every (minutes)** | 30 |

New addresses get the status *Auto-discovered*, so that you can go through them. Only IPv4 is scanned, and never an address under
**Policies → Prefix deny**.

To scan now, press **Discover now** on the prefix.

## When it doesn't run

The button on the prefix says when the next scan is. When it can't run, it says why:

| It says | Do this |
|---|---|
| off in settings | Turn on **Find new addresses** |
| no addresses | Turn it off for this prefix. There is nothing to scan |
| prefix too large | Raise **Largest prefix**, or scan the prefixes inside it |
| not allowed | Change the range under **Policies → Prefix deny** |
| Outpost not connected | Look at the Outpost under **Monitoring → Engines** |
| not on this Outpost | An Outpost reached over SSH can't discover |
| Outpost too old | Update it. It needs 0.3 or later |
| scheduler not running | [Start it](../getting-started/run-the-server.md#scheduler-not-running) |
| job is off | [Turn it on](../features/jobs.md#switch-a-job-on-or-off) |
| last run failed | Read the message under **Jobs** |

Behind an [Outpost](outposts.md), the Outpost does the scan, when it next asks for work. If it isn't connected, the scan waits for a day.

## Delete old addresses {#stale-cleanup}

With **Delete old addresses** on, an address that hasn't answered for 30 days is deleted. Change it with **Not seen for (days)**.

!!! warning "Only addresses that were discovered are deleted"
    An address that somebody added by hand is never deleted. Nor is one that is excluded from monitoring.
