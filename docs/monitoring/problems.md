---
icon: lucide/megaphone
---

# Problems

Something doesn't work? Report it on the page of the device, virtual machine, application, circuit or site. The team that is responsible gets a mail at once, or when its hours begin.

## Report a problem

1. Open the object and press **Report a problem**.
2. Write what is wrong.
3. Choose who is affected: **Only me**, **Several people** or **Everybody**.
4. Press **Send**. The line beside the button says when the team looks at it.

No button? Then no team is responsible for this object. Tell an administrator.

### Somebody reported it already

The page then shows **Problem reported**, and lists show it beside the name. The lists of devices, virtual machines and circuits have the filter **Problem**: *Reported* or *Taken*. Under the name you read since when, and what the team says about it. **Answer** is there when the team wrote to you.

Press **I have this too** beside it and choose who is affected. The team then sees how many people have the problem. For another problem on the same object, press **Report something else**.

### Follow your report

Open **Organization → Problems → My reports** and click the report. You can also report a new problem from there. The same list is on **Your page**, tab **Reports**.

| To | Do this |
|---|---|
| Write to the team | Write under the report and press **Send**. **Message** marks a report where the team waits for your answer |
| Say that it works | **It works again** |
| Say that it still doesn't work | **Reopen** on a solved report |

You get a mail when the team takes your report, writes to you or solves it, and when somebody mentions you in a note. Turn that off under
[**Preferences → Profile → Task emails**](../reference/app-settings.md#prefs-task-emails).

## Work on a problem

**Organization → Problems** lists the problems of your teams, the open ones first. To get the mails about them you are [on call](on-call.md).

The button in the mail opens a page with the problem, and **Take** on it. You don't have to sign in.

They can also go to [PagerDuty](notifications.md#pagerduty). Who acknowledges the incident there takes the problem.

| Press | |
|---|---|
| **Take** | You work on it. The mails to the others stop, and the reporters hear it |
| **Solve** | It works again. Write what it was; the reporters read it |
| **Message for everybody** | A line on the page of the object, such as "Back at 14:00" |
| **Note for the team** | Beside the timeline. Only the team reads it |
| **More → Take over** | Somebody else has it, and you work on it from now on |
| **More → Hand over** | Another team gets it |
| **More → Merge** | It is the same as another problem. Its reporters follow that one |
| **More → Not a problem** | Close it, and write why |

Write to the reporters under **Reporter** on the page of the problem, to one of them or all. If nobody has taken the problem, writing takes it.

| Status | |
|---|---|
| **New** | Nobody has taken it |
| **Taken** | Somebody works on it |
| **Solved** | It works again |
| **Not a problem** | Closed without a fix |
| **Duplicate** | Merged into another problem |

### Say what you suspect

Under **Suspected** on the page of the problem press **Add part**. The list starts with the parts of the object: interfaces, routing, software, modules, power, VLANs, addresses and cables. A part with an open alert comes first, then one that was changed in the last 7 days. Type to find any other, also on another device: `aalborg-sw1 gi1/0/24`.

**Not this** takes one off the list. The timeline keeps that you thought of it.

When you press **Solve**, tick **What was at fault**. You can also do that later, on the solved problem.

### Prepare the fix in a change set

A [change set](../features/change-sets.md) collects your changes until they are ready. Under **Change sets** press **Make a change set**. It gets the name of the problem, and you work in it at once: the top bar says **Not live**. **Link** takes one that is there already, **Unlink** takes it off.

A change set changes what is recorded in Danbyte. It doesn't configure the switch.

| When you press **Solve** | |
|---|---|
| **Merge and solve** | The change set goes live and the problem is solved. If it can't be merged, the problem stays open and you read why |
| **Solve without merging** | The change set stays as it is |

With several open change sets, choose the one to merge. One that wasn't reviewed yet has **Review** beside it. If it needs [approval](../features/change-sets/approval.md), ask for it on the page of the change set.

Merging on the page of the change set doesn't solve the problem. The page of the problem then asks **Solved?**. Undoing a merge doesn't reopen the problem. The timeline keeps all of it.

### Name parts and people in a note

| In a note | |
|---|---|
| Type `#`, or press **Add part** | Names a part. It becomes a link with the name and version it has now, and keeps them |
| Type `@`, or press **Add person** | Names a person. They get a mail and a message under the bell. Only people who can open the problem are offered, the team first |

Choose with the arrow keys and Enter; Escape closes the list. `#12` that you don't choose from the list stays text. A part that is only named in a note isn't suspected, and naming a person doesn't give them the problem.

Reporters see none of this. Somebody in the team who can't view a part reads *a part you can't open*.

### Problems before

The pages of a device, virtual machine, interface, circuit, device type, module type, platform and application have the tab **Problems before** once there is one. It lists the problems you can open, and says what the object was in each:

| | |
|---|---|
| **At fault** | It was the cause |
| **Reported** | The problem was reported on it, or on a device of this type |
| **Suspected** | The team thought of it |
| **Only mentioned** | It stands in a note |

A device also has the problems of its parts. For software, choose a version above the list. **Suspected in** under the name shows an open problem in which the object is suspected.

## Decide who is responsible

A rule says which [on-call team](on-call.md) gets the problems of which objects. Only objects with a rule have the button.

1. Open **Organization → Problems → Rules** and press **Add rule**.
2. Give it a name and choose the team under **Goes to**.
3. Choose the kinds of objects, and limit them by site, role, device type, manufacturer or tag. An empty field means all.
4. Add single objects under **Also these**, and leave some out under **Except**.
5. Look at **Matches**: it shows how many objects the rule finds, and which.

Use **Text for the user** for a hint above the form, such as what to try first.

The first rule that matches counts. Drag the rules to change the order. An object under **Also these** goes before all of them.

**Not covered** lists the objects without a rule. The rules of one team are also on its page under **Organization → On-call**, tab **Responsible for**.

### Nights and weekends

| Field | |
|---|---|
| **Reports** | Mail the team always at once, or at once only in these hours |
| **Outside these hours at once** | Only when everybody is affected, always, or never |

A report outside the hours is mailed when they begin. When the team itself has hours and waits outside them, the later of the two counts.

### When a rule has a warning

| Warning | Do this |
|---|---|
| **Nobody in the team** | Add people with an email address to the team |
| **No mail server** | Set up [email](../features/email.md) |
| **Filter deleted** | The sites, roles or tags of the rule were deleted. Edit the rule and choose others |

Until then its objects have no button.

## Decide who sees it

Open **Organization → Problems → Settings**.

| Setting | |
|---|---|
| **Who sees that a problem is reported** | Everybody who can see the object, or only the team and chosen groups. A rule can have its own choice |
| **Months to keep closed problems** | Older ones are deleted. Empty keeps them for good |

Nobody but the team sees who reported a problem and what they wrote. Reporters see their own reports.

## Rights

| Who | Can |
|---|---|
| Everybody who can view an object | Report a problem on it, and follow their own reports |
| The people of an on-call team | See and work on the problems of that team, without any other right |
| **View** or **Change** on problems | See, or work on, the problems of all teams at the sites they have |
| Rights on problem rules | See or change the rules |

Working on a problem gives no right on change sets, and the other way round. You need [both](../features/change-sets.md#permissions) to merge and solve. Of a change set you can't open you only read that there is one more.

The right on problems is not part of "everything". Choose it by name. Link the contact of each person in the team to their account under
[Contacts](../features/contacts.md), else Danbyte doesn't know that they are in the team.
