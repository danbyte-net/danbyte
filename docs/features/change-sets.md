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
    What a set makes shows only to who asks to
    [see Danbyte with it](#view). Everybody else, and every export,
    script, webhook and monitoring check, sees live data until the merge.

## Working in a change set

The change set button in the top bar lists the open sets, and **New change
set** starts one. They are also under **Organization → Work → Change sets**.

While you work in a set, an amber chip in the top bar says **Not live** with
the set's name and its number of changes. Its menu has **Review changes**,
**Leave change set**, which keeps it as it is, and your other sets. It belongs to that browser tab. Another tab
stays live until you choose a set there too. On a page that can't save to a
set, a line under the top bar says so.

- Save buttons read **Add to change set**, and delete buttons **Add delete to
  change set**. The save is checked as a live save is, so a missing field, a
  name that is taken or a port that has a cable is refused right away, also
  when it clashes with something else in the set.
- After adding something new you go where you would go live. With the pages
  on live data you land on the set's page, where it is listed.
- Pickers offer the set's new objects first: a new rack at a new site, a
  cable between ports of two new switches. A new device brings the ports of its
  type, as it does live.
- Editing an object that the set makes changes how it is made. Open its form
  with the pencil on the set's page, or from its own page.
- Editing a live object keeps only the fields you changed. On live pages it
  has a mark, *Change in Office Utrecht*. A second edit adds to the first; to
  undo a field, take it out on the set's page.

### See Danbyte with the set {#view}

Beside the chip, **With changes** and **Live** choose what the pages show.
With changes, lists, counts, object pages, search, racks, floor plans, the
topology and prefix utilization read as if the set were merged. An amber edge
marks what it adds or changes, and an object's page says *New in* or *Changed
in* the set. A deleted object is not in lists, and its page says so. **Live**
is one press away; what you save goes into the set either way.

Somebody who isn't working in the set, a reviewer for example, presses
**Preview** on its page after a review. They see the same, but can't save
anything until **Back to live**.

- You see no more than you could see live. What a set does to an object
  outside your sites stays hidden, also when it moves that object to your site.
- Live edits show at once. Where one conflicts with the set, the page has
  the live value until the conflict is settled.
- A set of up to 100 changes follows each change you add. A larger one shows
  its last review, and a line under the top bar offers **Review again**.
- What needs another system, such as monitoring totals or the records on a DNS
  server, stays live, and the line says so.
- Exports, reports and PDFs are refused in this view. A picture or table that
  the browser saves gets a name that starts with `not-live`.

Looking changes nothing and holds up nobody: the set's rows are kept with its
review, without passwords and keys, and are laid over the live tables for that
one request. They are removed when the set is merged or closed.

### What a set takes {#types}

Nearly everything you add by hand: places, racks, devices and their types with
every port and bay, cables and pathways, power and cooling, addressing, circuits,
tunnels and L2VPNs, wireless, virtual machines, routing, applications and
installed software, support contracts, contacts and who is responsible for what,
templates, catalogs, tags, custom fields and compliance rules.

What it does not take says so before you start: every button, menu item, switch
and settings card that would be refused is off, with the reason in the tooltip. A
page that can save nothing into a set has a line under the top bar too.
Whatever a page does, the server refuses a write it cannot collect; it never
saves it live.

| Not in a set | Why |
| --- | --- |
| Users, groups, permissions, sign-in, API tokens, settings | They take effect right away, and must |
| Connections, webhooks, credentials, certificates, keychains | Everyone who sees the set sees what is in it. The same goes for a password or key on any other form: set it after the merge |
| Bookmarks, saved filters, dashboards, saved topology views | They are only yours |
| Changes a sync found, runs, scripts, backups | They work with other systems at once |
| Boards, tasks and planned changes | They are about the work, not the network |
| Floor plans, documents, images, notes | Not yet |
| Monitoring settings, device profiles, deliveries, blueprints, exceptions for vulnerabilities | Not yet |
| Bulk edits, imports, and actions such as *Sync from type* | Not yet |

Ticked rows can be deleted together, up to 200 at a time: one delete each, and
what is still in use is kept and named, as it is live. A range of names, such as
*Gi1/0/[1-48]*, becomes one change per name.

**DHCP and DNS.** Scopes, reservations, zones and records kept in Danbyte go into
a set. Those on a server do not: Danbyte writes a DHCP scope or reservation to
the server as you save, and no review can take that back. Choosing a server in
the form says so there. A set is refused in the same way when a scope in it was
given a server in the meantime.

What the [assistant](assistant.md) changes while you work in a set goes into that
set.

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

### The same object in two sets {#compare}

When another open set changes an object in this one, the set's page says so.
Open the other set's name there to see the objects, and which fields both
change. Whichever set is merged second gets a conflict on those fields.

### Compliance rules {#compliance}

The review also asks your [compliance rules](compliance.md#before-saving) what
they would say afterwards. Objects that would **newly** fail are listed above
the changes, in the rule's words: *sw-acc-12, Access switches have two uplinks,
1 uplink (sw-dist-1), needs 2*. So is what would newly pass. What fails already
is not listed.

This is a warning, and approvers see it too. A rule with **Block merging** on
stops the merge: take the change out, complete it, or go past it with **More →
Merge past the rule…**. That takes a reason and the right *override_block* on
compliance rules; merging without approval does not include it. Everybody who can
approve is told, once, also when the set goes without approval too.

Everybody sees the objects they may view; the rest is counted.

## Merge

**Merge** appears after a review without problems. It runs once more, in one
transaction, and goes live only when it comes out exactly as reviewed. If
something moved in between, nothing is written and the set's page shows what.
Webhooks, search and monitoring hear of the changes after that, never before.

Every change-log entry names the set, who prepared it and who approved it, with
the person who merged as the author of the change. A merged set stays as a
record.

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

## Undo a merge {#undo}

**Undo merge** on a merged set's page prepares *Undo Office Utrecht* and
reviews it. Nothing is undone yet. The table shows what will happen: what the
merge added is deleted, what it changed goes back, and what it deleted comes back
with its ids, its ports, cables, tags and custom fields. **Undo** asks once more,
naming the objects, and does all of it in one step, or nothing.

You are then back on the set's own page. It reads **Undone**, by whom and when,
and offers **Merge again**, which works the same way and makes it **Merged** once
more. You can go back and forth as often as you like: it stays one set with one
state. Under **Steps** is every time, with a link to what it did.

An undo in preparation is a change set like any other. The same rights,
compliance rules and approval apply, checked for the person who does it. It
takes no other changes, and there is one at
a time: the button opens the one that exists. While it waits for a review or an
approval, it is in the list of change sets.

The undo of a large merge is reviewed, approved and carried out as a background
run: the button counts along, and you can leave the page. It may take up to ten
minutes, so what could be merged can also be undone.

**Work done since the merge is kept**, unless you choose otherwise:

| Since the merge | The review says |
| --- | --- |
| Somebody changed a field the merge had changed | **Conflict**, with both values: **Keep live** or **Keep this set's** |
| Somebody edited an object the merge added | **Conflict**, with each edit: **Keep it** or **Delete it anyway** |
| Something else uses an object the merge added | **Conflict**, naming what uses it, with the same choice |
| You keep an object that needs one you chose to delete | **Conflict** on both rows, each naming the other |
| The place of a deleted object was taken: its name, its rack position | **Can't merge**, until you free it or take the change out |
| Something a deleted object pointed at is gone | It comes back without that link, and the row says so |

Other fields of a changed object are left alone.

**Keep it** also keeps what the object needs: the rack and site of a switch, its
addresses with their prefix, and the VLANs on its ports, through any number of
links. Its row says so, *Also keeps rack R01 and site Aarhus*, and theirs say
what they are kept for. **Don't keep it** takes the choice back and releases
them. Any other new object is kept the same way, with the button at the end of
its row. Make all your choices, then **Review again** once.

**Some things can't be brought back.** The page lists them before you put
anything back, for each deleted object:

- Stored passwords and keys. They are never copied: enter them again.
- Rights somebody had on the object.
- Its links to PRTG, Zabbix, Oxidized and other connections.
- What monitoring and discovery had recorded about it.

A merge can be undone for 30 days, and an undo merged again for as long; the
page says until when. By then others
have built on it, and what was deleted should be gone at some point, so the copy
of the old state is removed. In place of the button, the page says why when a
merge can't be undone: it is too long ago, it was merged before this existed
(0.22), or it deleted more than is kept.

## Approval

A tenant can ask for a second person: **Settings → Tenant policy → Change sets →
A second person must approve**, off by default. Then:

1. After a review without problems, **Submit for approval**. Everybody who can
   approve gets the bell, and a mail unless they turned it off under
   **Preferences**.
2. One of them opens the set and picks **Approve**, or **Send back** with what
   has to change. Whoever worked on the set is told.
3. An approved set can be merged.

**Nobody approves their own work.** Whoever started the set, or added, edited or
took out a change in it, cannot approve it, also when their change is gone
again. That holds for superusers.

**You approve only what you could change yourself.** Approving runs the whole
set with your rights and undoes it, so a right you lack, or a site that is not
yours, stops it.

**Any change withdraws the approval**, and the page says so. Taking a change out
or settling a conflict counts. So does live data that moved: when the merge
would come out differently from what was approved, nothing is merged and the
set goes back for a new review. The name and description can be edited freely.

**Steps** on the set's page lists who submitted, approved or sent it back, when,
and what they said.

### Without approval

For an emergency, **More → Merge without approval…** asks for a reason. It needs
its own right, *merge_unapproved*, on top of *merge*. The reason goes in the
change-log entry of every object and on the set's page, and everybody who can
approve is told.

A grant on **All object types** never carries that right, whatever else it
lists: give it with a grant that names **Change sets**. No built-in role has it;
superusers do.

## Propose only {#propose-only}

An API token, a [script](scripts.md) and an [assistant](assistant.md) each have a
mode:

| Mode | A change it makes |
| --- | --- |
| **Write live** | Is saved right away |
| **Propose only** | Goes into a change set. A person reviews and merges it |
| **Read only** | Is refused |

Pick it when you make the token, or under **API access** on the script. Tokens
and scripts that existed before keep what they had.

**Settings → Tenant policy → Tokens, scripts and assistants** sets the most each
of the three may do in the tenant. It wins over what a single token or script is
set to, from the next request on. A signed-in person is not limited by it, also
not the one whose token it is.

**The change set makes itself**, with the first change, and is named after what
proposed it:

| Proposed by | One set for |
| --- | --- |
| A token | Everything it changes, until a person submits, merges or closes that set. The next change starts another |
| A script | One run. The run's page links to it |
| The assistant | One conversation. While you work in a change set it adds to that one instead |

The list reads **Proposed by the API token backup-sync**, and so does the set's
page. The change log says it too after the merge. The account behind a token or
script gets the bell when a new set is started.

**A person decides.** A proposal is reviewed, approved and merged like any other
set. The account it was made with counts as its author, and whoever started the
script counts too, so neither can be the second person. An API token never
approves or sends back, whatever its mode. One that may write live can merge.

**What a set does not take is refused**, with the reason and `409`: bulk edits,
imports, files, settings, users, runs, everything under
[Not in a set](#types). So is naming a change set that the token did not start.
Questions that only read, such as reports, exports and previews, work.

A propose-only token may also start a set by name, edit its name and
description, review it, take a change out, submit it and close it, for the sets
it started. The account needs **add** and **change** on change sets, besides the
rights on the objects.

**Trusted scripts** can't be propose only: they reach the database directly,
where nothing is held back. Where the tenant allows scripts less than writing
live, a trusted script does not run and its run says why.

The answer to a proposed write can't be taken for a saved one:

```json
{
  "id": "0b6c…", "name": "UTR-R1",
  "proposed": true,
  "change_set": {
    "id": "987b…", "name": "backup-sync, 22 Dec", "url": "/change-sets/987b…",
    "detail": "Proposed in the change set backup-sync, 22 Dec. Nothing is live until a person has reviewed and merged it."
  }
}
```

It has status `202`, not `200` or `201`, and the set's id in the header
`X-Danbyte-Proposed`. Use the object's `id` in the next requests: they go into the
same set. Lists and pages stay live, so read the set's new objects with
`X-Danbyte-Change-Set`. In a script `db.create()` and the like return a record
with `proposed` and `change_set`, and the run's log says it once.

## Quiet sets

When nothing happens to a set for 30 days, whoever worked on it is told once, and
the approvers too when it waits for them. Merge it, or close it.

## Permissions

| To | You need |
| --- | --- |
| See change sets | **view** on change sets |
| Start one | **add** on change sets |
| Add to it, review, submit, close | **change** on change sets, and for each change the right you would need live: **add**, **change** or **delete** on that object, at that site |
| Merge | **merge** on change sets, and those same rights |
| Undo a merge | **add** and **change** on change sets to prepare it, **merge** to undo it, and for each object the right it takes: **delete** what was added, **change** what was changed, **add** what comes back |
| Approve, send back | **approve** on change sets; to approve, those same rights |
| Merge past a compliance rule that blocks | **merge**, and **override_block** on compliance rules, by a grant that names them |
| Merge without the approval the tenant asks for | **merge_unapproved**, by a grant that names change sets |

Rights are checked when a change is added and again when it is merged, for the
person who merges.

A grant on change sets that is limited to sites reaches your own sets and
those with a change at one of your sites. Changes on objects you can't see are
counted, not shown, and a set that holds any is read-only for you.

Of the built-in roles, Administrator merges and approves, Operator merges, and
Read-only looks. An upgrade adds *merge* to every grant that could already change
change sets, since a merge puts live only what its holder may save live anyway.
It adds *approve* to the Administrator role only: give it to the people who
should review.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/change-sets/?state=open` | The sets: `counts`, `state`, `reviewed`. Finished undos are not listed; they are in the `events` of their set |
| `POST /api/change-sets/` | Start one: `name`, optional `description` |
| `GET /api/change-sets/{id}/changes/` | Its changes with what the last review said, `hidden`, and `review` with its `token` and `rules`, what it does to the compliance rules: `failing`, `unsure`, `fixed`, `blocked`, `hidden` |
| `GET /api/change-sets/{id}/compare/?with={other}` | The objects both sets change: `here` and `there` (`update` or `delete`), the `fields` both change, and `clash` when merging both ends in a conflict |
| `POST /api/change-sets/{id}/review/` | Review it. With `background: true`, here and on `approve/`, a large undo answers `202` with a `run`; while that goes on, `changes/` has it as `run` |
| `POST /api/change-sets/{id}/submit/` | Ask for approval |
| `POST /api/change-sets/{id}/approve/` | `{token}`: approve what was reviewed |
| `POST /api/change-sets/{id}/send-back/` | `{comment}` |
| `POST /api/change-sets/{id}/merge/` | `{token}`: merge what was reviewed; `{reason}` to go without the approval the tenant asks for. `409` with `code` `merge_failed`, `not_reviewed`, `not_approved`, `approval_outdated` or `rule_blocked`, and nothing written. `{past_rule}` is the reason to go past a compliance rule that blocks. With `background: true` a large set answers `202` with a `run` |
| `POST /api/change-sets/{id}/changes/{change}/remove/` | Take a change out |
| `POST /api/change-sets/{id}/changes/{change}/settle/` | `{field, keep}`: `mine` or `live`. In an undo, `field` is `object` for an object that was edited or is used since: `live` keeps it and what it needs, `mine` deletes it, `ask` takes the choice back. A change's `kept` says what stays and why |
| `POST /api/change-sets/{id}/undo/` | Prepare and review the undo of a merged set, or merging it again once it is `undone`. `201` with that change set, to be merged like any other; its `origin` is the set, and `redo` says which of the two it is. On the set, `undo` has `redo`, `until`, `blocked` with the reason, and `open`, the one being prepared |
| `POST /api/change-sets/{id}/close/`, `reopen/` | Put it away, open it again |
| `GET /api/change-sets/types/` | `types`: the object types a set takes. `refused`: for each other type, why not. `writes`: the rules by which a request is taken or refused, per path |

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
`change_set_not_open`; neither writes anything. The header is a choice of the
caller. To hold a script or integration to proposing, make its token
[propose only](#propose-only).

To read with a set in place, send `X-Danbyte-View: <set>` on a `GET`. The
answer has the same header: `<set>; now`, `<set>; reviewed` when the set
changed since, or `live` when that endpoint, or this reader, gets live data. A
file is refused with `409` and `not_live`, a write without
`X-Danbyte-Change-Set` with `looking_only`. A request without the header is
always live.
