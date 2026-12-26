---
icon: lucide/chart-line
---

# SLAs: analysis and reports

## Find where the down time came from {#analysis}

Open the SLA. On **Overview**, choose the time, and on the left the members, sites or checks you want to see. All charts
follow.

![The analysis of an SLA: availability, coverage, budget left, and a bar for each day against the target](../../assets/monitoring/sla.png)

| Chart | Answers |
|---|---|
| **Availability over time** | Which day was bad. Click a day for its hours |
| **Error budget** | Will it last? The dashed line would use it up exactly |
| **Where the down time went** | Which member, group, site or check. Click a row to see only that |
| **When outages happen** | Which weekday and hour, such as every night during the backup |
| **Incident lengths** | How long outages last |
| **Members by check**, **Members over time** | Each member. Click a name for its checks and outages |

The pills at the top are the last twelve periods. The time can be up to 400 days, or 45 days by hour.

## Say why it happened {#incident-follow-up}

On the tab **Incidents**, press the button on a row and fill in:

| Field | |
|---|---|
| **Cause** | From your own list, under **Setup → Incident causes…**. It starts empty. Useful ones are carrier, power, hardware, change and customer |
| **Ticket** | A link |
| **Note** | Stays in Danbyte. It isn't in reports |
| **Disputed** | You and the customer don't agree |

This never changes the figure. To take the time out, add an [exclusion](rules.md#exclusions). **Down time by cause**
adds it up.

An outage over the end of a period is two incidents, one in each.

## Reports {#reports}

Choose a period and download it as **PDF** or **CSV**. It has the figure, the budget, the rules, each day, each member
and each incident. **Email report** sends it.

| To send it by itself | Do this |
|---|---|
| When a period is final, seven days after its end | Enter **Report recipients** on the form |
| Each week or month | Add one on the tab **Schedules** |
| For all SLAs together | Press **Reports → Schedules…** on the page SLAs |

A schedule that couldn't be sent says **Failing** with the reason, and is tried again.

A report by email always has all members and the credit. So to set one up you need *change*, *view credits*, and to see
all members.

**Metrics** downloads the figures of every period as CSV or JSON, for your own spreadsheet.
