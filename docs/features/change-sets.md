---
icon: lucide/file-stack
---

# Change sets

A change set collects changes without making them live. You work on the normal pages for a day or a week, then review everything and merge it in one step.

Use one when the work only makes sense complete, such as a new office with racks, switches, cables and prefixes. For one edit, a
[planned change](planning/changes.md) is enough.

| To | See |
|---|---|
| Ask for approval, or give it | [Approval](change-sets/approval.md) |
| Undo a merge | [Undo](change-sets/undo.md) |
| Let a script only propose changes | [Propose only](change-sets/propose.md) |
| Use the API | [Change sets API](../reference/api/change-sets.md) |

## Make one {#working-in-a-change-set}

1. Press the change set button in the top bar and choose **New change set**. The top bar now says **Not live**.
2. Add, change and delete as usual. The buttons say **Add to change set**.
3. Choose **Review changes** in the menu of **Not live**.
4. Press **Review**, and settle what isn't *Ready*.
5. Press **Merge**. If approval is needed, press **Submit for approval** first.

Until then, only you and others who open the set see it. Exports, scripts, webhooks and monitoring don't.

**Leave change set** puts it aside. It counts for this browser tab only: other tabs stay live. All sets are under **Organization → Change sets**.

### See Danbyte with the changes {#view}

Beside **Not live**, choose **With changes** or **Live**. With changes, the lists, pages, maps and search look as if the set were merged. What it adds
or changes has an amber edge.

Someone else can look with **See it in Danbyte** on the page of the set. They can't save anything until they press **Back to live**.

- Exports and reports are turned off in this view.
- A set with more than 100 changes shows its last review. Press **Check again** for the present one.

### What can be in a set {#types}

Nearly everything you add by hand. What can't is turned off while you work in a set, with the reason when you point at it:

| Not in a set | Why |
|---|---|
| Users, groups, permissions, sign-in, tokens, settings | They count at once |
| Passwords, keys, webhooks, connections, certificates | Everyone who sees the set would see them. Set them after the merge |
| Scopes, reservations and records on a Windows server | They would be written to the server at once |
| Boards, tasks and planned changes | They are about the work |
| Floor plans, documents, images, notes, monitoring settings, deliveries, blueprints | Not yet |
| Editing many at once, imports, *Sync from type* | Not yet. You can delete up to 200 at once |

## Review {#review}

The review tries every change and undoes it again.

| Result | Meaning |
|---|---|
| **Ready** | Nothing in the way |
| **Conflict** | Someone changed the same field live. Choose **Keep live** or **Keep this set's** |
| **Can't merge** | It isn't possible any more, for example because the name was taken, or you lack a permission |
| **Waiting** | It needs another change that has a problem |

A row also says what comes with it, such as *With 28 interfaces*.

![A change set after its review: what it does in a sentence, then each object that is added or changed, with the old and the new value](../assets/planning/change-set.png)

If another open set changes the same object, the page says so. Whichever is merged second gets a conflict.

The review also asks your [compliance rules](compliance.md#before-saving). What would newly fail is listed at the top. A rule can stop the merge. Someone with
*override_block* on compliance rules can go past it, with a reason.

## Merge {#merge}

Everything goes live, or nothing does. If something changed since the review, nothing is written and the page says what.

The change log names the set, who made it, who approved it and who merged it. You can [undo it](change-sets/undo.md) for 30 days.

A set can be linked to a [reported problem](../monitoring/problems.md#prepare-the-fix-in-a-change-set). The line under its name has the link back.

**Close** puts a set away without merging. You can open it again.

## Who is told {#who-hears-of-it}

When a set is approved, the users who look after its sites get a message with the time and the expected impact. They are told again when the time changes, when
it is live and when it is called off. Pick more under **Also tell**.

They may see the name of a set even if they can't open it. Keep secrets out of the name. Everyone can choose what they get under
[**Preferences → Profile → Task emails**](../reference/app-settings.md#prefs-task-emails).

A set that nobody touched for 30 days reminds those who worked on it.

## Permissions {#permissions}

| To | You need, on change sets |
|---|---|
| See sets, and comment | *view* |
| Start one | *add* |
| Add to it, review, submit, close | *change*, and for each change what you would need live |
| Merge | *merge*, and the same |
| Undo | *add* and *change* to prepare it, *merge* to do it, and what each object needs |
| Approve | *approve* or *approve_business*. See [Approval](change-sets/approval.md#permissions) |
| Merge without approval | *merge_unapproved* |

*merge_unapproved* must be given by a permission that names **Change sets**. A permission for all objects doesn't include it, and neither does any role
from Danbyte.

With permissions for some sites, you see your own sets and those that change something at your sites. What you can't view is only counted.

## Limits {#limits}

| | |
|---|---:|
| Changes in a set | 1,000 |
| Reviewed and merged in the background | From 100 changes, or when the review took over 10 seconds |

How it works inside: [Planning and change sets: how it works](../architecture/planning.md#change-sets).
