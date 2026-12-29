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
| `config_rules.py`, `config_match.py`, `config_junos.py` | The checks on configurations |
| `connections.py`, `runs.py` | The checks on connections, and their background run |
| `packs.py`, `places.py` | The rule pack, and what it must know about the tenant |
| `whatif.py` | Testing a change before it is made |

## Judging {#judging}

Results aren't stored, but for [configurations](#configurations) and [connections](#connections). A rule becomes one database query, so the numbers are always those of the data as it is. What is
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

## Interfaces {#interfaces}

`compliance/interfaces.py` answers a condition on an interface in SQL, one `EXISTS` for each host. All parts are about one
interface. What is documented is always known, but a link or the state of an address may not be. So each part has two
answers: whether an interface surely fits, and whether it may.

- **At least N** is true when N surely fit, and false when fewer than N may.
- **Every** is false when one that is surely meant surely fails. It is true when none may fail and there is one at all.
- Anything between is **Not checked**. So is **every** on a host with no such interface: a wrong name in a rule would
  otherwise pass everywhere.

The `EXISTS` is inside a `CASE`. PostgreSQL would turn a plain one into a join, and it guesses badly how many
interfaces fit. That took 2.5 seconds for 5,000 devices with 250,000 interfaces. Now each rule takes under one.

The link comes from [`InterfaceLink`](snmp.md#links). The state of an address is the worst of its checks, as on its own
page, and stale counts as down.

Rules that set tags run again after an interface, a cable, an address, a link or the state of an address changed. This is
noted once for each transaction and waits for the next check of tags, so a poll that finds nothing new starts nothing.
Without an enabled rule that sets tags and asks for interfaces, nothing is noted. Bulk changes in the database send no
signal. The nightly run finds those.

`compliance/subjects.py` joins interfaces with what is installed on a host, so that rules, tag rules and the form ask in
one place.

## Support of the operating system {#os-support}

`compliance/os_support.py` works out **OS support** and **Extended support available** from the platforms. A tenant has
few platforms, so they are read once and a condition becomes a list of platform ids. Nothing is stored for each host,
because a stored status would be wrong the day after.

- The dates are the effective ones: what someone entered on the platform, else the end-of-life data. The older check
  **End-of-life status** only reads the end-of-life data.
- Extended support is read from the catalog when asked, and has no column on the mapping.
- Unknown is neither true nor false, as for a host that was not read. One thing differs: a tag that the rule set is removed when
  the date of the platform is unknown, because an operating system without a date is not an old one. With end-of-life data
  switched off, tags stay.
- A passed date is found by the nightly run. New data, other settings, and a changed platform or mapping ask for a check
  at once, if a rule that sets tags asks for these fields.

## One list for two kinds {#one-list}

Tag rules and compliance rules are two models with two permissions. **Governance → Rules** reads both lists and joins them in the
browser (`components/rules/rules.ts`): a compliance rule with `made_from` goes on the line of its tag rule. A joined endpoint
would need the rights of both kinds in one query, and a tenant has hundreds of rules, not thousands. So sorting and filters
stay in the browser as well. A check whose tag rule the reader can't see keeps a line of its own.

The number on a line is about one group of hosts: those with the tag for a tag rule, those that fail for a check. The two
tags of a check are counted apart, never added up. `tagged_counts` counts all rules of a list in the same number of queries.
How many hosts are not checked is slower, so the list asks for it after the lines are there.

## Connections {#connections}

These read all cables of the tenant, so they run in the background and are stored: at 02:45 by the scheduler's
`compliance-connections` job, after an import, when such a rule is saved, or when asked. One run at a time for each
tenant. One that stops without an end is given up after 30 minutes.

An unknown result is never counted as passed. Else the least documented site would look best.

A port could be an uplink when it is of another kind than most ports of the device, or when its *Uplink* is *Always*. So
desk ports patched to an undocumented outlet don't make the result unknown.

## Configurations {#configurations}

`config_match.py` compares a text with the lines of a rule and knows nothing of Django. `config_junos.py` turns both forms of
Junos into one. `config_rules.py` finds the text, runs the check and stores the result.

### What is due {#due}

`ConfigRead` has one row for each object that a rule asks for: where its configuration came from, from when it is, and
`due_at` when it has to be read. A job on the `low` queue takes 200 at a time. All rules of an object are judged with
one read, and nothing is read without a rule that asks.

| Due | When |
|---|---|
| All in a scope | A rule is saved with other lines or another scope |
| One object | A new backup, report or stored version. An Oxidized link that is added, moved, taken away or no longer proposed, for the old and the new device |
| What came into a scope, or got too old | The nightly job `compliance-config` at 02:20 |

A link that changes also drops the result, since what was read may be another device's.

### Sources {#sources}

Oxidized, then what a runner reported, then stored versions. The first with something of the last 30 days counts. A
backup counts only if its status is `success`: one that failed moves the same time while the text stays the old one.

When Oxidized doesn't answer, results stay and the objects stay due. After three silent devices the job no longer waits
for that connection. An unreachable source never becomes passed or failed.

### No text is kept {#no-text}

The text is only in the memory of the job. It isn't in the database, the cache, an argument of the queue, a log line or the text
of an error. Errors are logged by their type, because a message may quote a line. A result has at most 20 lines of each
kind, masked by [`mask_line`](configs.md#masker). **Try it on a device** reads anew each time and stores nothing.

### Marks {#marks}

`ConfigRead.marks` has the line numbers each failed rule is about, written together with `text_id`, the id of the text
they are for. Every answer with a configuration has the `text_id` of its text, and the page draws marks only when both
are the same. So a wrong mark can't come from a text that changed in between.

`core/text_id.py` makes the id: an HMAC with the secret key over the tenant and the text. A plain hash would let whoever
has the database try passwords against it. It is made from the text before anything is masked, and masking keeps the
number of lines. With another secret key the ids no longer fit, and the night reads everything again.

A missing line is marked at the lowest line above it that is there. When the same command is there with another value,
that line is marked too. The text doesn't tell a command that replaces another (`transport input`) from one that adds to
it (`ntp server`), so `compliance/config_commands.py` lists the first kind; what isn't on it has no such mark. There must
be exactly one line of the rule and one of the configuration for a command, right under the same line, and the rule must
not ask for that one itself. In FortiOS every `set` under `config` or `edit` replaces. A Junos statement in braces has the number of the
line it ends on, and an empty one that of the line it starts on. Lines end at `\n`, `\r\n` or `\r`, on the server and in
the browser. At most 1,000 lines of each kind are kept for a rule.

### Who may write one {#who}

Whoever writes the lines, or picks which devices they are tried on, can read a secret letter by letter from who passes:
`community a*`, then `community b*`. So writing takes *view config* on every device of the tenant. At one site isn't
enough. Everybody else sees the result without the lines.

The assistant gets the same answers as the API, masked. What it sends is masked before it is written in its log.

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
