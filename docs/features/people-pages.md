---
icon: lucide/circle-user-round
---

# Users' pages

Click the name of a user anywhere to open their page: how to reach them, when they work and what is open for them. Your own is in the menu at the bottom left, **Your page**.

| Tab | What it has |
|---|---|
| **Overview** | Phone, email, working hours, last seen, sites, and the number of open tasks |
| **Change sets** | Those they made, submitted or approved |
| **Work** | Open tasks, changes and deliveries, and the [blueprints](blueprints.md) they deployed |
| **Reports** | The [problems](../monitoring/problems.md#follow-your-report) you reported, and what became of them. Only on your own page |
| **Activity** | Their lines in the [change log](change-log.md) |
| **Access** | Groups, permissions, API tokens and how they sign in. Only for administrators |

## What you see {#who-sees-what}

The page never shows more than you may see elsewhere.

- Email and phone need *view* on contacts, and the user must be a [contact](contacts.md).
- Tasks, change sets and activity are only those you may view. Administrators see all of them in the tenant.
- What you may not view is left out, and never shown as 0.

## Working hours {#working-hours}

Set your own under **Preferences → Profile → Working hours**, with your time zone. Your page then says **Available now**, or when you are back. When you are also a contact, both have the same hours.

## Last seen {#last-seen}

Danbyte keeps one time for each user: when they last used the mouse or keyboard on a page. Pages that refresh by themselves, scripts and API tokens don't count.

A superuser can turn it off under **Settings → Sites & people → Last seen**. All stored times are then deleted.

## What is not recorded {#what-isnt-recorded}

Danbyte doesn't keep which pages someone looked at, how long they worked, or a score of any kind.

## Turn the pages off {#turning-the-pages-off}

An administrator can do it under [**Settings → Sites & people → Site separation → User pages**](../reference/app-settings.md#people-separation). Only administrators then open the pages of others.

Use the API: [Sites and places API](../reference/api/sites.md#people).
