---
icon: lucide/trash-2
---

# PRTG: delete and retire

When you delete a device or VM in Danbyte, PRTG goes on monitoring it unless you say otherwise.

## Remove it from PRTG when you delete it {#delete-with-prtg-cleanup}

Tick **Also remove from PRTG** in the delete dialog. It shows when the device is linked, and you need *change* on PRTG
device links.

| The PRTG device was | Then |
|---|---|
| Created by Danbyte | It is deleted in PRTG, with its sensors and history |
| Not created by Danbyte | Choose **Pause in PRTG instead**, or **Delete it anyway** and confirm its name |

When you delete many at once, those that Danbyte didn't create are always paused.

**Remove from PRTG on delete** on the connection ticks the box for you.

The device is deleted in Danbyte also when PRTG doesn't answer. The result is a message on the screen and a note in the
tenant's journal.

## Rules for retired devices {#retirement-rules}

A rule pauses or deletes the PRTG device when the status or a tag changes in Danbyte.

1. On the PRTG page's **Overview**, under **When objects retire**, press **Add rule**.
2. Choose statuses, tags or both. One of the statuses must match, and one of the tags.
3. Choose the **Action**.

| Action | What happens |
|---|---|
| **Pause in PRTG** | It is paused until the device no longer matches. Then Danbyte resumes it |
| **Delete in PRTG** | It is deleted, with its sensors |
| **Leave in PRTG** | Nothing. The rules after it aren't tried |

The first rule that matches is used, lowest **Order** first. Each result waits in the
[review queue](register.md#working-the-queue).

!!! warning "Deleting by itself"
    A delete waits for you unless **Apply automatically** is on in both the rule and the connection.
    **Delete devices Danbyte did not create** lets the rule delete devices you made yourself in PRTG. Deleting also
    removes their history there.

- Rules also apply to devices set to **Exclude from PRTG**.
- A device that somebody paused or resumed by hand in PRTG is left alone.
- Maintenance windows don't change a pause made by a rule.
