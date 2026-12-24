---
icon: lucide/stamp
---

# Approval of change sets

By default, a [change set](../change-sets.md) can be merged without approval. With approval rules, someone else must agree first.

## Ask for approval {#approval}

1. Review the set until everything is *Ready*.
2. Press **Submit for approval**. Fill in the risk, the planned time, the expected impact and the rollback plan if they are asked for.
3. Those who can approve are told. They press **Approve**, or **Send back** with what must change.
4. When it is approved, press **Merge**. Before the planned time, Danbyte asks for a reason.

Danbyte doesn't merge by itself when the time comes.

## Approve {#approve}

**Change sets → Waiting for me** has the sets that wait for you.

| Approval | You say that | You must be able to |
|---|---|---|
| Technical | The changes are right | Make every change yourself |
| Business | It may go live at that time | View everything in the set |

- **What changes** shows each object with the values before and after.
- **See it in Danbyte** shows the pages as they will be.
- **Ask about this** on a change writes a comment about it. Write `@name` to ask someone.

Nobody can approve a set that they worked on, not even a superuser. An API token can't approve.

### When an approval ends

| After it was submitted, someone changes | Then |
|---|---|
| A change in the set, or live data so that the result differs | Both approvals end |
| The time, the impact, the rollback plan, or to a higher risk | The business approval ends |
| To a lower risk | Both end |
| The name, the description or the change number | Nothing |

You can take your own back with **Withdraw approval**, until the set is merged.

## Set the rules {#approval-rules}

Open **Settings → Changes → Approval rules**. You must be a tenant administrator.

| A rule can count for a set that | |
|---|---|
| Always | |
| Changes something at a site | Also what all sites share, such as a VRF |
| Changes a type of object | |
| Changes something with a tag, or with a device role | |
| Risk is at least | No risk counts as high |
| Deletes something | |

For each rule, choose how many must approve, technically and for the business, and which group they must be in. All rules that match count, and the strictest
decides.

If the site or tag of a rule is deleted, the rule counts for **every** set until you change it.

### When nobody can approve {#nobody-can-approve}

The rule and the set say why.

| You see | Do this |
|---|---|
| Nobody is in the group, or everyone in it worked on the set | **Add people** |
| The group may not approve | **Let this group approve** |
| The group can't change anything here, and a technical approval is needed | **Give it rights** |
| The group belongs to another tenant | Pick another group in the rule |

Only members of the group count, also not a superuser outside it.

For users who only decide, **Create the group Service delivery managers** in the rule makes a group that can view everything and give business
approvals.

## In an emergency {#without-approval}

**More → Merge without approval…** asks for a reason. Everyone who could have approved is told, and the reason is in the change log of each object.
**Change sets → Merged without approval** lists them for 90 days.

## What happened {#activity}

**Activity** has everything about the set: reviews, approvals, comments, and who was told. Your own comments can be changed for an hour. **More → Report (PDF)** has it
all for an auditor.

## Permissions {#permissions}

| To | You need |
|---|---|
| Give the technical approval | *approve* on change sets, and the permissions for every change |
| Give the business approval | *approve_business* on change sets, and *view* on everything in the set |
| Send back | One of the two |
| Merge without approval | *merge_unapproved* on change sets |
| Set the rules | *change* on users |

Of the roles from Danbyte, only **Administrator** can approve.
