---
icon: lucide/undo-2
---

# Undo a merge {#undo}

You can undo a merged [change set](../change-sets.md) for 30 days.

1. Open the set and press **Undo merge**. Nothing is undone yet.
2. Read what will happen: what was added is deleted, what was changed goes back, and what was deleted comes back.
3. Settle the conflicts and press **Undo**.

It is done in one step, or not at all. If your tenant asks for approval, the undo needs it too. Afterwards the set says **Undone**, and **Merge again** brings it back.

## Work that was done since {#work-done-since}

It is kept, unless you choose otherwise.

| Since the merge | You see | Choose |
|---|---|---|
| Someone changed the same field | **Conflict** | **Keep live** or **Keep this set's** |
| Someone changed or uses an object that was added | **Conflict** | **Keep it** or **Delete it anyway** |
| The place of a deleted object was taken | **Can't merge** | Free the place, or take this change out |

**Keep it** also keeps what the object needs, such as its rack and site.

## What doesn't come back

- Passwords and keys
- Permissions that someone had on the object
- Links to PRTG, Zabbix, Oxidized and others
- What monitoring and discovery had recorded

The page lists these for each object before you confirm.

If a merge can't be undone, the page says why: more than 30 days have passed, or it deleted more than Danbyte keeps.
