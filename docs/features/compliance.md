---
icon: lucide/shield-check
---

# Compliance

With compliance rules you say what must be right in your data, such as *every active device has a site*. Danbyte then
shows every object that breaks a rule.

You find it under **Governance → Compliance**. There are no rules until you add some.

| You want to | Read |
|---|---|
| Start with ready rules | [The rule pack](#rule-packs) |
| See all rules, turn one off | [Rules](rules.md) |
| Make your own rule | [Add a rule](#create-a-rule) |
| Say a rule in words | [The assistant on a form](assistant.md#on-a-form) |
| Know what a rule can check | [What rules can check](compliance/checks.md) |
| Go through what fails | [Violations](#read-the-results) |
| Stop a change that breaks a rule | [Before a change is live](#before-saving) |

## Start with the rule pack {#rule-packs}

A tenant without rules gets a list of sixteen ready rules. Each says how many of your objects would fail it now.

1. Untick those you don't want.
2. Press **Add**.

Later you find the list under **Governance → [Rules](rules.md)**, in **More → Rule pack**.

| Rule | Severity |
|---|---|
| No known exploited vulnerabilities | Critical |
| Software is not past end of life | Warning |
| Support has not expired | Warning |
| Devices have a status | Warning |
| Active devices have a site, a role and a device type (three rules) | Warning |
| Active devices have a management IP | Warning |
| VLAN and prefix are at the same site | Warning |
| Access switches have two uplinks | Warning |
| Redundant power supplies are on two feeds | Warning |
| Active devices have a serial number | Info |
| Active virtual machines have a primary IP | Info |
| Subnets with hosts have a site | Info |
| Subnets with hosts have a gateway | Info |
| Subnets say what they are for | Info |

- *Active* is your status with that name, unless you [choose others](#what-is-what). Planned and retired objects aren't checked.
- Patch panels, PDUs and devices without interfaces need no management IP and no serial number.
- Loopback prefixes, single addresses and point-to-point links aren't counted as subnets.
- The uplink rule must know [which roles are your switches](#what-is-what). Press **Choose roles** beside it.
- The rules on uplinks and power need your cables, and aren't ticked at first.

They become ordinary rules that you can change or delete.

### Say what is what {#what-is-what}

Everyone names device roles in their own way. A rule on access switches must know which roles those are, so Danbyte asks
you before you add it.

1. Press **Choose roles** beside the rule. If you tick the rule first, press **Next**.
2. Check the roles. Danbyte fills in those it finds by name, marked *Guessed by name*, with the number of devices.
3. Add or remove roles. If you don't have such switches, tick **I don't have this**, and the rule stays out.
4. Press **Save**. The list now shows how many devices would fail.

![Which roles are access switches and which are distribution or core switches](../assets/compliance/what-is-what.png)

A role can't be both an access switch and a distribution or core switch.

Your answers count for every rule pack. To change them, open **Governance → Rules** and choose **More → What is what**. There you can
also choose which status means *Active*, and which IP role is for loopbacks. Before you save, you see which rules change
with it. What you have edited in a rule stays.

If you delete a role that a rule uses, the rule says *Broken* until you choose another.

### When the pack gets better {#when-a-pack-changes}

After an upgrade, **Rule pack** in the **More** menu may show a number. Open it to see what is new and take it. What you have changed
yourself is kept, and what you have deleted doesn't come back.

## Add a rule {#create-a-rule}

1. Press **Add rule** on **Governance → Compliance**. Or open **Governance → [Rules](rules.md)**, press **Add rule** and choose **Check that something is right**.
2. Give it a **Name** and a **Severity**. The severity only sorts, it stops nothing.
3. Under **Applies to**, tick the **Object types**.
4. Under **Only objects where**, say which of them it is about. Leave it empty for all.
5. Under **Check**, choose [what must be right](compliance/checks.md#check-types).
6. Look at **Preview**. It shows how many objects would fail.
7. Save.

For example: *Only objects where* device role is any of *Server*, *Must match* owner is not empty.

| Field | |
|---|---|
| **Enabled** | Untick it to pause the rule |
| **Block merging** | [Stops a change](#before-saving) that breaks the rule. Not for rules on [configurations](compliance/configuration.md) |
| **How to fix** | Your own guide, in Markdown. It is shown wherever the rule fails |

## Look at the results {#read-the-results}

Rules are checked against your data each time you open the page. **Evaluate now** does it again. Only the
[checks on connections](compliance/checks.md#connection-runs) and on [configurations](compliance/configuration.md#when)
run in the background.

- **Overview** has the numbers, a card for each rule, and the objects that fail most rules.
- **Violations** lists every object that fails, the worst first. You can filter, group by rule, save the view and
  export.

**Governance → [Rules](rules.md)** has all rules, also those that are off. Click a rule to see its objects under **Results**.

An object that fails has a small warning sign beside its name, on its page and in most lists. On its page it opens the rules
that the object fails, and how to fix them.

A rule can also say:

| | Means |
|---|---|
| **Not checked** | The data it needs isn't there, such as [vulnerability data](vulnerabilities.md#turn-it-on). It starts by itself when it is |
| **Broken** | It names something that was deleted, or took too long. Edit it |
| **Unknown** | Too little is documented to say |
| **Not known** | There is no [configuration](compliance/configuration.md#not-known) to look at |

None of these counts as passed.

## Acknowledge or snooze {#triage-acknowledge-and-snooze}

Tick rows on **Violations** and choose what to do. You can add a **Note**.

| | What it does |
|---|---|
| **Acknowledge** | It no longer counts as open, until the object passes. If it fails again later, it is open again |
| **Acknowledge until…** | The same, and it also ends on that day, at most five years ahead |
| **Snooze until…** | It no longer counts as open until that day, at most a year ahead, even if the object passes in between |
| **Reopen** | Back to open |

## Before a change is live {#before-saving}

Two kinds of change are tested against the rules before they are made: a [change set](change-sets.md#review) in
review, and a [planned change](planning/changes.md#apply-it) when you press **Apply**. You see only what the change would
alter:

| | Means |
|---|---|
| **Would fail** | A warning. You can go on |
| **Blocks** | The rule has **Block merging** on. You can't go on |
| **Would be unknown** | After it, Danbyte can no longer say |
| **Would pass** | The change corrects something |

What failed before never blocks. Ordinary saves, bulk edits, imports and blueprints aren't tested.

### Go on all the same {#past-a-rule}

It takes the permission *override_block* on compliance rules, and a reason. No built-in group has it. Superusers do.

The reason is written in the change log. Those who can approve change sets get a message. For a planned change, those it
is assigned to and those who can change rules get one.

## Permissions {#permissions}

| To | You need |
|---|---|
| See rules and results | *view* on compliance rules |
| Add, change or delete rules | *add*, *change* or *delete* on compliance rules |
| Say what is what | *add* or *change* on compliance rules, and *change* if rules change with it. You choose from the roles you may view |
| Acknowledge or snooze | *change* on compliance triage, and *view* on the objects |
| Write a rule on configurations | [*view config* on all devices](compliance/configuration.md#permissions) as well |
| Go past a rule that blocks | *override_block* on compliance rules |

The numbers count all objects of the tenant. The lists only name those that you may view.

The list of violations holds 5,000. If there are more, the least severe are left out, but the numbers stay right.

How it works inside: [Compliance: how it works](../architecture/compliance.md). For scripts, see the
[Compliance API](../reference/api/compliance.md).
