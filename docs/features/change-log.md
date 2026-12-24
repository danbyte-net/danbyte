---
icon: lucide/history
---

# Change log

Danbyte writes down every change by itself: who, when, and each value before and after.

| Where | Shows |
|---|---|
| **Governance → Change log** | All changes in the tenant. Filter by action, type, user and source |
| The **Change log** tab of an object | The changes of that object. On larger pages it is under **Records** |

Click an entry to see the values before and after. The address of the page keeps your filters, so you can send the link. For your own notes, use the
[journal](journals.md).

## Read an entry {#whats-recorded}

| Source | The change was made |
|---|---|
| UI | In the browser |
| API | With a token |
| Assistant | By the [assistant](assistant.md), for the user it names |
| System | By Danbyte itself: a sync, a job, an upgrade |

- Editing many objects at once gives an entry for each.
- A change that follows from another one has a **cause**, such as the name of an import or a rule.
- **Secrets shown** and **Connected** list who saw a password or opened a terminal. Passwords themselves are never in the log.
- *hidden* stands for an object that you can't view.
- Long texts and large values are shortened.

Results of checks aren't in the change log, and neither are sign-ins.

## Users and permissions {#access}

Pick **Access** in the type filter to see changes of users, groups, permissions, tokens and sign-in. Changes from before 0.22 weren't written down.

| Who | Can read |
|---|---|
| Administrator of all tenants | All of them |
| Tenant administrator | Those about users of the tenant. Names from other tenants are only counted |
| Others | None |

Nobody can change or delete an entry.

## Syncs {#syncs-and-polls}

What a sync changes on an object is written down. That it ran isn't. If you must have a record of every run, a superuser can set **What to save** to **Changes and all syncs** under
[**Settings → Backups & retention → Retention → Change log**](../reference/app-settings.md#backups). Turn on **Show syncs** in the filters to see them.

!!! warning
    A Windows server with 35 scopes and zones then makes about 10,600 entries a day, 4 MB.

??? note "Entries of syncs from before 0.22"
    They stay until a superuser removes them, with **Remove…** on the same card, or on the server:

    ```bash
    .venv/bin/python manage.py remove_sync_entries            # shows what would go
    .venv/bin/python manage.py remove_sync_entries --delete
    ```

    Only entries without a user, a cause or a real change go. `--give-back-disk` gives the space back to the disk. Nothing can be saved while that
    runs, some seconds for each gigabyte.

## How long they are kept {#how-long-entries-are-kept}

| Entries | Days |
|---|---:|
| Changes | 730 |
| Users and permissions | 1,825, and never shorter than the others |
| Syncs, if you save them | 30 |

An administrator of all tenants changes this on the same card. 0 keeps them forever.

How it works inside: [Change log: how it works](../architecture/change-log.md).
