---
icon: lucide/phone-call
---

# On-call

See who is on call, plan who is next, and send alerts to that person by mail. You find it under **Organization → On-call**.

## Before you start {#before}

| You need | Where |
|---|---|
| A mail server | [Settings → Email](../features/email.md) |
| The address of Danbyte, for the button **Acknowledge** in the mails | [Settings → Network](../features/email.md#address-of-danbyte) |
| An email address on each person, also the fallback | The contact |
| Checks, and an alert rule that opens alerts | [Checks](checks.md) and [Alerts](alerts.md) |
| A team | [Make a team](#make-a-team) |
| An email channel with the team on it | [Mail alerts to the person on call](#mail) |

Then [send a test](#test) to each person, also the fallback. For a test of everything, let a check fail on purpose, such as a ping to an address that nobody uses, and wait until the fallback got the mail too.

**No mail for an alert?** Look at the channel: **Minimum severity**, **Only these statuses** and **Only for** can leave an alert out.

**Wake up at night.** A mail makes little noise. Give the sender address of Danbyte a loud sound in the mail app of your phone, and let it through *Do not disturb*. To be called, use [PagerDuty](#in-pagerduty).

## See what is open {#work}

The tab **Work** has what is open for your teams. It comes first when you may see problems or alerts of a team.

| | |
|---|---|
| **Open problems** | What users [reported](problems.md). Those nobody has taken come first, then the oldest. Press **Take** to work on one |
| **Open alerts** | Alerts that went to the team, or that are on a device or virtual machine it is [responsible for](problems.md#decide-who-is-responsible). Those nobody has acknowledged come first, then the most severe. Press **Acknowledge** to stop the mails |

At first you see the teams you are in. Choose another team, or **All teams**, at the top right.
You see only the problems and alerts you may view. The page of a team has the same tab for that team alone.

## Make a team

1. Open **Organization → On-call** and press **Add team**.
2. Give it a name. Its color marks it on the calendar.
3. Under **Rotation**, add the people in the order they take turns. Drag a person or use the arrows to change the order.
4. Choose a **Standby** next to a person, if there is one: who gets the alert when that person doesn't acknowledge. A standby doesn't have to be in the rotation.
5. Choose the **Turn length**, the **Handover time** and the **Start**. **Next turns** shows the result.
6. Choose a **Fallback**: the last person to get an alert, and the one to call when nobody is on call.
7. Press **Create team**. The page of the team opens, where you [add a channel](#mail) for its alerts.

Pick people from your contacts. An account shows its own picture or color, everybody else their initials. The tab **Danbyte accounts** has everybody with an account; an account that isn't a contact yet becomes one.
A person marked **No email** or **Account turned off** can be added, but counts as not on call until that is fixed.

| Field | |
|---|---|
| **Time zone** | The handovers and hours are on this clock |
| **Holidays** | A holiday calendar, the same ones as for [SLAs](../features/sla/rules.md). The days show on the calendar, and [mails about turns](#turn-mails) don't count them as workdays. They don't change who is on call |
| **On call** | **Always**, or **Only in these hours** |
| **Outside these hours** | Wait until the hours start, or go to the fallback |
| **People can say that they can't be on call** | They stop their own turn, and alerts go to the standby or the fallback. [More](#cant) |
| **Mails about turns** | [Mails to the person](#turn-mails) the day before a turn, when it begins and when it ends |
| **If nobody acknowledges** | How many minutes each person has, and who comes after the standby: the next in the rotation, a person you choose, or the fallback. The table below shows the order |

A team without a rotation has only the shifts you add.

### Change a rotation

Edit the team. **Change from** is the day the new order begins, at first the next handover. The turns before it stay as they are.
The first person in the list has the first turn.

Until that day, whoever is on call now stays on call, also when you took them out of the list. The form then says until when.
Press **Change now** to let the new order count at once, or let somebody [take over](#take-over).

### Day and night: several rotations in one team {#several}

1. Edit the team and press **Add a rotation**. The rotation you had becomes **Day**, 08:00 to 20:00, and the new one **Night**, 20:00 to 08:00.
2. Change the names and hours to your own. With **Other hours per day** each day has its own, for example for weekends.
3. Add the people. Each rotation has its own people, standbys, turn length and handover.

The form tells you when the hours leave a time without anybody, and when two rotations are on call at the same time. Then the first one by name counts.
A rotation that is on **Always** counts when no other one has hours.

To stop using one, press **Remove this rotation**.

### Mails about turns {#turn-mails}

Choose them on the team. The team must be on an [email channel](#mail).

| Mail | |
|---|---|
| **The day before** | From when until when, and who comes next |
| **When a turn begins** | Until when, who comes next, and how many alerts are open |
| **When a turn ends** | Who is on call now |

With several rotations, a week of nights is one turn: one mail before it and one when it begins, not one each evening.

Turn on **Only in working hours** if people should not get these mails in their time off:

- The mail for the day before comes when the last workday before the turn starts. For a turn that begins on Monday, that is Friday morning.
- The other two wait until the next workday starts. A turn that is over by then gets no mail that it began.

These are the working hours each person sets under **Preferences**, or those of the contact. Without any, it is Monday to Friday, 08:00 to 17:00, on the clock of the team. Days on the **Holidays** calendar of the team are no workdays.
Mails about alerts and reported problems are always sent at once.

## Mail alerts to the person on call {#mail}

1. Open the team. **Channels** lists the channels that send to it. Press **Add channel**.
2. Give the channel a name. **Email** and the team are filled in. Other **Recipients** are optional.
3. Under **Only for**, choose the sites, device roles or tags whose alerts this team gets. Empty is all.
4. Press **Create channel**. You are back on the team: [send a test](#test).

You can also add the team to a channel you have, under **Monitoring → Alerts → Channels**.

With several teams, make a channel for each.
Only new alerts are sent. What is already open when you add the team stays where it is: acknowledge it under **Work**.

A line on top of the on-call page, and of the page of the team, says when alerts don't get through, with a link to the place that fixes it:

- There is no mail server, or it hasn't answered for 5 minutes.
- A team is on no channel.
- The fallback of a team has no email address, or an account that is turned off.
- The [address of Danbyte](../features/email.md#address-of-danbyte) is not set, so mails have no button **Acknowledge**.

### Send a test mail {#test}

1. Open the team and press **Send test**.
2. Choose a person of the team. At first it is whoever gets the alerts now.
3. Read what the form says about that person, and press **Send**. The link beside a reason leads to the place that solves it.

The mail looks like one about an alert, and says that it is a test. You can send one a minute to the same person.

| The form says | Do this |
|---|---|
| **Fix this**: The contact has no email address | Add one to the contact |
| **Fix this**: The Danbyte account is turned off | Turn it on, or take the person out of the team |
| **Fix this**: The Danbyte account may not open this tenant | Give the account the tenant again, or take the person out of the team |
| **Fix this**: No email channel sends to this team | [Add the team to a channel](#mail). A test goes out anyway |
| **Fix this**: Email is not set up in the settings | [Set up email](../features/email.md) |
| **Info**: Not on call now, Away, Outside the hours of the team | Nothing. It only says why an alert would not go there at this moment |

No setting under **Preferences** turns off the mails about alerts.

### What doesn't go to a team

Warnings that are not alerts go only to the other **Recipients** of a channel: a prefix that fills up, a port that is too busy, new vulnerabilities, a failed backup. Add an address for them.

### In Microsoft Teams

Add the team to a [Microsoft Teams channel](notifications.md#microsoft-teams) as well. Each alert then mentions the person on call, with a button to acknowledge.
The mails are what goes on to the next person when nobody acknowledges, so keep the email channel.

### In PagerDuty

When PagerDuty calls your people, add a [PagerDuty channel](notifications.md#pagerduty). An alert acknowledged on one side is acknowledged on the other,
and the mails stop too.

### If nobody acknowledges

| Mail to | When |
|---|---|
| The person on call | At once |
| The standby of that turn | After the minutes set on the team |
| The next in the rotation, or the person you chose | After the same time again |
| The fallback | After the same time again |

A turn without a standby skips that line. With **The fallback** under **If nobody acknowledges**, the third line is skipped.

Example: Anna is on call in week 1 with Carla on standby, and Bo in week 2 with David. Put Anna and Bo in the rotation, with a turn length of a week. Choose Carla as the standby of Anna, and David as the standby of Bo.

The mails stop when somebody acknowledges the alert, when it is resolved, and while it is silenced or in maintenance.
When a silence ends and the alert is still open, they start again with the person on call.
When a new turn starts and nobody has acknowledged, they start again with the person on call now. This happens once for each alert.
When it is resolved, those who got a mail hear of it, but not outside the hours of a team that waits, and not after their turn. That mail comes up to 5 minutes later, so several alerts are in one.
When a mail can't be sent, the next person gets it at once. If it reaches nobody, Danbyte tries again every hour.

### Acknowledge from the mail

Press the button in the mail. The page shows the alerts, and **Acknowledge** takes them. You don't have to sign in.
The link ends when the alerts are resolved, and after 7 days at the latest.

### See who got a mail

- **Alert history** lists the alerts and who acknowledged them. Click an alert for its mails.
- **Mails** on the page of a team lists all its mails, also mails about turns, tests, root causes and reported problems. Click the alert or problem to open it.
- **On call** in the list of [alerts](alerts.md) says who is next, and when. Click it for the mails.

| Status | |
|---|---|
| **Sending** | On its way, or tried again |
| **Sent** | The mail server took it |
| **Failed** | It couldn't be sent. The line under it says why |
| **Skipped** | It wasn't sent. The line under it says why, for example no email address, or no longer on call |

## Get the problems users report

Users can report a problem on the page of a device or another object. The tab **Responsible for** on the page of a team has the rules that say
which objects this team answers for. See [Problems](problems.md#decide-who-is-responsible).

## See who is on call

**On call now** shows each team with the person, phone number and email, the standby and who is next. Choose **Grid** or **List**; Danbyte remembers it for you. Until you choose, up to 5 teams are a grid and more are a list.

The **Calendar** below has everybody's turns. Choose a team at the top right, or **Only me** for your own turns in all teams.

## Take over {#take-over}

Is the person on call away, or busy for an hour?

1. Press **Take over** beside who is on call, on the page of the team or under **On call now**.
2. Choose until when. At first it is the end of this turn.
3. Press **Take over**. You get the alerts from now on.

Press **Give back** when the other person can go on. When the time is over, the plan counts again by itself.

| Who | Can |
|---|---|
| People of the team | Take over themselves, until the turn ends. Give back what they took |
| The person who was relieved | Take it back with **Give back** |
| Who may change the team | Choose who takes over, and for how long. On your own turn the button is **Hand over** |

The others get a mail that says who is on call now, if the team is on an [email channel](#mail). The change log of the team has it too.

## Hand over your turn {#hand-over}

Ask somebody in the team to take your turn. They have to accept first.

1. Press **Hand over** beside your name under **On call now**. For a coming turn, click it on the calendar.
2. Choose a person and press **Ask**.

They get a mail with a button to a page where they answer **Yes** or **No**, without signing in. On the on-call page they see the same under **Your turns**, with **Accept** and **Decline**. You get a mail with the answer.

Until they accept, the turn is yours and you get the alerts. No answer changes nothing.
**Your turns** shows who you wait for. Press **Withdraw** to stop asking. When you ask somebody else for the same turn, the first request ends.

You hand over the rest of the turn you have now, or all of a coming one. In a team with several rotations, each day or night is a turn.
Who may change the team, or has the right **Hand over without asking**, doesn't wait for an answer.

## I can't be on call {#cant}

Your team can let you say so yourself. The button is then **I can't be on call** instead of **Hand over**.

1. Press **I can't be on call** beside your name, or click your coming turn on the calendar.
2. Choose until when. At first it is the end of the turn.
3. Look at **Alerts go to**, and press **I'm away**.

It counts at once, for this team only. Alerts go to your standby, or else to the fallback. An alert that nobody has acknowledged goes to them too.
The form warns you when they can't be reached either. **Ask somebody** in the same form hands the turn over instead.

- Whoever gets the alerts has a mail at once. The rest of the team gets one in their working hours.
- Nobody is asked why. The others see that you are away, and your note if you write one.
- Press **I'm back** under **Your turns** when you can be on call again. Those who were told get a mail.

To turn it on for a team, edit the team and choose **People can say that they can't be on call** under **If nobody is on call**.

## In your own calendar {#calendar}

See the turns in Outlook, Google Calendar or Apple Calendar. The calendar program reads them from a link and keeps them up to date.

1. For your own turns in all teams, press **Calendar link** on the on-call page, or open **Preferences → Profile → On-call calendar**. For everybody in a team, press **Calendar link** on the page of that team.
2. Press **Make link**, then **Copy**. The link is shown only once.
3. Add it to your calendar program:

| Program | |
|---|---|
| **New Outlook** and Outlook on the web | **Calendar → Add calendar → Subscribe from web**. Paste the link |
| **Classic Outlook** | **Calendar → Home → Add Calendar → From Internet**. Paste the link |
| **Google Calendar** | On a computer, **Other calendars → + → From URL**. Paste the link |
| **Apple Calendar** | On a Mac, **File → New Calendar Subscription**. Paste the link |

- It shows the last month and the next six, with covers, take-overs, time away, standbys and holidays. Times are on the clock of your computer.
- The calendar of a team also shows when nobody is on call.
- The program decides how often it reads the link. With Google and Outlook that can take many hours, so look in Danbyte for who is on call right now.
- Google Calendar, Outlook on the web and the new Outlook read the link from their own servers. They only get it when your Danbyte can be reached from the internet. If it can't, Outlook says **Couldn't import calendar**.
- Your own calendar is empty? Then no team has the contact that is linked to your account, or that contact has no email address.

**Danbyte is only on your own network?** Press **Download** beside the link and import the file, in Outlook with **Add calendar → Upload from file**. The file has the turns as they are now. It doesn't update by itself, so download it again when the plan changes. Classic Outlook, Apple Calendar and other programs that read the link from your own computer can use the link.

Keep the link to yourself: anybody who has it can read the turns, with the names. Did somebody else get it? **Make a new link** ends the old one at once, and **Remove** ends it without a new one.
It also ends when your account is turned off, or when you may no longer see on-call.

## Plan around the rotation

| To | Do this |
|---|---|
| Let somebody else be on call from now | [**Take over**](#take-over) |
| Let somebody else have your turn | [**Hand over**](#hand-over) |
| Let somebody take a turn | Click the turn on the calendar and press **Cover this turn**. It must be somebody else than who has the turn |
| Add a period by hand | **Add shift** |
| Plan a vacation | **Time away**. If you are in a team, you are filled in as the person. Choose who covers, or leave it to the standby, else the next in the rotation |

When there are several at the same time, a cover goes before a shift, and a shift before the rotation.

Time away counts in every team the person is in. Only when people [say it themselves](#cant) it is for one team. Give the fallback of a team somebody who covers: without one, the fallback still gets the mails.

## When nobody is on call

**Nobody on call, next 30 days** lists the times without anyone, and why. Press **Add person** to add a person for that time.

| Reason | |
|---|---|
| **Nobody planned** | There is no rotation or shift |
| **Away** | The person is away and nobody covers |
| **No email** | The contact has no email address |
| **Account turned off** | The person's Danbyte account is turned off |
| **No access to this tenant** | The person's Danbyte account may not open this tenant any more |

## The badge in the top bar

| Badge | |
|---|---|
| **Active** | Somebody is on call in at least one team |
| **Nobody** | Nobody is on call, and at least one team should have somebody |
| **Off hours** | All teams are outside their hours |

Press it to see who is on call and the phone number, call them or send a mail. When something is open for your teams, a line such as **2 open problems** leads to [the work](#work). An administrator can
[turn it off](../reference/app-settings.md#monitoring-oncall).

## Who can see and change it

| Right | |
|---|---|
| **View** on on-call teams | See the schedule, with the **name, phone and email** of the people in it, also without a right on contacts. People of the team can take over and [hand over](#hand-over) their own turn |
| **Hand over without asking** on on-call teams | Your own turn goes to the other person at once. No group has it at first. Limit the permission to some teams with its constraints |
| **Change** on on-call teams | Also rotations, shifts and covers |
| **View** on problems, IP addresses and watched hosts | The problems and alerts on the tab [Work](#work). People of a team see and take its problems without a right; its alerts take the right |
| On-call absences | Time away has rights of its own |
