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

Open **Monitoring → Problems → My reports** and click the report. You can also report a new problem from there. The same list is on **Your page**, tab **Reports**.

| To | Do this |
|---|---|
| Write to the team | Write under the report and press **Send**. **Message** marks a report where the team waits for your answer |
| Say that it works | **It works again** |
| Say that it still doesn't work | **Reopen** on a solved report |

You get a mail when the team takes your report, writes to you or solves it. Turn that off under
[**Preferences → Profile → Task emails**](../reference/app-settings.md#prefs-task-emails).

## Work on a problem

**Monitoring → Problems** lists the problems of your teams, the open ones first. To get the mails about them you are [on call](on-call.md).

The button in the mail opens a page with the problem, and **Take** on it. You don't have to sign in.

They can also go to [PagerDuty](notifications.md#pagerduty). Who acknowledges the incident there takes the problem.

| Press | |
|---|---|
| **Take** | You work on it. The mails to the others stop, and the reporters hear it |
| **Solve** | It works again. Write what it was; the reporters read it |
| **Message for everybody** | A line on the page of the object, such as "Back at 14:00" |
| **More → Note for the team** | Only the team reads it |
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

## Decide who is responsible

A rule says which [on-call team](on-call.md) gets the problems of which objects. Only objects with a rule have the button.

1. Open **Monitoring → Problems → Rules** and press **Add rule**.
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

Open **Monitoring → Problems → Settings**.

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

The right on problems is not part of "everything". Choose it by name. Link the contact of each person in the team to their account under
[Contacts](../features/contacts.md), else Danbyte doesn't know that they are in the team.
