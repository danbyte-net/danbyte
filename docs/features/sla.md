---
icon: lucide/badge-check
---

# SLAs

An SLA says which availability you promise, for which equipment and hours. Danbyte measures it from your checks and
tells you when you are about to miss it.

| To | See |
|---|---|
| Set hours, holidays, what counts as down, redundancy and credits | [What counts](sla/rules.md) |
| Find out where the down time came from, and send reports | [Analysis and reports](sla/reports.md) |
| Use the API | [SLA API](../reference/api/sla.md) |

## Make your first SLA {#your-first-agreement}

The equipment must already have [checks](../monitoring/checks.md). An SLA only reads their results.

1. Open **Monitoring → SLAs** and press **Add agreement**.
2. **Agreement**: enter a name, who it is **Provided for**, a **Target** such as 99.9 and a **Period** such as Month.
3. **Members**: pick the devices, stacks, VMs, addresses, prefixes or circuits. With a device role or type, devices join
    and leave by themselves.
4. **Checks**: tick the checks that count. With none ticked, all count.
5. Press **Create**.

The figure is there at once, and is worked out again every 15 minutes. Everything else has a default. **All settings**
shows all of it on one form.

You can also add a device from its own page, or many from the list of devices, with **Add to SLA**.

## Read the figure {#the-figure}

A target of 99.9 % for a month of 30 days allows 43 minutes of down time. That is the *error budget*.

| Figure | What it is |
|---|---|
| **Availability** | The time up, out of the time up and down |
| **Coverage** | How much of the time was measured at all. A high availability with a low coverage says little |
| **Budget left** | How much more down time you can have |
| Burn rate | How fast the budget is used. Above 1 it is gone before the period ends |
| Forecast | Where the period ends if it goes on like the last seven days |

| State | Means |
|---|---|
| *On target* | All is well |
| *At risk* | Three quarters of the budget are used, or it is below **At risk below** |
| *Breached* | Below the target |
| *No data* | Nothing was measured |

An example: with 35 minutes down after 25 days, 99.90 % is still reached, but 81 % of the budget is used. The state is
*At risk*.

## Get a message in time {#alerts}

Pick **Alert channels** on the SLA's form. You get each message at most once per period.

| Message | When |
|---|---|
| **SLA breached** | Below the target |
| **SLA at risk** | The state is *At risk*, or the burn rate is above **At risk above burn rate** |
| **SLA coverage low** | Less was measured than **Coverage alert below**. Not in the first tenth of the period |
| **Latency objective breached**, **p95 latency above the alert** | It answers too slowly. See [Speed](sla/rules.md#latency-objectives) |

### Burn-rate alerts {#burn-rate-alerts}

These warn you while an outage is using up the budget, and tell you when it is over. Two are on from the start:

| Rule | Warns when | It then takes |
|---|---|---|
| **Fast** | The budget burns 14.4 times too fast, over the last hour and the last 5 minutes | An hour to use 2 % of a month's budget. Look at it now |
| **Slow** | 6 times too fast, over 6 hours and 30 minutes | Six hours to use 5 %. Look at it today |

The message that it is over doesn't come while a member is still down or while nobody can look.

## Where you see it {#on-lists-and-object-pages}

- **Monitoring → SLAs** has all agreements, with how many of the last twelve periods met the target.
- The lists of devices, stacks, VMs, addresses, prefixes, circuits, sites and clusters have a column **SLA**. If an
  object is in several, you see the one that is furthest below its target.
- The column **Availability** beside it is the plain availability, also without an SLA. Choose the time above the list.
- A device's **Checks** tab has its agreements.

## Permissions {#who-sees-what}

| To | You need |
|---|---|
| Work with agreements, members, exclusions and follow-up | **SLA agreements** |
| Work with holidays, causes and templates | A permission of their own for each |
| See what a miss costs | *view credits* on SLA agreements. Only administrators have it from the start |

A user limited to some sites sees a figure of only the members they may view, with a note on how many are left out.

How it works inside: [SLAs: how it works](../architecture/sla.md).
