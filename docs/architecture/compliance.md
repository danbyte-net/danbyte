---
icon: lucide/shield-check
---

# Compliance: how it works

How [Compliance](../features/compliance.md) judges objects, and the reasons. For developers of Danbyte. The code is in
`compliance/`.

| Module | What it does |
|---|---|
| `engine.py` | Judges rules |
| `fields.py` | The fields and operators a condition can use |
| `eol.py`, `vuln_rule.py` | The checks on end of life and vulnerabilities |
| `connections.py`, `runs.py` | The checks on connections, and their background run |
| `packs.py`, `places.py` | The rule pack, and what it must know about the tenant |
| `whatif.py` | Testing a change before it is made |

## Judging {#judging}

Results aren't stored. A rule becomes one database query, so the numbers are always those of the data as it is. What is
stored is what users decide: acknowledged or snoozed.

A rule may take 5 seconds. One that takes longer is shown as broken. Only the list is cut at 5,000, never the count. The
old checks on one field that isn't a column are the exception: they stop at 5,000 objects and say so.

A rule that names a deleted role is *broken*. If that counted as "matches nothing", the rule would pass and nobody would
notice. In the same way, a rule without data to judge is *not checked* and not passed.

Conditions store ids, so renaming a role changes nothing. The lists follow the site scope of the user, but the counts
don't.

### Acknowledged and snoozed {#triage}

An acknowledgement belongs to one occurrence. It is cleared when an evaluation finds that the object passes, and written
in the change log by *Compliance*. No job does this. So if an object passed and failed again between two evaluations, it
stays acknowledged. A snooze belongs to a date and ignores what the object does.

*Compliance triage* is a permission of its own, so that somebody can go through violations without changing the rules,
and the other way round.

## Connections {#connections}

These read all cables of the tenant, so they run in the background and are stored: at 02:45 by the scheduler's
`compliance-connections` job, after an import, when such a rule is saved, or when asked. One run at a time for each
tenant. One that stops without an end is given up after 30 minutes.

An unknown result is never counted as passed. Else the least documented site would look best.

A port could be an uplink when it is of another kind than most ports of the device, or when its *Uplink* is *Always*. So
desk ports patched to an undocumented outlet don't make the result unknown.

## Testing a change {#what-if}

The change is made in a transaction, judged and undone. A change set is judged as a whole, so that a switch and its
uplinks added together are judged together.

Judged are the objects that change and those whose rules read them: both ends of a cable, what hangs on a PDU, the
prefix of a gateway. At most 5,000 of each type. A change to a shared entry such as a role concerns too many, and is
left for the next evaluation. Vulnerabilities are read as they are before the change.

An import isn't tested, because its check tries and undoes one row at a time. There is no moment at which the whole file
is in place.

`override_block` is never part of a grant on *All object types*, and the right to merge without approval doesn't include
it.

## The pack {#packs}

Each rule of the pack remembers what the pack gave it. An update writes only the parts that are still the same: name,
severity, description, guide, object types and check. A deleted rule is remembered too, so that it doesn't come back.

### Places {#places}

A pack never names a role or status. It names a *place*, such as `access-switches`, and describes it: the catalog, a
line on what belongs there, words to guess by, and places that must hold other rows. All of it is plain data in
`Pack.places`, so that a pack from a file can bring its own. `CompliancePlace` has the tenant's answer for each key, and
two packs with the same key share it.

A guess for a place with `ask` is only filled in, and no rule uses it before it is saved. Status *Active* and the
loopback role come with Danbyte, so they are used unasked, and only by their whole name.

A new answer goes to the added rules through the same comparison as an update of the pack. A rule from before the
question keeps its roles, and they show as the answer.

## Tests

`compliance/tests*.py`.
