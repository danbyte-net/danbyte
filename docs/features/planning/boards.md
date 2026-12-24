---
icon: lucide/list-todo
---

# Boards and tasks

A board has columns, and tasks that move through them. A task can point to any object in Danbyte, so the work and the device are together.

## Start a board {#boards}

1. Open **Organization → Planning → Boards** and add a board.
2. It has four columns: *Backlog*, *To do*, *In progress* and *Done*. Change them as you like.
3. Press **+** at the top of a column to add a task.

Drag a task to another column. The faces at the top of the board show only the tasks of that user.

![A board with the columns Backlog, To do, In progress and Done, and a card for each task with its priority and due date](../../assets/planning/board.png)

### Columns {#task-statuses-columns}

Press **Add column** after the last one, or manage them for all boards under **Customize → Statuses → Task statuses**.

| Field | Meaning |
|---|---|
| **Weight** | A lower one is more to the left |
| **Semantic group** | What the column means, whatever its name. Tasks in *Completed* and *Cancelled* are closed |
| **Done** | The tasks are closed, and nobody is reminded of them |
| **Default** | New boards get this column |

A column with tasks can't be deleted.

## A task {#tasks}

Click a task to open it. Every value is changed where it is, and saved at once. **Open** shows it as a page that you can link to.

| Field | Worth knowing |
|---|---|
| **Assignees** | One or more users |
| **Team** | A group. While nobody in it has taken the task, it counts as a task of all of them |
| **Start**, **Due** | With a time if you like |
| **Milestone** | A goal on the board that tasks lead to. Deleting it keeps the tasks |
| **Linked objects** | The objects it is about. You can only link what you can view |
| Comments | Write `@name` to tell someone |

### From the object's page {#on-the-objects-own-page}

**Add task** on the **Planning** tab of an object makes a task that is linked to it. You need *add* on tasks and on task links.

When a linked task is late, the object's page says so to those who must do it. The **×** hides that, until the date is changed.

## Who is told {#personal-emails-the-bell-mentions}

The bell at the top tells you at once. An email comes too, unless you turn it off under
[**Preferences → Profile → Task emails**](../../reference/app-settings.md#prefs-task-emails).

| | When |
|---|---|
| Assigned to you | Someone gives you a task |
| New in your team | A task comes to your group, and nobody has taken it |
| New comment | On a task you made, work on or commented on |
| Mentioned | Someone writes your `@name` |
| Your work | Each morning at 06:45: what is late, due today or due this week. Only if there is something |
| Late planned change | Once, when a change you are responsible for is late |

**My tasks** on the dashboard lists yours, and the summary email has the planned work of everyone.
