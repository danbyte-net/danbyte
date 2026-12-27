---
icon: lucide/send
---

# Notifications

A channel sends alerts to mail, chat, PagerDuty or your own system.

## Get told about one device, prefix or address

Press **Notify me** on its page. You get a mail at your own address each time its status changes. Turn it off again under
**Notifications → Subscriptions**.

## Add a channel {#add-a-channel}

1. Open **Monitoring → Alerts → Channels** and press **New channel**.
2. Pick the type and fill in the address or key.
3. Set **Minimum severity**, and **Only these statuses** if you want fewer. **Only for** [limits it](#only-for) to sites, device roles or tags.
4. Press **Send test**. An error shows what the receiver answered.

| Type | You need |
|---|---|
| Slack, Discord | The URL of an incoming webhook |
| Microsoft Teams | The URL of a workflow |
| PagerDuty | A routing key |
| Telegram | A bot token and a chat ID |
| Webhook | A URL. The alert is sent as JSON. `ip` is null for a [watched endpoint](certificates.md#watched-endpoints), and `target` names it |
| Email | Addresses or [on-call teams](#on-call). Needs a [mail server](../features/email.md) |

URLs, keys and tokens are stored encrypted and are never shown again. Leave the field empty to keep the one that is stored.

Messages have links to Danbyte when the [address of Danbyte](../features/email.md#address-of-danbyte) is set.

### Only some alerts {#only-for}

Under **Only for**, choose **Sites**, **Device roles** or **Tags**. It counts for every message of the channel.

- Several of one kind: one of them is enough. Two sites: alerts from either.
- Different kinds: all must match. A site and a role: that role at that site.
- A [watched endpoint](certificates.md#watched-endpoints) that is a host name has no site, role or tag. A channel with **Only for** doesn't get its alerts.

### The person on call {#on-call}

Add teams under **On-call teams**:

- On an email channel, the person on call in each team gets a mail, besides the other recipients. See [On-call](on-call.md#mail).
- On a Microsoft Teams channel, that person is [mentioned](#microsoft-teams).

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

### Telegram

1. Make a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Add the bot to the group or channel. In a channel it needs the right to post. A person must write to the bot first.
3. Write something there, open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id`. A group's ID is negative.
4. For one topic in a group, also copy `message_thread_id` into **Topic ID**.

## Every status change, without rules

Turn on **Send raw status changes** on a channel to send each change instead of alerts. **Delivery** is instant, at most one message a
minute, or batched, one every 30 minutes unless you change it. Limit it with a **Subnet** and **Only these statuses**.

A change that the receiver didn't accept is sent again.

## Who gets it {#subscriptions-and-the-notifications-page}

You can add users and groups to a mail channel, besides the addresses on it.

- **Notifications → Subscriptions** shows what you get and why. You can leave what you joined yourself.
- What an administrator gave you, or your group, you can't leave.
- A channel marked **self-subscribable** can be joined by users with *subscribe* on notification channels. Administrators don't have that
  permission by default. Superusers do.

**All channels** shows an administrator who gets what. The **Inbox** beside them has the messages of [the bell](../features/preferences.md#bell).

## A summary each day or week

See [Summary email](../features/email.md#email-digest).
