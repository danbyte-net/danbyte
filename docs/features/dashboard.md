---
icon: lucide/layout-dashboard
---

# Dashboard

The dashboard is the first page. You choose the widgets on it: numbers, charts, maps, alerts and your own tasks. Click a number or a part of a chart to open the list behind it.

## Change it {#customizing-it}

1. Press **Edit layout**.
2. Drag a widget to move it, or its corner to change the size. The **×** removes it.
3. Press **Add widget** for more.
4. Press **Done**.

It is saved for your account. **Reset** goes back to the one you started with.

## Make more of them {#named-dashboards}

1. Click the title **Dashboard** and choose **All dashboards**.
2. Press **New dashboard** and type a name.
3. Choose **Who sees it**: only you, everyone in the tenant, or some groups.
4. Set the **Time frame** and how often it is refreshed.
5. Under **Scope**, pick sites, regions, roles, types, tags or SLAs to show only those.

Only the owner can change it. Others can **Duplicate** it. Everyone sees only what they can view, also on a shared one.

Some numbers don't follow the scope: VLANs, VRFs, cables, interfaces, BGP sessions and static routes.

**Sites** comes with Danbyte, for users with more than one site. It shows which [sites need attention](site-overview.md). Duplicate it to change it.

### Choose which one opens first {#what-opens-first}

Choose **Open as my dashboard** on the one you want. **Stop opening this one** goes back. Without a choice, you get the first of these:

1. the layout you made yourself
2. the one of [your group](permissions.md#good-to-know)
3. the one an administrator set for the tenant with **Set as new-user default**
4. the one from Danbyte

### On a screen on the wall {#tv-mode}

**TV** shows only the dashboard. To change between several, open this address, with the ids of the dashboards and the seconds for each (at least 10):

```
/dashboards/<id>?tv=1&cycle=<id1>,<id2>,<id3>&every=60
```

## Widgets {#reading-the-dashboard}

| Group | Widgets |
|---|---|
| Overview | Inventory, bookmarks, the latest changes, recent prefixes, devices and addresses |
| Addresses | IPs by status and role, public and private, prefixes by family and status, the fullest prefixes |
| Devices | By status, type, site and manufacturer, support coverage, vulnerabilities |
| Monitoring | Reachability, availability, latency, alerts, flapping, status history of up to twelve objects |
| SLA | One SLA with its budget, all SLAs, availability by group, slowest against normal, coverage, maintenance |
| Sites | By risk, needs attention, arriving equipment, fullest sites |
| Certificates | Health, expiring, expired |
| Maps | The site map and one floor plan. **Color by risk** colors the sites by risk. On the floor plan, a click keeps the popover open, and its **Details** opens the plan |
| PRTG | One sensor, and all sensors with an alarm |
| Your work | My tasks, planned at my sites |

- The fullest prefixes are those with the highest percentage in use. Containers and large IPv6 prefixes have none, so they are not in it.
- The figures of monitoring are at most five minutes old. So are the fullest prefixes after an import.
- In the bar of an SLA, a white mark shows how much of the period has passed. If the bar is past it, the budget is used too fast.
- A widget with *No access* shows something you can't view.

Use the API: [Dashboard API](../reference/api/dashboard.md).
