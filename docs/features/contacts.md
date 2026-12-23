---
icon: lucide/contact
---

# Contacts

Contacts are the **people and teams responsible for your infrastructure** - and
you can attach them to almost any object (a site, a device, and more) in a
specific role and priority.

You build it in three layers: **contact groups** and **contact roles** (how you
organize and classify contacts), the **contacts** themselves, and then
**attaching** a contact to the objects it's responsible for.

## Add a contact group or role

- A **contact group** bundles related contacts together - for example by team,
  vendor, or department.
- A **contact role** describes the capacity a contact acts in - *technical*,
  *billing*, *on-call*, and so on.

For either, open the matching page under **Organization** in the sidebar
(**Contact groups** or **Contact roles**), click **Add**, give it a **name** and
**slug**, and save.

Contact groups can **nest**: pick a **parent group** on the form to build a tree
(*Vendors → Carriers → Acme NOC*). A group can't be its own ancestor - Danbyte
blocks cycles - and NetBox contact-group trees import losslessly.

!!! note "Nothing is pre-filled"
    Danbyte ships no sample groups or roles - you create exactly the ones your
    organization uses.

## Add a contact

1. Open **Organization → Contacts** and click **Add contact**.
2. Give it a **name** (must be unique).
3. Optionally fill in the **title**, **phone**, **email**, **address**, and a
   **link** (such as a profile or ticket queue), and put it in a **group**.
   Phone numbers render as `tel:` links wherever they show, so a click
   places the call through your desk's softphone or Teams; e-mail addresses
   are `mailto:` links the same way. The contact page has a copy button for
   the address, line breaks included.
4. Optionally set **working hours** - see below.
5. Save.

## Working hours

A contact can record when they are actually reachable, so at 02:00 you can see
who is on shift instead of guessing. Tick the days they work, set a start and
end time on each, and pick the **time zone** those times are stated in. The
zone is **required** once any hours are set: without it "08:00-17:00" cannot
answer whether they are reachable right now, which is the whole point of the
field, so Danbyte refuses the half-set state rather than storing a schedule
that reads as unknown forever.

Two presets cover the usual shapes: **Mon-Fri 08-17** and **24/7**. A day can
hold more than one span - press **+** on a day to add a break, so
*08:00-12:00, 13:00-17:00* records a desk that closes for lunch. Spans on a day
may not overlap; they are sorted for you. A night shift goes on the day it
starts, *22:00 to 06:00*.

The contact's page then shows the hours as one line - *Mon-Fri 08:00-17:00
Europe/Copenhagen* - with an **Available now** or **Outside hours** badge beside it.

A contact that is a Danbyte account shares its hours with
[that person's page](people-pages.md#working-hours): what they state there is
written here.

The same two things are columns on the Contacts list - **Working hours** and
**Available** - off by default; turn them on from the **Columns** menu, and the
layout is remembered like any other table's.

!!! note "No hours is not the same as closed"
    A contact with no hours recorded shows neither badge. "We don't know when
    they work" and "they are off shift" lead to different decisions during an
    incident, so Danbyte never guesses one from the other. The API says the
    same thing: `open_now` is `null`, not `false`.

## Attach a contact to an object

Once a contact exists, attach it to the things it's responsible for. Open the
detail page of a **site** or **device** and go to its **Contacts** tab.

1. Click to attach a contact.
2. Pick the **contact** - or, on the **People** tab, a Danbyte user (see
   below).
3. Choose the **role** it acts in here (technical, billing, …).
4. Set a **priority** - primary, secondary, tertiary, or inactive.
5. Save.

The same contact can be attached to many objects, each with its own role and
priority. To remove an attachment, detach it from that object's Contacts tab.

## People as contacts

The attach picker has two tabs: **Contacts** and **People**. People lists the
active users of the tenant, with their avatar. Picking one attaches that
person directly: Danbyte makes their contact on the spot, or reuses the one it
made before, so there is nothing to create first.

- **One contact per person per tenant.** Every attachment of the same person
  uses the same contact. If a plain contact already carries their exact name
  and email, Danbyte links that one instead of making a near-duplicate. When
  another contact already has their name, the new one is named
  *Jane Doe (jdoe)*.
- **Name and email follow the account.** Rename the user or change their
  email and their contacts follow. On the contact form the two fields are
  read-only and marked **From account**; phone, title, group, working hours,
  tags and the rest stay editable on the contact. The API answers a different
  `name` or `email` on a linked contact with a `400`.
- **Linked contacts show it.** The contact's page and the contact tables lead
  with the person's avatar and a **User** badge.
- **Deactivated or deleted users.** The link is removed and the contact stays
  as a plain contact with its last name and email, so attachments and history
  keep saying who it was. The change log records the unlink.

Where a tenant limits [names to people who share a site](../access/site-separation.md#names-of-colleagues),
the contact of somebody you may not see is left out of the contact list, search
and exports, and reads **Another user** on the objects it is attached to.

Who sees the People tab is the same rule as every other people picker - see
[Picking people outside Admin](permissions.md#picking-people-outside-admin).
Without it the picker shows contacts only. Attaching a person who has no
contact yet also needs permission to add contacts. The server checks both,
and only accepts users who can work in the active tenant.

!!! note "Copied, not looked up"
    A linked contact stores the name and email and Danbyte keeps them in step
    with the account, rather than reading the account each time. Exports,
    search, notifications and the API keep reading the contact as before, and
    a contact outlives its account.

The link is not part of the contact form, the round-trip export/import file or
the contact's writable API fields: it is made only by picking a person. A
contact's read shape carries `user` (`id`, `display_name`, `avatar`), `null`
for plain contacts. The attach endpoint takes `user_id` in place of
`contact_id`:

```http
POST /api/contact-assignments/
{"user_id": 12, "object_type": "api.site", "object_id": "…", "priority": "primary"}
```

!!! tip "See where a contact is used"
    Open any contact to see an **Attached to** list - every object it's currently
    responsible for, with a link to each.

!!! warning "Groups and roles in use can't be deleted"
    If a group or role is still referenced by a contact or an attachment, Danbyte
    blocks the delete. Clear those references first.

## Open a contact group

Clicking a name in **Organization → Contact groups** opens that group's detail
page. Because groups nest, the page is how you walk the tree: the parent is a
link under the title (up one level), and the **Child groups** tab is the way
down.

- **Overview** - name, slug, description, the parent group, and the two counts
  the tabs list.
- **Child groups** - the groups nested *directly* under this one, one hop, not
  the whole subtree. Each row links to its own page, so you walk deeper a level
  at a time. Powered by `GET /api/contact-groups/?parent=<id>`.
- **Contacts** - every contact in this group, using the same table the main
  Contacts page draws (minus the redundant Group column). This is the list to
  read before you rename or delete a group: it is what the delete guard counts.
- **Journal** - your notes on this group.
- **Change log** - the automatic record of changes to the row.

Both counts are one hop, not a subtree total, so the numbers on the tabs and the
rows in the tables can never disagree.

## Open a contact role

Clicking a name in **Organization → Contact roles** opens that role's detail
page, the same way every other object in Danbyte works.

- **Overview** - the role's name, slug, how many attachments use it, and when it
  was created and last changed.
- **Assignments** - every contact attached to something *in this role*, with a
  link to the contact, the object it's attached to, and the priority. This is the
  list to read before you rename or delete a role: it is exactly what the delete
  guard is counting.
- **Journal** - your notes on this role.
- **Change log** - who changed which field, and when. Danbyte has
  been recording this since roles were added.

## Tags & custom fields

Need to track something extra - a Slack handle, an escalation tier, working
hours? Add a **custom field** for contacts and it appears on every form. See
[Tags & custom fields](tags-and-custom-fields.md).
