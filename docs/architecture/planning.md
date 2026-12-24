---
icon: lucide/square-kanban
---

# Planning and change sets: how it works

How [planned changes](../features/planning/changes.md) and [change sets](../features/change-sets.md) are built, with the numbers and the reasons. For developers of Danbyte. The app is `planning/`.

## Boards and tasks

A column is a row, and its `semantic_group` says what it means. Users can rename *Done* to anything, and the code still knows that its tasks are closed. A new board gets four rows as a start.

A link to an object is its type and id, with the site of the object beside it, so that permissions for a site work without reading the object.

The [list of all that is planned](../features/planning.md#planned) is one UNION query that sorts and cuts the page over the four kinds. Each kind on the page is then read once. The number of queries stays the same with tens of thousands of rows.

## Planned changes {#planned-changes}

A plan is made with the object's own form. The form sends everything as always, and the server keeps only the fields that differ. So every field can be planned, with the same checks, and there is no second list of what can be.

- `before` is worked out by the server. A client can't say what the old values were.
- Applying writes through the viewset of the object (`api/object_writes.py`), not only its serializer. A new device then gets its ports, and a prefix its gateway, as when it is saved by hand.
- Only the fields of the plan are compared with the live value. Someone who changes another field doesn't make it out of date.
- A field that can only be written, such as a password, is dropped before the plan is stored, because everyone who can see the task can read it.
- There is no scheduler for plans. A user must say that the work was done.

### Links between sites

`site_links.py`. The right to an end is *change* on its ports, because a port has a site. Both ends are checked again when the link is accepted, also that the one who proposed it still has the right to their end. Neither site can write the other's end alone.

## Change sets {#change-sets}

Everything in a set is run through the normal write of the normal page, inside a transaction (`change_sets.py`). The only difference is what happens to the transaction:

| Step | Runs | Then |
|---|---|---|
| Add a change | It, and the changes it builds on | Rolls back |
| Review | The whole set, collecting all errors | Rolls back |
| Merge | The whole set | Commits, if it comes out exactly as reviewed |

- A new object keeps the id it got when it was added (`core/reserved_ids.py`), so that later changes can point to it.
- Webhooks and the search index are queued on commit. A run that is rolled back sends nothing.
- A set isn't a copy of the database. Live data stays the truth, and conflicts are found field by field.

### Nothing is written live by accident {#collecting}

`collecting.py` stands before every view. A write that names a set is collected, or refused with 409. A new page that knows nothing of sets is then safe too. `change_set_writes.py` gives the same rules to the web app, so that a button is off before it is pressed, and `tests_change_set_writes.py` compares the two for every route there is.

The set is named in a header and not in the session. The session is shared by all tabs, and a tab with live data must never write into a set.

### Seeing it as if it were merged {#looking}

A review keeps the rows as the set leaves them. For a page *with changes*, `looking.py` puts a named query before each statement:

```sql
WITH "api_site" AS NOT MATERIALIZED (
    SELECT * FROM public."api_site" WHERE id <> ALL (…touched…)
    UNION ALL …changed rows…
    UNION ALL …new rows…)
SELECT … FROM "api_site" …
```

The view, its permissions, filters and counts then work without knowing of it, and Postgres still uses the indexes. Writing the rows and rolling back was tried first. It held rows that others wanted to save, and left hundreds of dead rows for each page.

Files are refused in this view, because a file doesn't say that it isn't live.

### Approval

- A technical approval runs the whole set as the approver and rolls back. So there is no second list of rules for what someone may approve.
- A business approver needs *view* on everything, because nobody can decide on what they don't know of.
- Who touched the set can't approve it, not even a superuser.
- *merge_unapproved* and *override_block* aren't part of a permission for all object types. They must be given by name.

### Undo

An undo is a change set of its own, so that review, approval and merge need no second version. The change log isn't enough to undo from: it leaves out links and hides secrets. A merge therefore keeps its own copy (`MergeCopy`): the old values, whole rows that were deleted, and rows that changed on the way.

The copy is removed after 30 days (`KEEP_DAYS`), because by then others have built on it, and what was deleted should be gone at some point. A copy over 20 MB isn't kept (`MAX_BYTES`).

### Propose only

A security boundary, held in two places that don't need each other: `proposing.py` is asked about every write, and `auth_api/token_auth.py` refuses a write by such a token unless it was let through. A view that nobody thought of is closed.

### Numbers

| | |
|---|---:|
| Changes in a set | 1,000 (`MAX_CHANGES`) |
| A run in the background | More than 100 changes (`LARGE`), or a review over 10 s (`SLOW_REVIEW`) |
| A review in a request stops after | 45 s |
| A run stops after | 10 min |
| Shown again after each change | Up to 100 changes, within 4 s (`SMALL`) |
| Deleted together | 200 (`MAX_TICKED`) |
| Reminder of a quiet set | 30 days (`QUIET_DAYS`) |
| The same person is mailed again | After 10 min |

## Maintenance

An event doesn't hold back alerts itself. It owns a silence, so that there is one way to do that. For an event that repeats, no row is stored for each time. Alerts, SLAs, the calendar, Zabbix and PRTG all ask the same generator, and the silence is always the present or next time.

The clock is that of the wall: 21:55 stays 21:55 when the time changes, and the length is real time. An outage without an end has a silence for one day that is moved on with each change.
