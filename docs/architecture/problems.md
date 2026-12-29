---
icon: lucide/message-circle-warning
---

# Problems: how it works

How a report finds the team that is responsible, who may know of it, and why. For developers of Danbyte.

| Module in `problems/` | What it does |
|---|---|
| `kinds.py` | What can be reported: one table |
| `rules.py` | Which rule an object falls under |
| `when.py` | When somebody looks at it, and whether a rule reaches anybody |
| `access.py` | Who may work on which problem |
| `known.py` | Who may know that an object has a problem, and what they are told |
| `work.py` | Everything that changes a problem |
| `parts.py` | What can be named on a problem, and what a reader may be told of it |
| `pick.py` | What the field that names a part offers |
| `before.py` | The problems an object had before |
| `sets.py` | The change sets of a problem, and merging one while solving it |
| `tell.py` | Bell and mail |
| `about.py` | The object beside the problem: alerts, changes, maintenance |
| `api.py`, `rules_api.py` | The API |

## Problem and report {#two-tables}

A `Problem` is what a team works on. Each person who reported it has a `ProblemReport` of their own: their words, how many are affected, their number. Fifty reports on one switch are one problem.

Problems and reports count together, in one row of numbers per tenant. A problem has the number of its first report. So a reporter always has a number, and it never says whether somebody else reported before them. The search of the team finds a problem by the number of any report in it.

`source`, `reporter_name` and `reporter_email` are there for reports from outside later. The API doesn't accept them. When an account is deleted, its reports stay and the name and address go.

## Kinds {#kinds}

`KINDS` has one entry per kind: the model (its slug is also the right to view it), how to get the site of an object, and how a rule finds objects by site, role, device type, manufacturer and tag. A new kind is one entry. The choices of three columns come from it, so it also takes a migration without a change in the database.

A field a kind doesn't have is missing from its entry. A rule that uses the field never matches the kind: a rule for "applications in Copenhagen" matches nothing, rather than every application.

## Which rule {#which-rule}

1. Only rules that are on.
2. An object picked by hand goes before all matching. Two picks: the rule with the lower position.
3. Then the first rule by position in which every field that is set matches. Of one field, any value will do. An exception takes an object out of that rule only.

`with_rule()` writes this as one `CASE` over the objects. The button, the report, the preview and the list of objects without a rule all use it, so they can't disagree, and 1,000 objects cost the same queries as one.

`ProblemRule.limits` remembers which fields are set. When the last site of a rule is deleted, the list is empty but the rule is still limited: it matches nothing and says `limit_gone`. Without this it would suddenly match everything.

A rule that belongs to a site reaches the objects of that site only, also those picked by hand.

A team that a rule names can't be deleted, and neither can one with open problems.

## Never into nothing {#receiver}

There is only a button when a report would reach somebody: mail is on, and at least one person of the team has an address and an account that isn't off. The report checks the same again. The next rule doesn't step in: the admin sees `team_empty` or `mail_off` on the rule instead.

## Who may know {#known}

The setting *who sees that a problem is reported* is asked in `visible_ids()` and nowhere else. The rule can have its own answer. When the rule is deleted, only the team knows: it may have been the one that hid it.

Somebody who may not know gets the same answers as if nobody had reported anything:

| | |
|---|---|
| Before their own report | No badge, no line, no count. The page of the problem is a 404 |
| Their report | Goes to the open problem, so the team gets one. The answer has their own id and number, `joined` is false |
| After it | They see one problem, reported by them, since then. "Taken" and the message for everybody only when they came after their report |
| It works again | Closed for them in both cases. The team only sees a line when others still have it |
| Time | Mails and steps run in a job in both cases, so the answer doesn't take longer |

Their report keeps two things for this. `team_name` is the team they reported to: an earlier hand-over doesn't show, a later one does. `rule` is the rule of the object they reported. After a merge somebody knows of the problem only when both that rule and the rule of the problem allow it, so a merge never shows more.

`HiddenTests` compares the answers on an object with a hidden problem to those on one without.

## Who may work on it {#access}

The people of a team see and work on the problems of their team without another right. Being in the team is: fallback, second, in the rotation or on standby in it, or with a shift that isn't over, by the contact that is linked to the account.

Others need the right on *Problems*, reach the site, and may view the object. **"Everything" (`*`) doesn't include this right.** Otherwise each user of the built-in Read-only group would read what colleagues wrote, and hidden problems wouldn't be hidden. Whoever manages the accounts of the whole tenant sees all. A right on accounts that is limited to sites doesn't count.

A problem can be handed to the teams somebody may view, and to their own.

The change log has problems, rules and settings. The entries of a problem are for who can open it. Webhooks, automation targets and pipelines never hear of a problem, also not with "Everything" (`PERSONAL_TYPES`). It doesn't have what people wrote in their reports. Problems are in no export. Rules can be exported, not imported.

## Parts {#parts}

A `ProblemPart` is an object the team named, with three marks: in a note (`noted`), `suspected` and `at_fault`. They stay apart, or one harmless mention would give a piece of software a bad name. A part at fault is always also suspected. Reopening takes *at fault* back.

A row keeps the name, version, device and type as they were. Named again after an upgrade or a new name, the object gets a second row. So "at fault in 17.9.4" stays true, and a list by type still has modules that are gone. A platform has a version only through the device of the problem.

**A new kind** is one entry in `PARTS`: its right, its page or the tab that shows it, how it is found on a device, and its name. `KindTests` checks the page, the right and the tenant of each. Not in it on purpose: people, contacts, credentials, tokens, key chains, IPsec profiles, settings, and the catalogs behind objects such as statuses and tags.

### Who reads a name {#part-names}

Being in the team gives no right on parts. `parts.find()` is the only way from an id a client sent to an object, and `parts.Sight` the only way from a row to a name. Both ask for the reader's own right to view, in the active tenant.

- The text of a note has the id of the row, `#[<id>]`, never a name. Each reader gets it in `pieces`, and `text` as they may read it. A hidden part is counted, or *a part you can't open*.
- The device of a part, the version of a platform and the other end of a cable each need the right on that device.
- An object that was deleted can't be asked. Its kept name is for who may view that kind at the site it had. A right with a filter can't be checked any more, so it doesn't count.
- An object that is in another tenant now isn't deleted, but hidden.
- The change log doesn't have parts: `ProblemPart` isn't in `AUDITED_MODELS`. An entry would carry the name to everybody who can open the problem. The timeline is the record.
- A list of problems before counts a part only when the reader may view it.
- The search of problems never looks in notes or parts.

### What the field offers {#part-field}

The server limits: six of a kind while nothing is typed, eight while searching, one query per kind however many interfaces there are. Two facts put a part first, and the list shows them: an open alert, and a change by a person in the last 7 days that the reader may see in the change log. Danbyte doesn't suggest a cause.

The browser keeps the chosen parts beside the text and sends `#[kind:id]`. Anything else after a `#` is text.

### Naming a person {#mentions}

`access.people_for()` offers and `tell.tell_named()` asks again in the job, with the same question the page asks: may this account open the problem. The names in the text are the usernames, as in planning. The mail has the note as its reader may read it. It never puts anybody on call.

## Change sets {#sets}

A `ProblemChangeSet` links a problem to a [change set](planning.md#change-sets) that is to fix it. Making, reviewing, approving, merging and undoing one stay with change sets. A set can be linked to several problems, and a problem to several sets. An undo can't be linked: it belongs to the set it undoes. When a problem is merged into another, its sets go along.

- **Two rights, and neither gives the other.** `sets.visible()` is the only way from an id or a link to a set. Making one needs *add* and *change* on change sets. Linking needs *view*, for it changes nothing in the set. All of it also needs the right to work on the problem.
- **Hidden names.** An event about a set has the set, never its name in the text. Each reader gets the name, or *One that you can't open*. `problems_of_set()` does the same on the page of the set. The name of a set that was made here has the number of the problem and the name of the object in it, so who may view the set reads those two.
- **Merge and solve is a merge.** `POST /api/change-sets/<id>/merge/` takes `solve`. So approval, conflicts, rules, propose-only tokens and the words of a refusal are the same, and there is no second way to merge.
- **One transaction.** `sets.solving()` gives the merge its last step. A refusal there undoes the merge. The other way, solving after the merge, could leave a set that is live and a problem that is open, with nobody to tell. A set with more than 100 changes merges in a job. The job does the same as the same person, with their rights of that moment.
- **The question is asked twice**, before the merge and at its end. In between somebody may have closed the problem or taken the set off it.
- **Lines from a merge** come by the signal `planning.signals.change_set_merged`, in the same transaction. Planning doesn't know who listens. An undo is a merge too, so it writes its line the same way. It never reopens: Danbyte can't tell whether the problem is back.
- **Solved?** is asked for the last linked set that went live, until the problem is solved or reopened. It isn't a mail and has nothing to dismiss.

## Two at the same time {#races}

A report takes an advisory lock on the object, then looks for an open problem. So two people at the same moment give one problem. Every change locks the row of the problem and looks at it again. A merge locks both in the order of their ids. A message to all reporters remembers for which reports it was (`asked_of`), so the merge doesn't show it to the others. The lock of the on-call steps is always taken last.

## On-call {#on-call}

A problem goes through the steps of [on-call](on-call.md#alerts), beside alerts. `OnCallAlert` and `AlertDelivery` have an `alert` or a `problem`; the database refuses both, and a row of steps without either.

| | Alert | Problem |
|---|---|---|
| Starts | When it passes a mail channel | At once, in the team of the rule. No channel is needed |
| Stops | Acknowledged, silenced, flapping, root cause | Taken |
| Over | Resolved | Closed, or handed to another team |
| Hears that it is over | Everybody who got it | Only when nobody took it, and not who closed it |

- A joined report sends nothing. When it says that everybody is affected, and no report before it did, the steps start again.
- **Hours.** The rule says when a problem may wake somebody: when everybody is affected, always, or never. This is asked at every step. A problem reported at 15:55 doesn't go on to the second at 16:10 when the hours end at 16:00. It starts again when they begin.
- **A team that waits for its own hours** is never asked outside them, also when everybody is affected or the rule says always. Somebody is asked at the first moment in both the hours of the rule and of the team, and `looked_at` is that moment. When there is none within two weeks, the rule answers `never_open` and nobody can report. A problem that is open when that happens goes by the hours of the team alone. A new rule for such a team has no hours unless they are given.
- **A new report on a problem nobody took** asks the team again when all steps are done and the last mail is four hours old. When nobody in the team can be reached any more, the problem goes to the team of the rule that counts now.
- **Reopened by the reporter.** This counts in the limit of 20 reports an hour. Closing and opening in turn asks the team at most once an hour. Who was told that it is over isn't told again without a new mail before it.
- **Beside alerts.** One person gets a mail at most once a minute. A mail about a problem doesn't count for the next alert, and alerts go first.
- Whoever took a problem hears by the bell only when it becomes everybody.
- The link of the mail takes the problem, as the contact. The page shows what stood in the mail. It leaves out a problem that is with another team by now. The mail also links to each problem; that page needs a login.

## Who hears what {#mail}

A reporter hears by bell and mail when it is taken, when they are asked and when it is closed: one mail per event, however often they reported. It names the team, not the person. The job checks again that the account is on, still in the tenant and may still view the object. `notify_problems` in the preferences turns off the mails, also those to somebody who is named in a note.

All that people write is plain text. Mails escape it, and `core.email.compose` takes line breaks out of the subject.

## Deleting {#prune}

`prune_problems` runs with the daily `danbyte-prune` job. It deletes problems that were closed longer ago than *keep closed problems* says. Without that setting they are kept.
