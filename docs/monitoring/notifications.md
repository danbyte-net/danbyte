---
icon: lucide/send
---

# Notifications

A channel sends alerts to mail, chat, PagerDuty or your own system.

## Get told about one device, prefix or address

Press **Notify me** on its page. You get a mail at your own address each time its status changes. Turn it off again under
**Notifications → Subscriptions**.

## Add a channel {#add-a-channel}

1. Open **Monitoring → Alerts → Channels** and press **Add channel**.
2. Choose the **Type** and fill in the address or key.
3. Set **Minimum severity**, and **Only these statuses** if you want fewer. **Only for** [limits it](#only-for) to sites, device roles or tags.
4. Press **Send test**. An error shows what the receiver answered.

When a message can't be sent later, the channel shows **not sent** in the list. Hover it for the reason and the time. It goes away with the next message that is sent.

| Type | You need |
|---|---|
| Slack, Discord | The URL of an incoming webhook |
| Microsoft Teams | The URL of a workflow |
| PagerDuty | An [integration key](#pagerduty), and an API key to read acknowledgements |
| Telegram | A bot token and a chat ID |
| Webhook | A URL. The alert is sent as JSON. `ip` is null for a [watched endpoint](certificates.md#watched-endpoints), and `target` names it |
| Email | Addresses or [on-call teams](#on-call). Needs a [mail server](../features/email.md) |

URLs, keys and tokens are stored encrypted and are never shown again. Leave the field empty to keep the one that is stored.

Messages have links to Danbyte when the [address of Danbyte](../features/email.md#address-of-danbyte) is set.

### Only some alerts {#only-for}

Under **Only for**, choose **Sites**, **Device roles** or **Tags**. It counts for every alert and status message of the channel, not for problems that users report.

- Several of one kind: one of them is enough. Two sites: alerts from either.
- Different kinds: all must match. A site and a role: that role at that site.
- A [watched endpoint](certificates.md#watched-endpoints) that is a host name has no site, role or tag. A channel with **Only for** doesn't get its alerts.

### The person on call {#on-call}

Add teams under **On-call teams**:

- On an email channel, the person on call in each team gets a mail, besides the other recipients. See [On-call](on-call.md#mail).
  Without other recipients, **Send test** goes to who is on call now.
- On a Microsoft Teams channel, that person is [mentioned](#microsoft-teams).
- A PagerDuty channel calls who is on call in PagerDuty. Its teams are for [reported problems](#pagerduty).

### Microsoft Teams {#microsoft-teams}

1. In Teams, open the channel and choose **Workflows**. Pick the template that posts to a channel when a webhook request is received.
2. Copy the URL it gives you into **Webhook URL**.
3. Add your team under **On-call teams**, if you use [on-call](on-call.md).

With an on-call team, each alert mentions the person on call and has an **Acknowledge** button. The button opens Danbyte, where you sign in and confirm.
Outside the hours of the team, the fallback is mentioned, or nobody when the team waits for its hours. A resolved alert mentions nobody.

Under **Also send**:

- **Problems that users report to these teams**: a message with the object, the site and who is affected. What the user wrote is only in Danbyte.
- **When somebody else comes on call**: a message with who it is now and who it was before.

A mention needs the address that person signs in to Teams with. Danbyte uses the email address. If it is another one, set it yourself under
**Preferences → Profile → Microsoft Teams**.

**Send test** also mentions the person on call.

Teams answers *accepted* before anything is posted. When the test succeeds but no message shows, look at the run history of the workflow
in Teams.

### PagerDuty {#pagerduty}

An alert opens an incident in PagerDuty, and closes it when it is resolved.

1. In PagerDuty, open the service that gets the alerts. Under **Integrations**, add **Events API v2** and copy its **Integration Key** into
   **Integration key**. Danbyte sends the alerts with it.
2. Choose the **Region** of your account: **Europe** if its address ends in `eu.pagerduty.com`, else **United States**.
3. To read acknowledgements, open **Integrations → API Access Keys** in PagerDuty and make a **read-only** key. An administrator of PagerDuty can
   do that. Copy it into **API key**. PagerDuty shows it once.
4. Press **Send test**, and resolve the test incident in PagerDuty.

| You acknowledge | Then |
|---|---|
| The alert in Danbyte | The incident is acknowledged in PagerDuty too, also without an API key |
| The incident in PagerDuty | With an API key, the alert is acknowledged in Danbyte within about a minute, with your name and *(PagerDuty)* |

- Take an acknowledgement back in Danbyte and the incident stays acknowledged in PagerDuty: PagerDuty has no way to do that from outside.
- Resolve an incident in PagerDuty and the alert stays open in Danbyte until the check is up again.
- This is for alerts sent after you update to 0.23.
- One incident for a [root cause](alerts.md) is acknowledged on each side by itself.

For problems that users [report](problems.md), add the teams under **Problems reported to**. A problem then opens an incident too. Who acknowledges it
in PagerDuty takes the problem. Taking or closing it in Danbyte acknowledges or resolves the incident.

| **Send test** says | Do this |
|---|---|
| PagerDuty doesn't accept the integration key | Copy it again, from an **Events API v2** integration |
| The key is of an account in Europe, or in the United States | Change the **Region** |
| PagerDuty doesn't accept the API key | Make a new one under **API Access Keys**. An integration key doesn't work there |
| The API key has no right to read incidents | Use a key of the whole account, or of a user who may see the incidents |

When reading stops working later, the channel shows **sync failed** in the list, and the reason under **API key** in its form.

### Telegram

1. Make a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Add the bot to the group or channel. In a channel it needs the right to post. A person must write to the bot first.
3. Write something there, open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`. A group's ID is negative.
4. For one topic in a group, also copy `message_thread_id` into **Topic ID**.

## Every status change, without rules

Turn on **Every status change** on a channel to send each change, also those no alert rule is about. **Delivery** is **At once**, at most
one message a minute, or **Collected in one message**, every 30 minutes unless you change it. Limit it with a **Subnet** and **Only these statuses**.

A change that the receiver didn't accept is sent again.

## Who gets it {#subscriptions-and-the-notifications-page}

You can add users and groups to a mail channel, besides the addresses on it.

- **Notifications → Subscriptions** shows what you get and why. You can leave what you joined yourself.
- What an administrator gave you, or your group, you can't leave.
- An account that is turned off gets no mail.
- A channel marked **self-subscribable** can be joined by users with *subscribe* on notification channels. Administrators don't have that
  permission by default. Superusers do.

**All channels** shows an administrator who gets what. The **Inbox** beside them has the messages of [the bell](../features/preferences.md#bell).

## A summary each day or week

See [Summary email](../features/email.md#email-digest).
