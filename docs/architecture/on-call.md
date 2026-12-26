---
icon: lucide/phone-call
---

# On-call: how it works

How Danbyte decides who is on call, and why. For developers of Danbyte. The endpoints are in the [On-call API](../reference/api/on-call.md).

| Module in `oncall/` | What it does |
|---|---|
| `schedule.py` | The rules. No database, and no "now" of its own |
| `roster.py` | Reads teams from the database, in a constant number of queries, and gives them to the rules |
| `turns.py` | Writes down who was on call, every minute |
| `api.py` | The API |

The schedule, the badge, the gaps and the job all ask the same function, so they can't disagree.

## From rules to spans {#spans}

Every moment at which the answer can change cuts the window into pieces: a handover, the start or end of a shift, of an absence, or of the hours of the team. Within a piece nothing changes, so it is decided once, at its start. Pieces with the same answer are joined again.

The spans are `[start, end)` in UTC. They cover the whole window and never overlap. `tests_schedule.py` checks this for 400 random teams.

## Who wins {#overlap}

1. Outside the hours of the team: `off_hours`.
2. A cover, then a shift, then the rotation.
3. Two of the same kind: the one that starts last. When they start together, the newest.
4. Is that person away: the cover named in the absence. Without one, or when the cover is away too, the next in the rotation who isn't away. A shift planned by hand has no next.
5. Can that person not be reached: a gap.

In a rotation, the one with the newest `starts_on` counts from its own first handover. Until then the last turn of the old one goes on. That's why a change from a later day is a new row: the days before it keep their answer.

## Clock changes {#clock}

A turn starts at `first day + n × days`, at the handover time **on the clock of the team**. It is not a number of hours. A turn over a clock change is an hour shorter or longer, and the handover stays at 08:00.

| Case | The moment |
|---|---|
| The time doesn't exist (02:30 in spring) | The moment the clock jumps |
| The time comes twice (02:30 in autumn) | The first |

The hours of a team follow the same rule. `instant()` is the only place that turns a clock time into a moment.

## Gaps {#gaps}

A gap is time in the hours of the team when nobody can be reached: `nobody`, `away`, `account_off` or `no_email`.

Somebody who is away is passed over, because that is planned. Somebody without an email address or with a login that is turned off is **not**. The turn becomes a gap, and it shows. Otherwise the next person would be on call without knowing it.

## The past {#past}

`oncall_turns` runs every minute and writes `OnCallTurn` rows, with the name of the person copied. The schedule uses them until now, and the rules from now on. So a changed rotation doesn't change who was on call last week, and a deleted contact keeps its name there.

- A row grows while the answer stays the same. A new row only starts when it changes.
- The rows of the teams are locked with `SKIP LOCKED`. A second worker in the same minute skips them and writes nothing twice.
- After a stop, the job fills in what it missed from the rules as they are then, at most 31 days back.
- Tenants that are turned off are left out.

## Contacts that are deleted {#contacts}

A fallback, a second, a member of a rotation, or somebody with a shift or cover that isn't over can't be deleted. The answer names the team. Somebody who covers an absence that isn't over can't be deleted either. Without this the delete would leave a hole that nobody sees.

Shifts that are over don't hold a contact. Neither does a rotation, two days after a newer one took over: two days, because the old one can go on into the first day of the new one, in any time zone.

## Rights {#rights}

- A rotation or shift is part of its team. Adding, changing or deleting one asks for *change* on the team and is logged on the team.
- Viewing a team shows name, phone and email of its people, also people who are hidden from the reader elsewhere. Who to call must not depend on the right on contacts.
- So a contact id is only taken when the writer may view that contact, or it already is in a team they may view. Otherwise somebody could put any id in a team to read its phone number.
- An absence reaches the teams of every site. A right limited to sites only reads it.
- The assistant can read teams and can't change anything on call.
