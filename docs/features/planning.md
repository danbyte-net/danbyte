---
icon: lucide/square-kanban
---

# Planning

Under **Organization → Planning** you see all work that is coming: planned changes, tasks, deliveries and maintenance, with the late ones first.

| To | See |
|---|---|
| Prepare a change now and make it later | [Planned changes](planning/changes.md) |
| Divide work on a board | [Boards and tasks](planning/boards.md) |
| Prepare many changes that belong together | [Change sets](change-sets.md) |
| Announce work that stops something | [Maintenance](maintenance.md) |
| Use the API | [Planning API](../reference/api/planning.md) |

## The list {#planned}

**Planned** lists by date:

| Kind | Its date |
|---|---|
| Planned change | Its own, or the due date of its task |
| Delivery | The day it is expected |
| Maintenance | The day it starts |
| Task | The due date |

What has no date is at the end. Filter by kind, site, person and date, or turn on **Late only**. You see only what you can view, and only that of your
[working site](../access/working-site.md) if you picked one.

The same list is on the **Planning** tab of every object, for that object alone. On a site, it has everything planned there. The dashboard has it as
**Planned at my sites**.

## Calendar {#calendar}

**Organization → Calendar** shows the same as a **Month**, **Week** or **Day**, together with milestones and
[change sets](change-sets.md). Every week has its number.

- Drag a task or a milestone to another day. You need *change* on tasks.
- **Add task** adds one on the day you picked.
- **On-call** shows who is on call, for the teams you may see. Click a turn to open it on the [on-call](../monitoring/on-call.md) page.
- A board at the top shows only its tasks, milestones and changes. Maintenance and change sets always stay, because they matter to everyone.

### In your own calendar {#ical-feed}

Outlook, Google and Apple can show it too. Make an [API token](../reference/api.md#authenticating) for this only, and subscribe to:

```
https://danbyte.example/api/planning/calendar.ics?token=<token>
```

Add `&days=60` for how far ahead, or `&board=<id>` for one board.

!!! warning
    The token is in the address, and whoever has the address can read your calendar. To stop it, revoke the token.

How it works inside: [Planning and change sets: how it works](../architecture/planning.md).
