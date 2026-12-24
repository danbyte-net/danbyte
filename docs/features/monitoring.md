---
icon: lucide/activity
---

# Monitoring

Danbyte can check whether your addresses answer: with ping, or by asking a service such as HTTPS or SSH. The
result shows on the address, its prefix and its device, and in **Monitoring** in the menu. Checks run on your own
servers and need no internet access.

| To | See |
|---|---|
| Choose what to check, how and how often | [Checks and policies](../monitoring/checks.md) |
| Be told when something is down | [Alerts](../monitoring/alerts.md) |
| Send alerts to mail, chat or a webhook | [Notifications](../monitoring/notifications.md) |
| Let Danbyte find new addresses | [Address discovery](../monitoring/address-discovery.md) |
| Promise and measure an availability | [SLAs](sla.md) |
| Check a site the server can't reach | [Outposts](../monitoring/outposts.md) |
| Read certificates and their expiry | [Certificates](../monitoring/certificates.md) |
| Use the API | [Monitoring API](../reference/api/monitoring.md) |

## Start with one check {#set-up-a-check}

1. Open a prefix or an IP address and go to its **Monitoring** tab.
2. Press **Add check**.
3. Choose **New check**, or **Use existing** for one you have made before.
4. Pick the **Type** and fill in what it asks for, such as a port.
5. Save.

A check on an address runs within a minute. A check on a prefix covers every address in it, and starts within
five minutes. Press **Check now** to run it at once.

To cover all switches, or a whole site, use a [policy](../monitoring/checks.md#where-checks-apply) instead.

## What the statuses mean {#check-states}

| Status | Means |
|---|---|
| **Up** | It answers as expected |
| **Degraded** | It answers, but slowly or not as expected |
| **Down** | It doesn't answer |
| **Stale** | It has been down for a long time |
| **Unknown** | The check itself is wrong, for example a bad setting. It never raises an alert |
| **Skipped** | It isn't checked, because of the address's status or because it is excluded |

A check changes to down after a number of failures in a row (**Fall**), and to up after a number of answers
(**Rise**). Degraded shows at once. A down check becomes stale after 10 failed checks, unless you change it under
**Monitoring → Settings**.

You can give a status another name and colour. See
[Naming a monitoring check state](catalogs-and-settings.md#naming-a-monitoring-check-state).

## Where you see it {#reading-results}

| Page | What it shows |
|---|---|
| **IP address → Monitoring** | Each check with its last seven days and latency. Open a row for the graph and the last results |
| **Prefix → Monitoring** | Problems first, a square for each address, and every address with its checks {: #prefix-tab } |
| **Prefix → Overview** | The number of addresses in each status, and up to three problems {: #prefix-overview } |
| **Device → Overview** | The state across Danbyte, Zabbix and PRTG, and the three worst problems {: #the-monitoring-bar } |
| **Device → Checks** | One row for each monitored address, and the history |
| The lists of prefixes and devices | The worst status in the **Monitoring** column |

![The Monitoring tab of a prefix: two problems, a square for each address, and the table of addresses](../assets/screens/prefix-monitoring-light.webp#only-light)
![The Monitoring tab of a prefix: two problems, a square for each address, and the table of addresses](../assets/screens/prefix-monitoring-dark.webp#only-dark)

While you look at an address its results update as they arrive.

In the squares of a prefix, an outline is an address nothing checks. A large prefix has a square for each `/24`.

### The Monitoring menu {#the-monitoring-dashboard}

| Page | Use it to |
|---|---|
| **Status** {: #status } | See what is wrong now, what changed, and the trends. **History** has every status change |
| **Checks** {: #checks } | Find any check, with its availability and latency over the last seven days |
| **Alerts** | Handle [alerts](../monitoring/alerts.md), rules, channels and silences |
| **SLAs** | Follow [agreements](sla.md) |
| **Performance** {: #performance } | Compare availability and latency by site, role or type, and find what is slower than usual |
| **Discovery** | Read what runs on hosts. See [Discovery](discovery.md) |
| **Neighbours** | See [what the switches report](neighbours.md) |
| **Policies** | Choose what is checked where |
| **SNMP** | Set up [SNMP](snmp-discovery.md) |
| **Settings** {: #the-settings-tab } | Set the schedule, alerting and discovery for the tenant |
| **Engines** | Set up [Outposts](../monitoring/outposts.md) |

You see the pages your permissions allow. **Settings** and **Engines** need an administrator.

## Availability {#uptime-sla}

Availability is the time up divided by the time up and down. Degraded counts as up. Time that wasn't measured, such as
unknown or skipped, is left out and shown as **coverage**, so a check that didn't run never reads as 100 %.

Stale counts as down on every page, however long it lasts. An [SLA](sla.md#counting-rules) has its own setting for it.

| Data | Kept for |
|---|---|
| Each result | 30 days |
| Each status change | 365 days |
| Figures per hour | 30 days |
| Figures per day | Always |

An administrator of the server can change the first three. See
[Settings: monitoring](../reference/settings.md#monitoring). When you upgrade or start using Danbyte with results already
stored, `manage.py rollup_checks --backfill 90` builds the figures for the last 90 days.

A **spike** is an answer more than three times slower than usual for that check.

### Time when nobody could look {#not-measured}

Sometimes a check can't run: the Outpost lost its connection, Zabbix or PRTG can't be reached, or the scheduler on
the Danbyte server was stopped. That time is **not measured**, on every page and in SLAs. In the history it is grey, and
pointing at it says why, for example *Edge was not connected*.

A check only loses the time in which it should have run at least twice. A daily check loses nothing when an Outpost is
away for an evening. A few minutes, such as an upgrade, aren't counted either for a check every five minutes.

An Outpost can also run but be cut off from its own network. It then reports every host as down. Danbyte can't tell
the difference, so mark that time yourself: **Monitoring → Engines → Not measured**, with a reason. This is possible for
the time results are kept, and for the built-in engine too.

Danbyte notices this from 0.22 on. Time before that isn't changed.

## Stop checking an address, or start over {#excluding-an-address}

Both are on the address's **Monitoring** tab and need *change* on it.

**Exclude from monitoring** stops every check on the address, also those from a prefix or a policy. Its alerts close and
it is left out of all counts. The checks start again when you untick it. SNMP polls, discovery scans and Zabbix's own polling go on.

**Reset availability…**, in the **⋯** menu, starts the figures from now or from a date, for an address that has got a new
host. You must give a reason. The history stays, but isn't counted. Undo it with **Clear reset…**. When an SLA counts the
address, you also need *change* on that agreement.

Who did it and why is shown on the tab, and is in the change log and the journal.

## Related pages

- [Mail server and address of Danbyte](email.md)
- [Summary email](email.md#email-digest)
- [MAC addresses learned by switches](snmp-discovery.md#mac-tables)
- [Names from reverse DNS](../monitoring/checks.md#reverse-dns)

How it works inside: [Monitoring: how it works](../architecture/monitoring.md).
