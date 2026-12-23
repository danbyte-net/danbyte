---
icon: lucide/circle-user-round
---

# People's pages

Click a person's name anywhere in Danbyte and you are on their page: who they
are, how and when to reach them, and what is open for them. Your own is in the
menu at the bottom left, under **Your page**.

A page puts in one place what you can already find elsewhere. It gives nobody a
right, and every number on it is the length of a list you may read yourself.

## What is on it

| Tab | What it shows |
| --- | --- |
| **Overview** | Address, phone, working hours, last seen and sites; open tasks, planned changes and deliveries; how their change sets went. A number leads to the list it counts. |
| **Change sets** | The sets they made, submitted or approved, with status, risk, sites, planned time, and whether one was sent back or merged without approval. The filters are those of the [Change sets](change-sets.md) list, plus risk, site and approval. |
| **Work** | Everything open for them, late first, as on [Planned](planning.md#planned) but with undated tasks too, and the [blueprints](blueprints.md) they deployed. |
| **Activity** | The [change log](change-log.md) for this person. |
| **Access** | Administrators only: groups, rights, API tokens (and which read stored secrets), [personal logins](personal-logins.md) by name and [open terminals](device-access.md#open-terminals), and how and when they sign in. |

## Who sees what

| | Colleague | Somebody who approves | Administrator |
| --- | --- | --- | --- |
| Name, picture, sites | Yes; of the sites, those you may view | The same | Every site |
| Address and phone | With the right to view contacts, when the person is a contact | The same | Yes |
| Working hours, last seen | Yes | Yes | Yes |
| Change sets | Those you may see | Those you may see | All in the tenant |
| Tasks, planned changes, deliveries | Those you may see | Those you may see | All in the tenant |
| Activity | Changes to objects you may view | The same | All in the tenant |
| Access | No | No | Yes |

- What you may not view at all is left out, not shown as nought.
- With [names kept to a site](../access/site-separation.md#names-of-colleagues),
  **Another user** is no link, and the page of somebody you don't see answers as
  if they didn't exist.
- A page is about the tenant you are in. A superuser, too, sees one tenant at a
  time; for somebody who doesn't work there, there is no page.
- An API token sees what its person sees.
- A deactivated account keeps its page, marked **Deactivated**, without hours or
  last seen. A deleted one has none, and its name is plain text.
- Names in pickers, on buttons and on task cards are no links, so choosing
  somebody doesn't take you away.

## Working hours

You state them yourself, under **Preferences → Profile → Working hours**, with
the time zone they are in. A night shift is written as it is said, *22:00 to
06:00*. Your page then says **Available now** and until when, or when you are
back, on the reader's own clock.

If you are linked to a [contact](contacts.md#working-hours), its hours are the
ones shown, and what you state is written to that contact, in every tenant that
has one. Somebody who edits the contact's hours changes them on your page too. A
reader without the right to view contacts sees what you last stated yourself.

They are what you say, never what Danbyte measured.

## Last seen

**Now**, *5 min ago*, *Yesterday*, then the date. Danbyte keeps **one** time per
person and overwrites it, at most once a minute, while the mouse or the keyboard
is used on a Danbyte page. These don't count: a page left open that refreshes by
itself, API tokens, scripts and background jobs.

Whoever may open the page sees it. It is one time for the whole install, not one
per tenant.

A superuser turns it off under **Settings → Sites & people → Last
seen**. Off means nothing is written, and the times that were stored are deleted
at once.

## What isn't recorded

- Which pages somebody looked at, or that somebody opened a person's page.
- How long somebody worked, or when they were online before the last time.
- Any score, ranking or comparison of people.

The Activity tab is the change log and nothing more: who changed what, kept as
long as [the change log is kept](change-log.md).

## Turning the pages off

[**Settings → Sites & people → Site separation → User pages**](../reference/app-settings.md#people-separation), for the installation
or for one tenant. Off, names are plain text and only administrators open the
pages; everybody still has their own.

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/people/{id}/page/` | The page. `{id}` is an id or `@username`. What the caller may not view is `null` or left out. `404` for somebody they don't see. |
| `GET /api/people/{id}/access/` | The Access tab, for administrators; `403` for anybody else who may open the page. |
| `GET`, `PUT /api/me/working-hours/` | Your own hours: `hours` in the shape of a contact's `business_hours`, and `tz`. A night is two days there: `"0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]]`. |
| `GET /api/change-sets/?author=` | Also `submitted_by` and `approver`; an id or `me`. `sites=1` adds the sites of each set. |
| `GET /api/deliveries/?responsible=` | Deliveries of one person. |
| `GET /api/blueprint-deployments/?person=` | Deployments by one person. |
| `GET /api/changelog/?user_id=` | Changes by one person. |
