---
icon: lucide/square-kanban
---

# Planning boards

Planning gives Danbyte a lightweight ticket board wired straight into your
inventory: kanban boards whose tasks can **link any Danbyte object** - a device,
prefix, IP, circuit, site, certificate - so the work and the thing it's about
live on the same page. Find it under **Organization → Planning**: it opens on
**Planned**, everything coming up in one list, with **Boards** and the
org-wide **Calendar** beside it.

A change can be planned **without a task**: tasks are for discussing and
dividing work, never required. New equipment is a device with a planned
status; a change to something that exists is a planned change.

## Boards

A board is a kanban surface for a team or a purpose ("DC migration", "Daily
ops"). Create as many as you need; each is tenant-scoped and RBAC-controlled
like every other object (`planning.board` and friends in the permission model).

A new board starts with four columns - **Backlog, To do, In progress, Done** -
as a working starting point. They're ordinary editable status rows, not fixed
workflow: rename, recolor, reorder or replace them.

Boards themselves are editable too: the pencil next to the board name (or the
row actions on the Planning list) edits name, description, and **tags** - the
list gets a tag facet rail, search, and bulk delete.

## Task statuses (columns)

Columns are **status rows**, managed under **Statuses → Task statuses**
alongside every other status catalog. Each row has:

- **Name, color, weight** - fully yours; lower weights sort further left.
- **Semantic group** - `backlog / unstarted / started / completed / cancelled`.
  This is what Danbyte *means* by the column: "Completed" and "Cancelled" count
  as closed no matter what you name them. Statuses stay user-editable while the
  semantics stay machine-readable.
- **Done** - a tick box shorthand for the semantic group. Ticked, the column
  counts as closed: its tasks stop appearing in the daily "Your work" reminder
  email and the digest's planned-work section, even when their due date has
  passed. A finished task never nags.
- **Default** - columns flagged default become the template for **newly
  created boards**, replacing the built-in four (deduplicated by name, lightest
  weight first). With nothing flagged, new boards get the standard
  Backlog / To do / In progress / Done.

The page lists columns in one table, **grouped by name across boards** - four
boards sharing "Done" read as one row, not four duplicates. Saving a row
updates every board's copy in one go, and "Add status" can target one board or
all of them. Filter by board, semantic group, or done/not-done in the rail.
Columns can also be added straight from a board: the dashed **Add column**
rail after the last column, and removed there too - the
trash icon in a column header (an occupied column refuses; move its tasks
first).

A status that still has tasks can't be deleted - move them first.

## Assignees & teams

Assign a task to one or more people from the task sheet. The picker reads
`/api/planning/assignable-users/`, which lists the active accounts that can
work in **the current tenant** (the same list as the other
[people pickers](permissions.md#picking-people-outside-admin); superusers and
deployment admins see everyone) and is gated on *task* rights rather than
user-administration rights -
so an engineer who can edit tasks can assign them without also being able to
administer accounts. Email addresses are included only for callers who may
already read users. Where names are limited to
[people who share a site](../access/site-separation.md#names-of-colleagues),
the picker lists only those, and a hidden assignee shows as **Another user**
and stays on the task when you change the others.

The same picker also offers a **team** - the ITSM *assignment group*. A team
(any access group, e.g. *NOC*) is the queue the work sits in; the assignees are
the individuals actually doing it. A task can carry both: queued on *NOC*,
being worked by two named people. Unclaimed team work - queued on one of your
groups with no assignee yet - counts as *your* work everywhere "my tasks" is
asked: the dashboard widget, `?assignee=me`, and the daily reminder mail.

On the board, the faces of everyone with work on that board sit in the header:
click one to filter the board to their tasks, click **Unassigned** for the
orphans, click again to clear. The task count reads `3 of 12` while a filter is
active. Cards name their assignee (or say `3 assignees`) rather than showing
initials alone.

## Milestones

A milestone is a named target on a board that tasks roll up to - "Rack A
cutover", "Q3 audit". Open **Milestones** in the board header to create, rename,
recolor, redate or delete them; each row shows how many tasks point at it.
Assign one from the task sheet.

Deleting a milestone keeps its tasks - they simply lose the milestone. (A status
behaves differently: it can't be deleted while tasks still use it.)

## Tasks

A card carries a title, a markdown description (same subset as compliance
guides), a priority, **assignees**, tenant-wide colored **labels**, an optional
milestone, optional start/due dates - each refinable with an **optional
time** (set it next to the date; a timed single-day task draws as a block on
the calendar's hour grid instead of the all-day band) - and:

- **Linked objects** - attach anything Danbyte knows about via the same object
  picker custom fields use, including interfaces. **Link object** asks for a
  type, then opens that type's picker with checkboxes: tick several in the
  dropdown or in the advanced search and **Add** links them all at once.
  Objects already linked are left out of the list. Each link is checked on its
  own, so one refusal leaves the rest linked and the toast says how many went
  through. In the task sheet links are
  grouped by object type, deep-link to the object's detail page, and a linked
  **device also shows its front/rear faceplate** so "replace this switch" comes
  with a picture of the switch. Links are RBAC-gated: you can only link objects
  you can view, and a link can't be retargeted afterwards (delete and re-add).
- **Comments** - the shared Journal, exactly like the Journal tab on any detail
  page.

The card itself is meant to answer *what, which object, and when* without being
opened: priority and labels as badges, linked-object chips with their type icon
and real name, assignee avatars, and a schedule line that says how far off the
due date is (`Due today`, `Due in 3 days`, `2 days overdue`) next to the date
itself. "Today" is evaluated in **your effective display timezone** - the same
user → tenant → deployment resolution the rest of Danbyte uses - so an overdue
card is overdue by your calendar, not the server's.

Drag cards between columns - one small write per drop, so the board stays fast.
Click a card to open the detail sheet. The **+** in a column header (or the
dashed **Add task** row) quick-adds a task by title alone.

The sheet shows the task rather than a form for it. The title is the heading -
click it and type. Status, priority, assignees, milestone and the dates are
values you click to change, and each one writes immediately, the same single
small PATCH a drag between columns makes; there is no Save button. The
description is prose until you click into it, and commits when you click away
(`Esc` abandons an edit). Delete lives in the **⋯** menu.

**Open** takes the task to its own page - a back arrow returns you to the board.
The sheet is for a glance; a task carrying linked devices, planned changes and a
comment thread reads better as a page, with the properties in a rail beside the
content. The page has its own URL, so it can be linked to and bookmarked.

## On the object's own page

Every object detail page - a device, a prefix, a circuit - has a **Planning**
tab, just before Journal and Change log, for anyone who may view planned
changes, tasks, deliveries or maintenance. It lists, by date with late ones
first, the object's open planned changes, its open tasks (undated ones last),
the delivery it is in and the maintenance touching it - the [Planned](#planned)
list for one object. A site's tab holds everything planned at the site. The
count on the tab is the number of rows. `?tab=tasks`, the tab's old name,
still opens it.

**Plan a change** and **Add task** sit above the list; **Apply** and
**Cancel** act on a change in place, and ticking changes offers **Apply** for
all of them (see [Apply several](#apply-several)).

**Add task** creates a task already
linked to the object: a title, a board (the first board unless you pick
another), and optionally a due date and assignees. The task starts in the
board's leftmost open column, the list and the tab count update in place, and
the confirmation's **Open** goes to the new task. You stay on the object. The
button shows only to users who may add both tasks and task links - the link is
its own permission, and without it the task could be created but not linked.

**Overdue warning.** When a linked task is past due and not closed, an
*Overdue* row shows under the page header - only to the people whose work it
is: the task's assignees, or, for a task queued on a team and not yet claimed,
that team's members (the same rule as *My tasks*). Everyone else sees nothing.
A date-only task is due at the end of its day; a task with a due time is due at
that time, in the deployment's time zone.

The **×** hides the warning for you, on every device you sign in from. It stays
hidden only for that due moment: move the due date or time and, if the task
goes overdue again, it comes back. Hiding it changes nothing on the task.

## Planned

**Organization → Planning** opens on **Planned**: one list by date of

- open **planned changes**, on their date (else their task's due date),
- **deliveries** being prepared or on their way, on their expected day,
- **maintenance** and outage windows not over yet, on the day they start,
- open **tasks** with a date, on their due date (else start date),

with late ones first: a change or task past its date, a delivery on its way
past its expected day. Undated changes and deliveries come last. The rail
filters by **kind** (with a count each), **late only**, **site**, **person**
(**Me**, or anyone) and a **date** range; the filters live in the URL.

Each row is shown only to who may view it, by that kind's own permission - a
planned change also needs view on its object - and the list follows the
[working site](site-separation.md): rows at that site plus rows with no site
(a task linked to nothing at another site, a window touching no site). A
row's site is its object's site for a change, the destination (else the
origin) for a delivery, and the sites of a window's impacts. The person is a
change's responsible person (else its task's assignees), a task's assignees,
a delivery's responsible person; maintenance has none and drops out under a
person filter.

The list is paged on the server: one query orders and cuts the page across
the four kinds, then each kind on the page is read once, so it stays the same
number of queries with tens of thousands of rows.

The same list is the **Planning** tab on a site, and the dashboard widget
**Planned at my sites**: this week and what is late, at the working site (or
the named dashboard's site).

### Apply several

Tick changes on the Planned page or a Planning tab and **Apply** them
together. A preview first lists each change with what it would write and
whether it is ready, blocked (no right, no longer open) or changed since it
was planned; **Overwrite changed values** includes those. Each change is then
applied on its own, through exactly the checks of a single Apply, and each
result is shown - one refused change does not stop the others. Nothing
applies itself on its date.

## On the dashboard and in the digest

The **My tasks** dashboard widget lists your open tasks, most urgent first -
overdue in red, using the same schedule wording the cards use. "Open" follows
the status row's semantic group, so renamed columns still count correctly.

The daily **email digest** gains a *Planned work* section when anything is due:
overdue / due today / due this week counts, plus the most urgent tasks with
their boards and assignees. It rides the existing digest schedule and settings -
nothing new to configure.

## Personal emails, the bell & @mentions

Beyond the org-wide digest, planning notifies the people involved on two
channels. The **bell** in the top bar always hears: assignments, team-queue
arrivals, comments and @mentions appear there the moment they happen, with an
unread badge; clicking a row opens the task and marks it read. **Personal
mails** carry the same events - one message per recipient, each kind
switchable off under **Settings → Preferences → Profile → Task emails**:

| Mail | When |
|---|---|
| *Assigned to you* | Someone puts you on a task. |
| *New in `<team>`* | A task is queued on one of your teams and nobody has claimed it. |
| *New comment* | A comment lands on a task you created, work on, or commented on. |
| *`<who>` mentioned you* | You are `@named` in a task comment - type `@` in the comment box for username completion. A mention outranks the plain comment mail, so nobody is told twice. |
| *Your work* | A daily reminder (06:45) with your overdue / due-today / due-this-week tasks, the planned changes without a task you are responsible for that are due this week or late, and any late [deliveries](deliveries.md#who-is-told) you are told about - only sent when you have some. |
| *Planned change is late* | A planned change without a task you are responsible for passed its date. Told once, with the bell; then the daily reminder lists it. |

A change **in a task** is the task's: its people hear through the task. A
change **without a task** has its responsible person, who gets the bell when
made responsible by someone else, the daily reminder while it is due, and one
bell and mail the day it is late - only while they may still view it.

Recipients are always checked server-side: active users with an email address
who are members of the task's tenant. Someone who may not view tasks is told who
wrote or assigned what, without the task's facts or a button. The comment/mention hooks live on the
task's journal, and the reminder runs as `manage.py send_task_reminders`
(the scheduler's `task-reminders` job).

## Planned changes

A planned change says **what will change**. Planning is editing: an object's
**More ▸ Plan a change** (or **Plan a change** on its Planning tab, or **Plan**
on a task's linked object) opens **that object's own edit form**, pre-filled
with real values. Change whatever you want - three fields, the rack, the
status - and save. Nothing is written: saving asks for

- a **title** (optional; without one the change reads as its fields),
- a **date** (optional),
- a **responsible person** (you, unless you pick someone else or nobody),
- a **task** to add it to (optional; preset when you came from a task),

and the fields that actually differ are recorded as a planned change. "Plan a
new interface" opens the interface create form the same way. Afterwards you
land on the task when there is one, else on the object's Planning tab.

**Deleting a task with open changes** asks first: **Keep** leaves them as
changes of their own (they take the task's title and due date where they
have none), **Delete** removes them with the task. Applied and cancelled
changes go with the task, as before. A change's task can also be set or
cleared later.

Because it is literally the same form, every field is editable, with the same
validation and the same layout - there is no second implementation to keep in
sync and no "which fields are plannable" question.

A [blueprint deployment](blueprints.md#staging-a-deployment) can be
planned too: **Stage as planned** in the Deploy wizard records the whole
deployment as one planned change. Applying it runs the blueprint, with the
rights checks of Deploy; cancelling or deleting it drops the planned
deployment.

**What can be planned** is anything the API exposes as an editable object: every
IPAM, DCIM, connectivity, organization and customization form goes through the one
save path, so its type is plan-capable. The exceptions are deliberate - a **cable
connection**, whose form is a pair of termination pickers rather than a set of
fields (a cable to another site is proposed instead, see
[Links between sites](#links-between-sites)); the multi-step **wizards** (first-time setup, automation target), which build
several objects in sequence; **tags**, which a planned change can't point at
because their primary keys aren't UUIDs; and **users, groups and
permissions**, which are changed directly: the server refuses to stage or
apply a plan for them, including one staged before 0.17.

!!! note "Secrets are never stored in a plan"
    A plan is readable by everyone who can see the task, so any field the API
    treats as write-only - a password, a webhook signing secret - is dropped
    before the change set is stored. The payload is still validated in full, so
    the form behaves normally; the plan shows *Left out, type it again* for the
    secret, and applying it leaves the stored one as it is. Set such a value by
    editing the object directly.

!!! important "Apply updates Danbyte, not the device"
    Applying writes the values into Danbyte's own record - it does not push
    configuration to hardware. That is the separate automation/deploy path.
    Nothing applies itself either: a planned change is documentation until a
    human confirms the work happened. There is no scheduler.

Applying does what saving on the object's own page does: a new device gets the
ports of its type, a new prefix the gateway of its site's policy, and a device
that moves in its stack its new port names. The object is locked from the check
of its live value until the write.

**Only real changes are recorded.** The form submits its whole payload, as it
always does; the server validates it through the object's own serializer and
keeps only the keys that differ. Saving without changing anything records
nothing and says so. Validation happens at plan time too, so a change that could
never apply is refused up front rather than failing later.

Many changes that belong together, with new objects that point at each other,
go in a [change set](change-sets.md) instead.

**An optional implementation date** (`planned_for`) sits on each change, because
one task often changes several things on different days - disable the port on
Friday, decommission the device on Monday. Leave it empty and a change in a
task inherits the task's due date; either way the target's badge counts down
to the right one.

### Permissions

| To | You need |
| --- | --- |
| Plan a change | **add** on planned changes, and **view** on the object |
| Apply an edit | **change** on planned changes, and **change** on the object |
| Apply a create | **change** on planned changes, and **add** on the object's type |
| Apply a staged blueprint deployment | **change** on planned changes, and what [Deploy](blueprints.md#permissions) needs |
| Cancel or delete one | **change** / **delete** on planned changes |
| Add it to a task | view on the task |

A task is not needed for any of them. Applying cannot move an object outside
your own site scope: that is re-checked after the write and rolled back.

A grant on planned changes **limited to sites** reaches the changes whose
object is at those sites - a planned create counts at the site of the object
it will make - for every verb: a site editor plans, applies and cancels at
their sites only. A change with no site (a catalog entry) is out of its reach.
What a person may read follows the same rule, so a site viewer sees the
changes at their sites, while a site editor's *read all* grant reads them
everywhere, as it reads the objects.

The built-in **Administrator** and **Operator** groups plan through `*`;
**Read-only** cannot. [Site roles](permissions.md) hold planned changes from
0.22: site editors with every verb, site viewers with view. Roles made before
0.22 gain them on upgrade; a grant edited away from the role's shape is left
alone. Until 0.22 a site editor could not plan at all.

**If the world moved on**, apply refuses. The values are snapshotted when the
change is planned, and only the fields this change touches are compared - someone
else editing an unrelated field does not invalidate your plan. When a field you
planned has moved, Apply returns a conflict showing what it is *now* and offers
to overwrite anyway.

Applying leaves two trails: the normal **change-log** entry on the object, plus a
**journal note** naming the task and listing the diff - so the object's own
history explains why it changed.

**Where the indicator shows.** A calendar-clock pill sits in the header of
*every* object detail page with an open plan, and a quiet calendar-clock marker
sits next to the name in every list and embedded table. Hovering either shows
what is planned, on which task, and when; the pill links to the task. The
indicator marks the exact target - a change planned on an interface marks the
interface (including its row on the device's Interfaces tab), not the device
itself. A planned **rack move** goes one further: the rack elevation draws a
dashed ghost of the device at its planned position and face.

### Compliance rules {#compliance}

**Apply** first asks your [compliance rules](compliance.md#before-saving). When
an object would newly fail one, nothing is written yet: a dialog lists what and
why, and **Apply anyway** goes on. A rule with **Block merging** on stops it,
unless you hold *override_block* on compliance rules and give a reason; that goes
in the change log and the object's journal. [Apply several](#apply-several) shows
the same per change, and leaves out those a rule blocks.

A staged blueprint deployment and a link between sites are not checked.

## Links between sites

A site editor cables inside their own sites, but can't make a cable whose
far end is at another site. They **propose** it instead, and the other site
**accepts** it.

- **Propose**: **Propose link** on the Cables list, or **Connect cable** on a
  port, opens the cable form for anyone who may plan changes but not add
  cables. A site editor, who adds cables at their sites, gets the same form
  when **Create** is refused because an end is at another site. Pick the
  ports at both sites and press **Propose link**. Nothing is written: the
  cable waits, as a planned change, for the other site.
- **Where it waits**: on the [Planned](#planned) list, the Planning tab of
  both sites and the **Planned at my sites** widget, with a **Waits for
  \<site\>** badge. The far site's local IT also gets a bell.
- **Accept** writes the cable. **Reject** asks for a reason, which the
  proposer gets with the bell. The proposing site can **Withdraw** it while
  it waits.

Who may do what:

| To | You need |
| --- | --- |
| Propose | **change** on every port of one end, and **add** on planned changes at that end's site |
| Accept, reject | **change** on planned changes at the far site, and **change** on every port of the far end |
| Withdraw, edit the title or date | the proposing site, as for any planned change |

Both ends are checked again when the link is accepted: the ports are still
free, still at the two sites and still fit each other, the accepter still has
their rights, and the proposer still has theirs (head office, which can
change both ends, accepts either way). Neither site can write the other's
end alone; the proposer can't accept their own link unless they edit both
sites. Each end must be at one site, and the two sites must differ.

Accepting leaves the cable's normal change-log entry and a journal note on
it; proposing, accepting and rejecting are logged on the planned change.
This covers cables between ports, panels, power and circuit ends. A circuit
needs no proposal: each termination is at its own site and each site writes
its own.

## API

Everything lives under `/api/planning/`: `boards/`, `statuses/`, `labels/`,
`milestones/` (filter by `board`), `tasks/` (filter by `board`, `status`,
`assignee`, `label`, `milestone`, `q`, `open=1`, and `object_type` + `object_id`
for the tasks linked to one object), `links/` (filter by `task`, or
reverse-look-up with `object_type` + `object_id` to find every task referencing
an object), `assignable-users/`, and `planned-changes/`:

| Endpoint | Purpose |
| --- | --- |
| `GET tasks/overdue/?object_type=&object_id=` | Open, past-due tasks on this object that are the caller's work, minus the ones the caller hid at the current due moment |
| `POST tasks/{id}/dismiss-overdue/` | Hide that warning for the caller until the due date or time changes. `403` unless it is the caller's task |
| `GET planned/` | Everything planned, one page, late first: `kind` (comma list of `change`, `delivery`, `maintenance`, `task`), `site`, `object_type` + `object_id`, `person` (a user id or `me`), `start`, `end`, `late=1`, `undated=1` (with `person`: their open tasks without a date too), `page`, `page_size` (at most 200). Answers `count`, `late`, `kinds` (a count per kind) and `results` |
| `DELETE tasks/{id}/?keep_changes=true\|false` | Delete a task. With open planned changes and no `keep_changes`, `409` with `open_changes` |
| `GET planned-changes/?task=` | What this task will change; `no_task=1` for changes without one, `responsible=me` or a user id |
| `GET planned-changes/?object_type=&object_id=` | What is planned for this object |
| `GET planned-changes/map/` | Every open plan grouped by target - one request per table, for the per-row badge |
| `POST planned-changes/` | Stage one: `object_type`, `object_id` + the form's full `payload`; optional `task`, `title`, `planned_for`, `responsible` (a user id in the tenant), `note`. `kind: "create"` omits `object_id`. |
| `POST planned-changes/apply-many/` | `{ids, preview?, force?}`: with `preview` nothing is written and each row says whether it would apply; otherwise each is applied through the checks of one apply, and each result is reported |
| `POST planned-changes/{id}/apply/` | Write it. `409` when the live value moved; repeat with `{"force": true}` to overwrite. `409` with `code` `rule_blocked` when a compliance rule that blocks would newly fail; `{"past_rule": "<reason>"}` goes past it. With `{"check": true}`, any rule that would newly fail answers `409` `would_fail` first, with `rules` |
| `POST planned-changes/{id}/cancel/` | Decide against it; writes nothing to the target |
| `POST planned-changes/link/` | Propose a cable to another site: the cable's fields (`a`, `b`, `label`, `type`, `status_id`, `length`, `length_unit`, `color`, `description`, `tag_ids`, `custom_fields`), optional `title`, `planned_for`, `note`, `responsible`, `task` |
| `POST planned-changes/{id}/accept/` | Accept a link: the cable is written. `apply` does the same on a link |
| `POST planned-changes/{id}/reject/` | `{reason}`: reject a link |

`payload` is reduced to the changed keys server-side, and `before`/`display` are
computed there too - a client cannot assert what the old values were. A link
carries `far_site_id` and `link`: both sites, `can_accept`, `can_withdraw`,
`rejected_by` and `reject_reason` (null on other changes; the Planned list's
`change.link` is the same). `stale` is
computed per read rather than stored. Target, kind and payload are immutable once
planned (re-plan instead); its task, title, date, responsible person and note
may change while it is open. Applied and cancelled rows are history and can be
neither edited nor deleted.

!!! warning "Changed in 0.22 for API clients"
    A planned change's `task` is no longer required and is `null` in answers
    for a change planned without one; `board` and `task_title` are `null` with
    it. The calendar's `changes[].task` and `board` can be `null` too. A
    client that reads `task` as always set must allow for it. Deleting a task
    with open planned changes needs `keep_changes`.

All endpoints are tenant-scoped and default-closed; all planning models are
audited except the per-user overdue dismissal, which is personal display state.

## Calendar

**Planning → Calendar** lays the month out with everything scheduled inside
it: tasks (spanning start → due), milestones, planned changes on their
implementation date, open [deliveries](deliveries.md) on their expected day,
[change sets](change-sets.md#who-hears-of-it) at their planned time, and
[maintenance & outage events](maintenance.md). The
header counts each kind for the visible month - hover a counter for what it
means - and a board picker narrows tasks/milestones/changes to one board.
Events ignore the board filter on purpose: provider maintenance matters to
every board's schedule, and so do change sets; deliveries belong to no board and leave with one. Dates render in your profile's timezone (the badge in
the header names it).

Every week row carries its **ISO week number**, marked in the corner of the
week's first day; the week/day toolbars name the week too (`W34 · …`) - the
vocabulary change windows are usually booked in.

The header switches between **Month**, **Week** and **Day**. Week and Day are
an hour grid: days as columns with an hour axis, **maintenance windows and
outages drawn at their actual times** (side by side when they overlap, a red
now-line on today), and an **all-day band** at the top carrying the date-only
things - task spans, milestone flags, planned-change markers. Click a day
header to zoom into it. With task-change rights you can **drag a task bar onto
another day** - the whole span shifts, keeping its length (month view also
re-dates milestone flags by drag). The view, its anchor and the board all live
in the URL, so a calendar can be linked. On a phone the toolbars wrap, the
Month/Week/Day tabs become a select, and the controls grow to 44 px targets.

**Add task** in the header creates a task due on the selected day (today unless
you picked a day), on the board the calendar is filtered to - the same dialog
as an object's Planning tab, without the link.

`GET /api/planning/calendar/?start=&end=[&board=]` returns the same window as
JSON; `GET /api/planning/calendar.ics?token=<api token>` serves it as an iCal
feed for Outlook/Google/Apple - see [Maintenance &
outages](maintenance.md#ical-feed) for the token rules.
