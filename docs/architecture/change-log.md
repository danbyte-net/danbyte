---
icon: lucide/history
---

# Change log: how it works

How the [change log](../features/change-log.md) is written and read. For developers of Danbyte. The app is `audit/`.

## What is written

- Every model in `AUDITED_MODELS` (`audit/apps.py`) is logged when it is saved or deleted. A new model that users edit belongs there.
- An entry has the changed fields and a copy of the object before and after, with the names of related objects, so that it can be read after they are gone.
- A value over 8 KB isn't copied. A structure is shown as its keys and size, a text as its start and length. One copy of an object is at most 64 KB. The code of scripts and templates is kept whole, because older versions are read back from the log.
- A stored topology layout can be megabytes, so only the parts that changed and the sizes are kept.
- Columns that the system keeps for itself, such as *last sync*, are left out. An entry with nothing else isn't written. Before 0.22 it was, and one PRTG connection with 400 groups made 85 MB a day.
- `audit.context.cause` names what a change follows from. An Outpost writes as `outpost:<name>` and has no user, because there is none.

## What a reader sees

Names in an entry are checked against what the reader may view now. A related object they can't view is *hidden*: `null` in the API, with `old_hidden` and `new_hidden`, and listed in `hidden_related`. For a reader with limited permissions a deleted object is hidden too, because its site can't be checked any more. Titles made from names, such as those of flows and support coverage, are masked in the same way, also in the search of the log.

Entries about users and permissions belong to the installation. A tenant administrator gets those that concern the tenant. Names from other tenants are only counted ("2 outside this tenant"). `Reader` in `audit/access.py` does that when an entry is read. Older entries about a deleted user or group have only the names of its permissions; there it shows those that are a permission in this tenant today.

## Clearing up

`audit/retention.py` deletes in batches of 5,000, so that no transaction is large. A shorter time for access entries than for the others is raised to theirs, because it would lose exactly those first.

## API

`GET /api/changelog/`: `access=1` for users and permissions, `routine=1` to include syncs (`routine: true` on the entry). An event such as a shown secret has `facts` (`key`, `label`, `value`).
