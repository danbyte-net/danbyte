---
icon: lucide/shield-check
---

# Compliance

Compliance lets you write **rules** about your own data - "every prefix must have
a description", "active IPs need a DNS name", "devices need a serial number" - and
then see every object that breaks them, on demand.

Danbyte **adds no rules by itself**. Start from the [Data quality
pack](#rule-packs), which you add with one button, or build your own. You'll
find everything under **Governance → Compliance** in the sidebar.

## How a rule works

A rule has three parts:

- **Applies to** - one or more object types: prefix, IP address, device,
  VLAN, VRF, site, virtual machine. One rule can cover devices *and* virtual
  machines.
- **Scope** - which of those objects the rule judges, written with the same
  builder as the [advanced filter](saved-views.md#advanced-filter-expressions):
  *Device role is any of Server* and *Tags is any of production*. No scope
  means every object of the chosen types.
- **Check** - what each object in scope must satisfy: **Conditions** you
  build the same way (*Owner is not empty*, *Name matches `^sw-`*), or one of
  the computed checks - end-of-life status, support coverage, software
  target.

An object fails the rule when it is in scope and does not pass the check. When
you open the Compliance page, Danbyte evaluates every enabled rule against
your live data and lists the objects that fail. The results are not stored -
they are always computed fresh from the current data. What is stored is what
your team decides about a violation: acknowledged, or snoozed until a date
(see [Triage](#triage-acknowledge-and-snooze)).

## Start with the Data quality pack {#rule-packs}

While a tenant has no rules, the Compliance page opens with the **Data
quality** pack: sixteen rules, each with how many of your objects would fail
it right now, counted over what you may view. Fourteen are ticked; the last two
lean on your cabling and come unticked. Untick the ones you don't want
and click **Add**. Nothing is saved until you do. Later, **Rule pack** on the
Rules tab opens the same list.

| Rule | Severity | Judges | Fails |
|---|---|---|---|
| No known exploited vulnerabilities | Critical | Active devices and VMs | An open match in CISA KEV |
| Software is not past end of life | Warning | Active devices and VMs | Platform past end of life |
| Support has not expired | Warning | Active devices | Contract or warranty ended. A device that never had either passes |
| Devices have a status | Warning | Every device | No status |
| Active devices have a site, a role, a device type | Warning | Active devices | The field is empty (three rules) |
| Active devices have a management IP | Warning | Active devices except passive gear and stack members other than the master | No primary IP and no out-of-band IP |
| Active devices have a serial number | Info | Active devices except passive gear | No serial number |
| Active virtual machines have a primary IP | Info | Active VMs | No primary IP |
| VLAN and prefix are at the same site | Warning | Active prefixes with a VLAN | The VLAN belongs to another site |
| Subnets with hosts have a site | Info | Active subnets with addresses | No site |
| Subnets with hosts have a gateway | Info | Active subnets with addresses and *Automatic gateway* on | No gateway |
| Subnets say what they are for | Info | Active subnets | No description, no role and no VLAN |
| Access switches have two uplinks | Warning | Active devices in your access switch role | Fewer than two different distribution or core switches ([uplinks](#uplinks)) |
| Redundant power supplies are on two feeds | Warning | Active devices with two or more power supplies | All on one feed, or on one side ([power](#power-feeds)) |

- **Active** is your *Active* status, whatever its color; if there is none,
  the default status of the object type. Planned, staged, offline and retired
  objects are left alone.
- **Passive gear** is a device whose role is a patch panel, that has power
  outlets, or that has no interfaces.
- **Subnets** leave out loopback blocks (a prefix with an address in the
  *Loopback* role), host routes and point-to-point links (/30 and longer, /126
  and longer in IPv6). A *Container* prefix is not active.
- The uplink rule looks for device roles with the slug `access-switch` or
  `access`, and `distribution-switch`, `distribution`, `core-switch` or `core`.
  Without them it reads *Not available*: build your own with your roles. With
  more than 10,000 cables the last two are counted once they are added.
- A **gateway** is the prefix's own gateway field, an address in it whose IP
  role is a gateway, or an [FHRP group](../ipam/vlans.md)'s virtual IP. Turn off
  **Automatic gateway** on a prefix that needs none.

The rules you add are ordinary rules of your tenant: edit, switch off or
delete them as you like. The rule's page names the pack under **Record**, and
what you have **Edited since**.

### When a pack changes

A new release may change a pack's rule or bring a new one. Nothing changes in
your tenant until you say so: **Rule pack** on the Rules tab then shows how
many updates there are, and the list says what each would do.

- A part you left as the pack gave it takes the pack's new value.
- A part you edited is **kept**, and the list says so. The parts are the name,
  the severity, the description, the guide, what the rule applies to, and the
  check.
- A rule you **deleted** never comes back by an update. Tick it to add it
  again.
- A rule you left out stays out; a rule new in the pack is offered ticked.

Adding rules needs *add* on compliance rules, and updating them *change*.

## Before a change is live {#before-saving}

Rules are also asked *before* a change is made, in two places:

- the **review** of a [change set](change-sets.md#review): the whole set at
  once, so a switch and its two uplinks added together are judged together;
- **Apply** on a [planned change](planning/changes.md#apply-it).

Both run the change for real, look, and undo it. Listed is only what is new:

| | |
|---|---|
| **Would fail** | An object newly fails the rule. A warning; it can go ahead |
| **Blocks** | The same, for a rule with **Block merging** on. It stops |
| **Would be unknown** | A [connection rule](#connections) could tell before and can't any more, such as after the last uplink cable is removed. Never stops anything |
| **Would pass** | An object that fails now would pass |

What failed already is not listed and never blocks. Neither does a rule that is
broken or [not checked](#not-checked).

Checked are the objects the change touches and the ones whose rules read them:
the devices at both ends of a cable, also through patch panels, what is plugged
into a PDU, the prefix of a gateway address, what a deleted object was used by.
Changing a shared entry, such as a device role or a region, concerns
everything that uses it; that is left to the next evaluation. Known
vulnerabilities are read as they are now: new matches follow after the save.

**Not checked:** ordinary saves, bulk edits, imports and blueprint deployments,
staged ones included. An import's **Check all rows** tries and undoes one row
at a time, so there is no moment at which the whole file is in place to judge.

### Going past a rule that blocks {#past-a-rule}

Only the right **override_block** on compliance rules does, with a reason. The
reason goes in the change log of everything that is written, and on the change
set's **Activity** or in the object's journal. The right to merge without approval
does not include it, no built-in role has it, and a grant on *All object types*
never carries it. Superusers have it.

Whoever can approve change sets gets the bell and a mail, as
when a set is merged without approval, with the rule, the reason and who did it;
one message when a set does both. For a planned change the bell rings for the
task's assignees and for the people who can edit compliance rules.

## Create a rule

1. Go to **Governance → Compliance** and open the **Rules** tab.
2. Click **Add rule**.
3. Fill in the rule:

   | Card | Field | What it does |
   |---|---|---|
   | Rule | **Name** | A short label for the rule. |
   | Rule | **Severity** | `Critical`, `Warning`, or `Info`. Used for sorting and triage - it does not block or enforce anything; **Block merging** does. |
   | Rule | **Description** | Optional note explaining the rationale. |
   | Rule | **Enabled** | Turn the rule off to skip it during evaluation without deleting it. |
   | Rule | **Block merging** | Stop a change that would make an object newly fail this rule ([before a change is live](#before-saving)). Off by default. |
   | Remediation | **How to fix** | Optional **Markdown remediation guide** - step-by-step instructions rendered wherever the rule's violations appear (see below). |
   | Applies to | **Object types** | Toggle the types the rule covers; at least one. |
   | Applies to | **Only objects where** | The scope. Leave it empty to judge every object of the chosen types. |
   | Check | **Check** | **Conditions** (the default), **End-of-life status**, **Support coverage**, **Software target**, **Known vulnerabilities**, or one of the [connection checks](#connections): **Uplinks**, **Power on two feeds**, **Single point of failure**. |
   | Check | **Must match** | For Conditions: what every object in scope must satisfy. |

4. Watch the **Preview** under the form: how many objects are in scope and how
   many fail, per type, with a sample of the failing ones. It refreshes half a
   second after you stop editing and counts only the objects you may view.
   Saving never waits for it.
5. Save. The rule starts being evaluated immediately.

### Scope and conditions

The scope and the conditions are built the same way: rows of *field ·
operator · value* in groups. Each group matches **All** or **Any** of its rows;
**+ Condition** adds a row and **+ Group** a nested group, up to three levels -
`(type is Device and device type is C9300) or type is Virtual machine`.
On a phone each row stacks, with the value on its own full-width line.

The fields depend on the chosen types. A device or VM offers name,
description, software version, status, device role, platform, site, region,
cluster, primary IP, tags, **device profile**, **profile state** and its custom
fields; a device adds device type, manufacturer, location, rack, serial
number, asset tag, warranty end, order reference and expected date; a VM adds vCPUs, memory, disk, VM group
and host device. A device also has these fields for scopes:
**Passive gear** and **Stack member** (as in the [pack](#rule-packs)), **Two power
supplies** (or more) and
**Out-of-band IP**. A prefix has **Gateway**, **Automatic gateway**, **IP
addresses** (any in it), **IP roles in it**, **Prefix length**,
**Point-to-point or host route** and **VLAN's site** (*Same site* or *Another
site*; empty when the VLAN or the prefix has none). Prefixes, IP addresses, VLANs, VRFs and sites have their own
lists (an IP address's role is **IP role**, a different catalog from a
device's role). Layout data and other internal fields are never offered.

| Operator | Applies to | Matches when |
|---|---|---|
| **is any of** / **is none of** | Catalog rows (status, role, site, tag, profile, …), choices, object type | The value is one of the picked rows - or, for tags and profiles, the object has any of them / none of them |
| **is** / **is not**, **contains** / **doesn't contain** | Text | Compared case-insensitively |
| **matches** / **doesn't match** | Text | A regular expression, PostgreSQL's dialect, case-sensitive |
| **is**, **>**, **<**, **>=**, **<=** | Numbers and dates | Compared as numbers or dates |
| **is empty** / **is not empty** | Every field | The field has no value (blank text counts as empty) |

Catalog values are picked from the catalog and drawn as their pills; a rule
stores their ids, so renaming a role or a tag never changes a rule.
**Device profile is any of** *RDS-Server* also matches objects given a child
profile such as *RDS-Server-HR*.

### Several object types

When a field exists on only some of the chosen types, its row carries a
marker such as **Devices only**, and on the other types the field reads as
empty: *Device type is any of C9300* is false for a VM, *Device type is
empty* is true. The **Object type** field lets a rule say which branch is
for which type. A field that none of the chosen types has cannot be saved.

The end-of-life, software target and known vulnerabilities checks apply to
devices and VMs, support coverage to devices; the **Check** list offers what
suits every chosen type.

### Check types

| Check | Passes when… | You provide |
|---|---|---|
| **Conditions** | The object matches **Must match**. | The conditions |
| **End-of-life status** | The platform's [end-of-life status](end-of-life-data.md#compliance-rules) is not the one picked. Devices and virtual machines only. | What it fails on: *End of life*, *Support ending or ended*, or *No end-of-life data*; **Include installed software** also fails on the [installed software](applications.md#installed-software) (off by default) |
| **Support coverage** | The device's [support coverage](support-coverage.md#compliance-rules) is not one the check fails on. Devices only. | What it fails on: *Expired or not covered*, *Expiring, expired or not covered*, or *Expired* (a device that never had cover passes) |
| **Software target** | The object's [software version](lifecycle.md#software-target) equals its platform's target version. Passes when the platform has no target. Devices and virtual machines only. | Optionally **Fail without a version**, so a blank software version fails too (otherwise it passes) |
| **Known vulnerabilities** | The object has no open [vulnerability match](vulnerabilities.md#compliance-rule) that meets the condition, leaving out matches an [exception](vulnerabilities/exceptions.md) covers. Devices and virtual machines only. | What it fails on (`vuln_fail_on`): *In CISA KEV* (`kev`), *Priority fix first* (`fix_first`), *Priority high or fix first* (`high`), or *CVSS score at or over* (`cvss`, with `cvss_min` from 0.1 to 10). **Also by version only** (`vuln_version_only`, off): count [matches by the version in a banner](service-discovery.md#what-a-banner-says-about-vulnerabilities) as well |

| **Uplinks** | The device reaches enough different devices of the roles you pick ([below](#uplinks)). Devices only. | **At least**, the **device roles**, and **Count stack members separately** |
| **Power on two feeds** | The device's power supplies lead to two feeds ([below](#power-feeds)). Devices only. | - |
| **Single point of failure** | No single device takes the site down ([below](#single-point)). Sites only. | - |

Every check takes the scope.

## Checks on connections {#connections}

Three checks follow your cables and dependencies instead of a field. Each says
one of three things about an object:

| Result | Means |
|---|---|
| **Failed** | What is documented shows the problem. A violation like any other. |
| **Unknown** | Too little is documented to say. Not a violation, and never counted as passing. |
| **Passed** | What is documented shows it is fine. |

Every result says why: *1 uplink (sw-dist-1, 2 cables), needs 2*.

### Uplinks {#uplinks}

*Access switches need two uplinks to distribution switches*: choose **Uplinks**
as the check, pick *Access switch* under **Only objects where**, leave **At
least** at 2 and pick *Distribution switch* as the role.

- An uplink is a cable to a device with one of the roles you pick. Cables are
  followed through patch panels to the far end.
- Different **devices** count, not cables: two cables to one switch, bundled or
  not, are one uplink.
- A [stack](../dcim/devices.md) counts as one device, on both ends, and is
  judged on its master. **Count stack members separately** counts and judges
  each member.
- Cables in a planned status, *Planned* or *Not connected* are left out.
- **Unknown** when the device has no network cables recorded, or when it has
  too few uplinks and a cable that could be another one is not documented to
  its far end. A port could be an uplink when it is of another kind than most
  of the device's ports, or its **Uplink** is *Always*; not when that is
  *Never*. So desk ports patched to an undocumented outlet do not matter.

### Power on two feeds {#power-feeds}

Each power supply is followed from the device to its PDU outlet, on to the
PDU's inlet, and so to the [power feed](power.md).

- **Failed** when every supply is on one feed, when there is only one supply,
  or when all feeds are recorded as the same **side**, A or B.
- **Unknown** when a supply does not lead to a feed and the others don't
  already reach two, or when no power supplies are recorded. An outlet that
  names no inlet is taken to be fed by its PDU's only one.

### Single point of failure {#single-point}

Reads the [device dependencies](../dcim/dependencies.md) of the site's devices. A site
fails when losing one device, at the site or elsewhere, takes down everything
there except what that device itself depends on. Devices that back each other
in a redundancy group don't count alone.

**Unknown** when fewer than half of the site's devices have dependencies
recorded. Passive gear and planned devices are not counted.

### When they run {#connection-runs}

These checks read the whole tenant's cabling, so a background job works them
out and the pages show the stored result with its time. It runs

- every night at 02:45 (the scheduler's `compliance-connections` job),
- after an import, from a file or from NetBox,
- when a connection rule is saved,
- on **Evaluate now** on the Compliance page and **Check now** on the rule.

One run works at a time per tenant; asking during one starts another after it.
Until a new or changed rule has run it reads *Waiting for the first check*. A
run that stops without finishing shows as failed after 30 minutes and no longer
blocks the next.

A rule's **Results** tab lists its objects under **Failed**, **Unknown** and
**Passed**. A device or feed you may not view reads *(restricted)* in the text.

### Rules from before conditions

Rules made before conditions keep their single-field checks - **Field must
be set**, **Field must be empty**, **Field must match a pattern**, **Must carry
a tag** and **Custom field must be set** - and judge exactly what they did.
Editing one shows its check with **Convert to conditions**, which rewrites it
as a condition (a pattern becomes *is empty* or *matches*, because the old
check passed a blank value); nothing is converted unless you save. Note that
a converted pattern runs as a PostgreSQL regular expression instead of a
Python one - named groups `(?P<name>…)` are not supported there. A support
coverage rule's **tag** moves into the scope the next time it is edited, when
the slug names exactly one tag.

### Rules that are not checked {#not-checked}

A rule with nothing to judge on shows **Not checked** with the reason. It
counts neither as passing nor as failing, and its acknowledgements stay:

| Check | Not checked while |
|---|---|
| End-of-life status | End-of-life data is off, or no platform has any yet (unless it fails on *No end-of-life data* or includes installed software) |
| Known vulnerabilities | Vulnerability data is off, or none has been fetched yet |
| Support coverage, failing on *Expired* | No device has a support contract or a warranty |

It starts working by itself once the data is there.

### Broken rules

A rule whose scope or conditions name a row that no longer exists - a deleted
role, say - shows **Broken** with the reason, and counts nothing until it is
edited. A missing reference is never read as "matches nothing", which would
let the rule pass silently. A rule whose query runs longer than five seconds
shows *The rule took too long to evaluate* the same way.

## Read the results

The Compliance page has three tabs: **Overview** (where it opens),
**Violations** and **Rules**. Each one runs the enabled rules against your
live data when it opens; **Evaluate now** in the header runs them again, and
the header says when the figures were taken.

### Overview

The Overview is the page to keep open. Worst things come first.

- **Figures** across the top: how many rules are enabled, how many pass, how
  many have violations, how many objects fail at least one rule, and the open
  violations per severity (**Critical**, **Warning**, **Info**). Click a
  severity or **Objects in violation** to open the Violations tab filtered to
  those open violations; click **With violations** to show only failing rule
  cards.
- A [broken](#broken-rules) rule or one that was [not checked](#not-checked)
  is not counted as passing. Neither is a rule that nothing fails but that is
  [unknown](#connections) for some objects; its card shows *12 unknown*.
- **Rule cards**: one per enabled rule, with its object type, condition,
  severity, and result. A passing rule shows **OK**; a failing one shows its
  open violations in its object type - "3 devices", "1 prefix" - tinted by
  severity. Click the count to open the Violations tab filtered to that rule.
  Violations someone has acknowledged or snoozed show as **N triaged** beside
  it. Cards sort worst first: open critical failures, then warning, then info,
  then the rules that pass. **Search rules…** narrows by name,
  **Hide passing** drops the rules that pass, and **Group** sorts the cards
  under severity or object type headings.
- **Top offenders**: the ten objects failing the most rules, with their worst
  severity and the rules they fail. Click the count for that object's
  violations.

The figures count every object, whatever you may view; the top offenders name
only objects you can open.

### Violations

The **Violations** tab lists every object that currently fails a rule, worst
first: severity, then open before triaged. It holds up to 5,000 violations: with
more, the least severe are left out, and the counts per rule stay whole. Each row shows the severity, the
object (linked to its page), its type, the rule (linked to the rule's page),
the object's site, and the triage state. A known vulnerabilities violation
names its worst three records (`detail`, e.g. `CVE-2023-20198 (KEV),
CVE-2024-1234 and 4 more`) and carries `link`, the object's vulnerabilities
(`/devices/<id>?tab=vulnerabilities`): the records beside the object name
open that tab, here and on a device's compliance page. You can:

- **Search** by object or rule name.
- **Filter** on the rail by **State**, **Severity**, **Rule**, **Object type**,
  **Site** and **Tags**, each value with a live count.
- **Group by rule**: one collapsible header per rule, with its severity and
  how many objects fail it.
- **Save the view** with the saved-views menu beside the search box, like any
  list page.
- **Export** the rows from the table's Export menu (HTML / CSV / Print to PDF).

### Triage: acknowledge and snooze

A security team needs to say "seen, we know" without changing the rule. Tick
rows on the Violations tab and use the bar that appears:

| Action | What it does |
|---|---|
| **Acknowledge** | Marks the violations seen. They stay in the list as *Acknowledged*, with who and when, and leave the open counts until the object passes the rule. |
| **Acknowledge until…** (the arrow) | The same with an end date: 30 days, 90 days, 1 year or a picked date, at most five years. After it they read as open again. |
| **Snooze until…** | Takes them out of the open counts until a time: 1 day, 7 days, 30 days, or a picked date (the start of that day). At that time they read as open again. At most 366 days. |
| **Reopen** | Clears an acknowledgement or snooze, back to open. Shown when the selection holds triaged rows. |

An optional **Note** goes with the action and shows in the row. Triage is
kept per rule and object, and the two kinds end differently:

- **An acknowledgement covers this occurrence.** When an evaluation finds the
  object passing the rule, the acknowledgement is cleared, so if it fails
  again it shows as open. The clearing is recorded in the
  [change log](change-log.md) and as a journal note on the rule and the
  object ("Cleared: the object passed …"), by *Compliance* rather than a
  person. With an end date it also ends on that date, passing or not.
- **A snooze lasts until its date**, whether the object passes or not. If it
  fails again before then, it is still snoozed; after that it is open.

A violation both acknowledged and snoozed keeps its snooze (and its note)
when the acknowledgement clears. The check runs whenever the Overview,
the Violations tab or a rule's Results tab is evaluated, for the rules that
evaluation covers; there is no background job, so a violation that passed
and failed again between two evaluations stays acknowledged. **Reopen**
clears either kind by hand. Deleting a rule drops its triage. Config drift
is not triaged here; it clears when the device's configuration matches
again.

Triage needs the *change* permission on **Compliance triage**, its own
permission apart from compliance rules: editing rules does not let you
triage, and triage does not let you edit rules. The built-in Administrator
and Operator groups hold it; Read-only can view triage but not change it.
Every object in the selection must be one you can view: a site-limited user
triages only their own sites' objects. Each action is recorded in the
[change log](change-log.md) and as a journal note on the rule and on each
object.

### Filters live in the URL

Every filter on the page is kept in the query string, so a view is
**shareable and bookmarkable** and survives the browser's back/forward buttons.
For example:

```
/compliance?tab=violations&severity=critical,warning&type=device&q=core
/compliance?tab=violations&rule=<rule-id>&state=open
/compliance?tab=violations&device=<object-id>
/compliance?tab=violations&site=<site-id>&tag=pci&group=rule
/compliance?failing=1&by=severity
```

| Parameter | Tab | Meaning |
|---|---|---|
| `tab` | | `overview` (the default), `violations` or `rules`. |
| `q` | Violations | Free-text search over object and rule name (the search box). |
| `severity` | Violations | Comma-separated severities (`critical`, `warning`, `info`). |
| `type` | Violations | Comma-separated object types (`device`, `prefix`, …). |
| `rule` | Violations | Comma-separated rule ids. |
| `device` | Violations | A single object id - only that object's violations. |
| `site` | Violations | Comma-separated site ids; `none` for objects without a site. |
| `tag` | Violations | Comma-separated tag slugs - objects carrying any of them. |
| `state` | Violations | Comma-separated triage states (`open`, `acknowledged`, `snoozed`). |
| `group` | Violations | `rule` groups the rows under one header per rule. |
| `rq` | Overview | Search over rule names. |
| `failing` | Overview | `1` hides the rules that pass. |
| `by` | Overview, Rules | Group the rules by `severity` or `type`. |

A `rule` or `device` filter that the rail does not list shows as a
dismissible chip next to the search box.

The violation list names only objects the caller can view: a site-limited user
sees their own sites' failures. The per-rule counts and the totals still count
every object.

!!! tip "Every object is judged"
    The counts are exact however many objects there are; only the flat
    violations list stops, at 5,000 entries, least severe left out. One
    exception: a single-field check from before conditions on something that is
    no stored field stops at 5,000 objects, and its result then says **First
    5,000 checked**.

### Rules tab

Every rule, enabled or not, with its severity, its current **Result** (the same
badge as the rule cards, *Broken*, or *Disabled*), what it applies to and its
condition in a few words ("role is Server · must: owner set"). A rule over
several types counts per type: *12 devices, 3 virtual machines*.
Rules sort worst first; **Group** puts them under severity or object type
headings, and a column header sorts by that column.

### Rule detail page

Click a rule name to open its detail page. The header line under the name
carries the severity, the result, the object types, the condition and when
it was evaluated. The **Overview** tab holds the rule's configuration, with
the scope and conditions drawn as the builder draws them; the **Results** tab
lists the objects it currently fails, rendered with the same columns you'd
see on that object type's normal list - one tab per type on a rule of
several - and **Triage** opens the
Violations tab filtered to the rule. The rows follow your access to that
object type: the compliance permission shows which rules fail and how many
objects, while the rows themselves need *view* on the type and are cut to the
sites that grant covers. **Re-evaluate** refreshes it on demand. If the rule
has a **How to fix** guide, it is rendered above the table.

### Remediation guides ("How to fix")

Each rule can carry a Markdown remediation guide, edited on the rule form
(requires the *change* permission on compliance rules, like any other rule
edit). It supports headings, ordered/unordered lists, fenced and inline code,
bold/italic, and `https://` links, and is rendered:

- on the rule's Results tab, above the violating objects, and
- on the per-device compliance page, expandable per failing rule via
  **How to fix**.

The renderer never interprets raw HTML - markup in the guide is shown as plain
text.

### Per-device compliance page

Every device has a dedicated compliance status page at
`/devices/<id>/compliance`. It shows either **"All green - no violations"**
when the device passes every enabled rule that could be checked, or one card per failing rule with
its severity, what the rule asserts, and the expandable remediation guide.
Rules that were [not checked](#not-checked) are named below with the reason.
Config drift (from IaC integrations) appears here too, linking to the
Config-drift page. A **Re-evaluate** button refreshes the status on demand.

The page is backed by `GET /api/compliance/devices/<id>/`, which is
tenant-scoped and requires the compliance *view* permission plus visibility of
the device itself.

### Violation markers on objects

Wherever a compliance object appears - its detail page header and its row in list
pages - a small warning marker shows up if that object is failing any rule. The
marker is tinted by the worst severity (critical = red, warning = amber,
info = neutral) and its tooltip names the failing rules. For **devices** the
marker links to that device's compliance page; for other object types it links
back to the Compliance page. Clean objects show nothing.

## Export the results

The Violations table, the top offenders and the rule's Results table are
standard data tables, so they carry the app-wide **Export** menu
(HTML / CSV / Print to PDF). See [Exporting tables](import-export.md#download-a-table).

## API

All compliance endpoints are tenant-scoped and need the *view* permission on
compliance rules; triage needs *change* on compliance triage.

| Endpoint | What it returns |
|---|---|
| `GET/POST /api/compliance-rules/`, `GET/PATCH/DELETE /api/compliance-rules/<id>/` | Rules. Besides the name, severity and check fields a rule carries `object_types` (a list; `object_type` is its first entry), `scope` and `condition` (expression trees, below; `null` = none) and, read-only, `pack` (`{"key", "name", "edited"}` or `null`) and `refs` - the rows the trees name, by id: `{"model", "name", "color", "missing"}`, with `"name": null, "hidden": true` for a row you may not view. A write may send the older `object_type` alone instead of `object_types`. |
| `GET /api/compliance/fields/?object_types=device,virtualmachine` | The fields a scope or condition can name on those types: `{"fields": [{"key", "label", "kind", "types", "ops", "ref", "choices"}]}`. `kind` is `string`, `number`, `date`, `bool`, `choice`, `ref`, `tags` or `type`; `types` lists the chosen types that have the field; `ref` names the catalog list its values come from. Names and shapes only, never data. |
| `POST /api/compliance-rules/preview/` | A rule's body (name optional) judged without saving: `{"by_type": {"device": {"in_scope", "failing", "sample": [{"id", "repr", "site_name"}]}}, "error", "not_checked"}`, with up to 25 sample objects per type. Needs *add* or *change* on compliance rules, and counts only the objects you may view. |
| `GET /api/compliance/packs/` | The rule packs: `{"packs": [{"key", "name", "description", "rules", "added", "updates"}]}`. `updates` counts rules changed in the pack since they were added, and rules new in it. |
| `GET /api/compliance/packs/<key>/` | One pack's rules, each with `state` (`new`, `skipped`, `added` or `removed`), `rule_id`, `update` (`{"take", "keep"}`: the parts an update changes and the edited ones it keeps, or `null`), and for a rule not added yet `in_scope`, `failing`, `not_checked` and `error`, counted over what you may view. Saves nothing. Needs *add* or *change* on compliance rules. |
| `POST /api/compliance/packs/<key>/` | Body `{"add": ["<rule key>", …], "update": true}`, both optional: adds the named rules (*add*) and takes the pack's changes on the ones you have (*change*). A rule already added is left alone. Returns `{"added", "updated", "kept", "skipped": [{"key", "reason"}]}`. |
| `GET /api/compliance-rules/<id>/results/?state=failed` | A [connection rule's](#connections) stored results, one page and one state (`failed`, `unknown`, `passed`) at a time: `{"count", "counts": {"failed", "unknown", "passed"}, "checked_at", "results": [{"object_type", "object_id", "object_repr", "site_id", "site_name", "state", "detail", "link"}]}`. `search` narrows by name. Rows and counts are what you may view. |
| `GET/POST /api/compliance/run/` | Where the background run stands: `{"run": {"status", "finished_at", "error"}}`, with `status` one of `idle`, `queued`, `running`, `ok`, `failed`; `run` is `null` without a connection rule. `POST` asks for a run. |
| `GET /api/compliance/summary/` | The Overview in one response: `evaluated_at`; `totals` (`rules`, `disabled_rules`, `passing`, `failing`, `not_checked`, `broken`, `unknown`, `violations`, `open`, `acknowledged`, `snoozed`, `objects_in_violation`); `by_severity` (per severity: `rules`, `failing_rules`, `violations`, `open`); `rules` (one row per enabled rule and config drift, worst first, with `violations`, `open`, `acknowledged`, `snoozed`, `object_types`, `by_type`, `error` and the rule's check fields, scope, conditions and refs); `top_offenders` (the ten visible objects failing the most rules). |
| `GET /api/compliance/evaluate/` | The per-rule summary, the flat violation list, `total_violations`, `objects_in_violation`, and `facets` - value counts for `severity`, `state`, `rule`, `object_type`, `site` and `tag` over the violations you may view. Each violation carries its own object's `object_type`, `site_id`, `site_name`, `tags`, `state`, `acknowledged_by`, `acknowledged_at`, `acknowledged_until`, `snoozed_until` and `note`. Each rule row carries `object_types`, `by_type` (failing objects per type) , `error` (why it is Broken, else `null`), `not_checked` (why there is nothing to judge it on, else `null`) and `judged` (how many objects it got through when not all of them, else `null`), `unknown` and `checked_at` for a connection rule. The query parameters `severity`, `object_type`, `rule`, `object`, `site`, `tag`, `state` and `q` narrow the list (values within one parameter are ORed) and leave the summary, totals and facets whole. |
| `GET /api/compliance-rules/<id>/violations/` | One rule's violating objects, its `result` counts and `evaluated_at`. `objects_by_type` holds the failing rows per type, serialized as that type's list serializes them; `objects` holds them for a single-type rule. |
| `POST /api/compliance/triage/` | Body `{"action": …, "items": [{"rule_id", "object_id"}], "until": …, "note": …}` with `action` one of `acknowledge` (with `until` it ends then), `snooze` (needs `until`, an ISO time) or `clear`; up to 1,000 items. Every rule must be the tenant's and every object one you can view, of one of its rule's types, or nothing is written. Returns `{"updated": n}`. |

### Expression trees

`scope` and `condition` share one shape, the advanced filter's:

```json
{"kind": "group", "op": "and", "terms": [
  {"kind": "cmp", "field": "role", "cmp": "in", "values": ["<role id>"]},
  {"kind": "cmp", "field": "name", "cmp": "matches", "value": "^srv-"},
  {"kind": "empty", "field": "cf.owner", "negated": true}
]}
```

`cmp` is one of `=`, `!=`, `~`, `!~`, `>`, `<`, `>=`, `<=` and `matches`,
`not_matches` (with `value`), or `in`, `not_in` (with `values` - ids for
catalog fields). A save is refused with `400` and one entry per problem,
pointing at the node: `{"condition": [{"path": "terms.1.values.0", "detail":
"Not one of this tenant's tags."}]}`. Every id must be one of this tenant's
rows, and for a catalog bound to sites (sites, locations, racks, site-local
catalogs) one you may view. Limits: groups three deep, 50 conditions per
tree, 200 values per condition, 255 characters per value, 16 KB in all. A
pattern PostgreSQL cannot compile is refused with its message.

## Audit trail

Creating, editing, or deleting a rule is recorded, and so is every
acknowledgement, snooze and reopen, so you can see who changed your policy or
triaged a violation and when. Triage entries show to people with *view* on
compliance triage. See the [change log](change-log.md).
