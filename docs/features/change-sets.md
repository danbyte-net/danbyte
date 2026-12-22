---
icon: lucide/file-stack
---

# Change sets

A change set collects changes instead of saving them. You add, edit and delete
on the ordinary pages, over a day or a week; nothing of it is live. Then you
review the whole set and merge it: everything goes live in one step, or
nothing does.

Use one for work that only makes sense complete, such as a new office with
its racks, switches, cables, VLANs and prefixes. For a single edit that waits
for a maintenance window, [plan a change](planning.md) instead.

!!! note "Not a copy of your data"
    Lists, maps and object pages keep showing live data while you work in a
    set. Its own page shows what is in it. What a set makes can be picked in
    forms, and that is the only place it appears before the merge: not in
    lists, exports, the API, search or monitoring.

## Working in a change set

The change set button in the top bar lists the open sets, and **New change
set** starts one. They are also under **Organization → Work → Change sets**.

While you work in a set, an amber line under the top bar names it:
*Collecting changes in Office Utrecht*, with the number of changes, **Review**
and **Leave**. It belongs to that browser tab. Another tab stays live until
you choose a set there too.

- Save buttons read **Add to change set**, and delete buttons **Add delete to
  change set**. The save is checked as a live save is, so a missing field, a
  name that is taken or a port that has a cable is refused right away, also
  when it clashes with something else in the set.
- After adding something new you land on the set's page, where it is listed.
- Pickers offer the set's new objects first: a new rack at a new site, a
  cable between ports of two new switches. A new device brings the ports of its
  type, as it does live.
- Editing an object that the set makes changes how it is made. Open its form
  with the pencil on the set's page.
- Editing a live object keeps only the fields you changed. Its page shows
  live values and a mark, *Change in Office Utrecht*. A second edit adds to
  the first; to undo a field, take it out on the set's page.

A page that cannot save into a set says so in the line, and its save button
is off. Whatever a page does, the server refuses a write it cannot collect; it
never saves it live. Not collected yet: users, groups and permissions, tags,
custom fields, floor plans, documents and images, connections to other
systems, notes, bulk edits, imports, blueprint deployments, and actions such as
*Sync from type*. Passwords and keys are refused too, since everyone who sees
the set sees what is in it: set them after the merge. The assistant only reads
while you work in a set.

## Review

**Review** runs every change for real and undoes it all. Each change then
reads *Ready*, or says what is in its way:

| | |
| --- | --- |
| **Can't merge** | It is refused: a name that was taken meanwhile, a deleted object, a right you lack |
| **Conflict** | A field was changed live since you edited it. Open the row: the live value and the set's are side by side, **Keep live** or **Keep this set's** |
| **Waiting** | It needs another change that has a problem |

A row also says what comes along (*With 28 interfaces*) and what a delete
takes with it. The review stays until something in the set changes.

A review holds locks on the rows it touches while it runs, a second or two for
an office, so somebody saving one of those objects waits that long.

## Merge

**Merge** appears after a review without problems. It runs once more, in one
transaction, and goes live only when it comes out exactly as reviewed. If
something moved in between, nothing is written and the set's page shows what.
Webhooks, search and monitoring hear of the changes after that, never before.

Every change-log entry names the set and who prepared it, with the person who
merged as the author of the change. A merged set stays as a record.

**Close** puts a set away without merging; it can be reopened.

A set holds up to 1,000 changes. A review that takes more than 45 seconds is
undone and says so: split the set.

A set of more than 100 changes, or one whose review took more than 10 seconds,
merges as a [background run](import-export.md#large-files): the button counts
along, you can close the page, and the bell says whether it went live. It is
the same single step - all of it or nothing - and may take up to 90 seconds.
Until it is through, others can't create objects of the types it makes. Such a
merge can be cancelled from **Integrations → Import**, and then nothing of it
goes live.

## Permissions

| To | You need |
| --- | --- |
| See change sets | **view** on change sets |
| Start one | **add** on change sets |
| Add to it, review, merge, close | **change** on change sets, and for each change the right you would need live: **add**, **change** or **delete** on that object, at that site |

Rights are checked when a change is added and again when it is merged, for the
person who merges.

A grant on change sets that is limited to sites reaches your own sets and
those with a change at one of your sites. Changes on objects you can't see are
counted, not shown, and a set that holds any is read-only for you.

A second person who must approve is not part of this yet: whoever may change a
set may merge it.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/change-sets/?state=open` | The sets: `counts`, `state`, `reviewed` |
| `POST /api/change-sets/` | Start one: `name`, optional `description` |
| `GET /api/change-sets/{id}/changes/` | Its changes with what the last review said, `hidden`, and `review` with its `token` |
| `POST /api/change-sets/{id}/review/` | Review it |
| `POST /api/change-sets/{id}/merge/` | `{token}`: merge what was reviewed. With `background: true` a large set answers `202` with a `run`. `409` with `code` `merge_failed` or `not_reviewed`, and nothing written |
| `POST /api/change-sets/{id}/changes/{change}/remove/` | Take a change out |
| `POST /api/change-sets/{id}/changes/{change}/settle/` | `{field, keep}`: `mine` or `live` |
| `POST /api/change-sets/{id}/close/`, `reopen/` | Put it away, open it again |
| `GET /api/change-sets/types/` | The object types a set takes |

To add a change, send the ordinary request with the set in a header:

```http
POST /api/racks/
X-Danbyte-Change-Set: 987ba55a-818b-4776-90cf-6d273397213b

{"name": "UTR-R1", "site_id": "..."}
```

The answer is `202` instead of `201`: the object as it would be saved, with
the id it will have, and `change_set`. Use that id in later requests to the
same set. A write a set cannot take answers `409` with `code`
`change_set_refused`, and one to a merged, closed or unknown set
`change_set_not_open`; neither writes anything. A script or integration that
sends the header on every request can therefore only propose.
