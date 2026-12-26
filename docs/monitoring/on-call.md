---
icon: lucide/phone-call
---

# On-call

See who is on call, and plan who is next. You find it under **Monitoring → On-call**.

On-call doesn't send messages. Alerts go to your [channels](notifications.md) as before.

## Make a team

1. Open **Monitoring → On-call** and press **Add team**.
2. Give it a name. Its color marks it on the calendar.
3. Under **Rotation**, add the people in the order they take turns. Drag a person or use the arrows to change the order.
4. Choose the **Turn length**, the **Handover time** and the **Start**. **Next turns** shows the result.
5. Choose a **Fallback**: the person to call when nobody is on call.

Pick people from your contacts. The **People** tab has the Danbyte accounts; an account that isn't a contact yet becomes one.
A person marked **No email** or **Account turned off** can be added, but counts as not on call until that is fixed.

| Field | |
|---|---|
| **Time zone** | The handovers and hours are on this clock |
| **On call** | **Always**, or **Only in these hours** |
| **Outside these hours** | Wait until the hours start, or go to the fallback |
| **If nobody acknowledges** | Who is next, and after how many minutes |

A team without a rotation has only the shifts you add.

### Change a rotation

Edit the team. **Change from** is the day the new order begins, at first the next handover. The turns before it stay as they are.
The first person in the list has the first turn.

## Plan around the rotation

| To | Do this |
|---|---|
| Let somebody take a turn | Click the turn on the calendar and press **Cover this turn** |
| Add a period by hand | **Add shift** |
| Plan a vacation | **Time away**. Choose who covers, or leave it to the next in the rotation |

When there are several at the same time, a cover goes before a shift, and a shift before the rotation.

Time away counts in every team the person is in.

## When nobody is on call

**Nobody on call, next 30 days** lists the times without anyone, and why. Press **Fill** to add a person for that time.

| Reason | |
|---|---|
| **Nobody planned** | There is no rotation or shift |
| **Away** | The person is away and nobody covers |
| **No email** | The contact has no email address |
| **Account turned off** | The person's Danbyte account is turned off |

## The badge in the top bar

| Badge | |
|---|---|
| **Active** | Somebody is on call in at least one team |
| **Nobody** | Nobody is on call, and at least one team should have somebody |
| **Off hours** | All teams are outside their hours |

Press it to see who is on call, call them or send a mail. An administrator can
[turn it off](../reference/app-settings.md#monitoring-oncall).

## Who can see and change it

| Right | |
|---|---|
| **View** on on-call teams | See the schedule, with the **name, phone and email** of the people in it, also without a right on contacts |
| **Change** on on-call teams | Also rotations, shifts and covers |
| On-call absences | Time away has rights of its own |
