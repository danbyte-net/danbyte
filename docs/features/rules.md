---
icon: lucide/sliders-horizontal
---

# Rules

All rules are in one list under **Governance → Rules**. A rule looks at your data and does one of two things:

| You want to | The rule | Read |
|---|---|---|
| Mark hosts by what is on them. Hosts with SQL Server get the tag Database | Adds a tag | [Automatic tags](automatic-tags.md) |
| Find what is wrong or missing. Every PC must have an antivirus | Fails, and is counted under **Compliance** | [Compliance](compliance.md) |

One rule can do both. See [Also not allowed](automatic-tags.md#also-not-allowed) and
[Tags from a compliance rule](automatic-tags.md#tags-from-a-compliance-rule).

## Add a rule

1. Press **Add rule**.
2. Choose **Find hosts and tag them** or **Check that something is right**.
3. Fill in the form and look at **Preview**.
4. Save.

Or choose **Start from a ready-made one**. There are [ready-made rules](automatic-tags.md#turn-on-a-ready-made-rule) on programs,
updates and ports, and a [rule pack](compliance.md#rule-packs) of checks on your data.

![The question after Add rule](../assets/rules/add-rule.png)

## Read the list

![The list of rules](../assets/rules/list.png)

| Column | What it says |
|---|---|
| **Rule** | The name, and what the rule looks for |
| **Result now** | How many hosts have the tag, or how many objects fail. **Not checked** are hosts that Danbyte has not read yet |
| **Then** | The tag that is added, and the severity when it fails |
| **State** | **On**, **Off**, or **Stopped** when the rule can't run. Point at **Stopped** to see why |

**Tags** and **Checks** at the top show only one kind. A rule that does both is in both. Under **Columns** you can add when a rule was last
checked, its severity and more. **Download** takes the columns you see.

**Customize → Tags → Automatic** is the same list with only the rules that set a tag.

## Copy a rule

Tick the rule and press **Duplicate**. The copy opens, so you can change it. For example, copy the rule for Windows 10 and make it
about Windows 11.

You can also tick several. A copy is off until you turn it on.

## Turn off or delete

Press the switch or the bin at the end of the line. When a rule tags hosts and also has a check, Danbyte asks about both. Untick
what you want to keep.

- **The tag** goes from the hosts, unless the rule says to keep it.
- **The check** is no longer counted under **Compliance**.

For several rules at once, tick them. **Turn on**, **Turn off** and **Delete** are at the bottom.

## Who sees what

You see the rules that set tags with *view* on tags, and the checks with *view* on compliance rules. With only one of the two, the
list has only that kind. The same goes for *change* and *delete*: what you may not change stays as it is, and the question says so.
