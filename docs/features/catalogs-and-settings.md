---
icon: lucide/list-checks
---

# Statuses & roles

Danbyte ships **no** statuses or roles - following the zero pre-filled data rule,
you define exactly the ones your network uses. Both live as small catalogs you
manage yourself, and both drive defaults and behaviour elsewhere in the app.

## Statuses

A **status** describes the operational state of an object - for example
*Active*, *Reserved*, or *Deprecated*. Each status has a name, a color (shown as
a badge wherever the status appears), and an optional description. The
statuses list shows the badge and, beside it, a **Color** column with the raw
hex value, sortable, so the exact value can be read or copied off the table.

Statuses are **shared across object types**: one *Active* row can be made
available to devices, prefixes, IP addresses, racks, … so it reads identically
(same color) everywhere. Each status picks which objects it applies to:

| Field | Effect |
|---|---|
| **Available to** | The object types this status can be used on (IP addresses, Devices, Prefixes, Racks, Clusters, VMs, Cables, Circuits, Power feeds, Wireless LANs, Tunnels, Locations, IP ranges, Inventory items, VLANs, Maintenance & outage events). Only statuses available to an object show in its form, and the API holds to the same rule - a single edit or a bulk edit that sets a status not available to that type answers 400, and a spreadsheet import refuses the row. An object already wearing such a status keeps it through edits and re-imports that leave the status alone. |
| **Default for** | Object types for which this status is applied on create. At most one default per (tenant, object type) - a subset of *Available to*. |

IP-specific flags still apply when a status is available to IP addresses:

| Flag | Effect |
|---|---|
| **Available** | Marks the status as "this address is free to use" (utilisation maths). |
| **Requires note** | Prompts for a note when an IP is set to this status. |

[Maintenance & outage events](maintenance.md) carry their workflow semantics
the same way - as flags on the row, so renaming a status never changes what it
does:

| Flag | Effect |
|---|---|
| **Suppresses alerts** | An event in this status silences monitoring alerts for its impacted devices. |
| **Closes the event** | An event in this status counts as finished and releases its silence. |

**Planned** marks a status as planned work, not yet built: a cable in it
draws as a planned run (long dash) on [floor plans](floor-plans/cables.md#seeing-cables-ab-routed-through-the-trays).
A device, rack or part in it counts as arriving, not installed, on the
[Sites overview](site-overview.md#planned-equipment) and a site's
[Equipment tab](../models/site.md#the-equipment-tab), and a device in it shows
its LEDs off in 3D.
Of the built-in statuses only **On the way** (devices and parts, new in 0.22)
comes planned, and it also pauses checks: it is what
[deliveries](deliveries.md) use. Tick another yourself; `is_planned` in the API.

**Pauses checks**, offered on a planned status, stops checks and alerts for the
devices in it, such as equipment on its way in a [delivery](deliveries.md#monitoring-on-the-way).
It is off for every existing status; `pauses_checks` in the API.

The built-in statuses your tenant had in use (Active, Reserved, …) are seeded
on upgrade and merged - so the *Active* you used on IPs becomes the *Active*
your devices and prefixes use too. Manage them all under **Statuses**.

After that the scopes are yours. `bootstrap` (every start and upgrade) only
creates a built-in status the tenant is missing, and gives an object type its
built-in statuses and default only the first time the type appears, as VLANs
did in 0.17. It never puts back a default or an availability you removed.

??? note "Two defaults for one object type after 0.17.0 or 0.17.1"
    Before 0.17.2, `bootstrap` and the 0.17 upgrade put the built-in default
    back beside the one you chose. The 0.17.2 upgrade repairs it: where an
    object type has exactly two defaults and one is the built-in (*Active*;
    *Connected* for cables; *Tentative* for events), the built-in loses the
    default and your choice stands. Anything else is left alone - open
    **Statuses** and set the default you want; saving it clears the other.

    Availability it put back (a *Decommissioning* you had taken off devices,
    say) cannot be told from your own, so it is not repaired. Edit the status
    and untick the object type again.

!!! tip "Statuses can opt out of monitoring"
    The monitoring **skip** policy can name statuses whose addresses aren't
    checked - point it at *Reserved*, say, and reserved IPs won't be polled.

### Naming a monitoring check state

A check always ends in one of six states - *Up*, *Degraded*, *Down*,
*Unknown*, *Stale*, *Skipped*. Those are what alert rules, escalation and the
Outposts run on, and they never change. What you **call** them is yours: tick
**Speaks for a check state** on a status, pick the state, and that status's
name and colour replace the shipped ones everywhere monitoring is shown - the
Monitoring column and its split badge, the roll-up on a device or prefix, the
filter rail, and the charts on the Monitoring dashboard. Call *Down*
"Critical" in your own red and the whole product says Critical.

Two rules follow from what actually gets stored:

- **One status per state.** A check records the state, not the status, so a
  second claimant would be indistinguishable after the fact. The form says
  which status already has a state when you try to take it.
- **The state is still what travels.** Webhook payloads, the notification
  digest and the API keep sending `down` - the name is presentation, so a
  script you wrote against Danbyte doesn't break when somebody renames a
  status.

A status that speaks for a state also becomes pickable wherever a check state
is - mapping [Zabbix](../monitoring/zabbix.md) severities onto Danbyte
statuses, for one, which then reads in your vocabulary rather than ours.

## IP roles

An **IP role** describes the functional purpose of an address - for example
*Gateway*, *Loopback*, or *VIP*. Like statuses, each role has a name, a color, an
optional icon, and a description.

Roles carry their own flags:

| Flag | Effect |
|---|---|
| **Gateway role** | Marks this as *the* gateway role, which [gateway autospawn](gateway-autospawn.md) uses to create gateway addresses. At most one per tenant. |
| **Virtual** | Marks the role as virtual (e.g. a VIP rather than a physical interface address). |

## Prefix roles

A **prefix role** says what a block of address space is for - *IT*, *OT*,
*Management*. It has a name, a color and a description, and is global or
local to a site. See [Prefixes → Prefix roles](prefix-crud.md#prefix-roles).

## Finding a setting

**Settings** in the user menu opens the first page you may use: **General** for
an administrator, **Email** for the local IT of a site. Everybody else has no Settings, only their
own [**Preferences**](#display-preferences).

The pages are ordered by what a setting is *about*, not by who may change it.
You see the pages and cards that you may change.
[Settings in Danbyte](../reference/app-settings.md) lists every setting with its
default, its level and who may change it.

| Group | Page | Tabs and cards |
|---|---|---|
| | [**General**](../reference/app-settings.md#general) | *Identity*, *Date & time*, *Object numbers*, *Report cover*, *Document file types* |
| | [**Email**](../reference/app-settings.md#email) | **Delivery**: *Mail server*, *Summary email*. **Preview** |
| | [**Tables & menu**](../reference/app-settings.md#tables) | *Table layouts*, *Layout presets*, *Menu* |
| | [**Devices & maps**](../reference/app-settings.md#devices) | **Devices**, **Floor plans**, **Topology**, **Site map** |
| Access | [**Sign-in**](../reference/app-settings.md#sign-in) | **LDAP**, **Single sign-on** |
| | [**Security**](../reference/app-settings.md#security) | *Sessions*, *Confirm it's you*, *SSH terminal*, *Personal logins*, *API tokens and saved passwords*, *Secret store* |
| | [**Sites & people**](../reference/app-settings.md#people) | *Site separation*, *Site access*, *Deliveries*, *Last seen* |
| | [**Changes**](../reference/app-settings.md#changes) | *Approval rules*, *Changes by tokens, scripts and assistants* |
| Operations | [**Monitoring**](../reference/app-settings.md#monitoring) | **Checks**, **Alerts**, **Discovery**, **SNMP** ([the cards](monitoring.md#the-settings-tab)) |
| | [**Vulnerabilities & lifecycle**](../reference/app-settings.md#lifecycle) | *Vulnerability data*, *priority* and *notifications*, *End-of-life data*, *Support coverage* |
| | [**Integrations**](../reference/app-settings.md#integrations) | **Integrations**, **Assistant**, **Plugins** |
| This installation | [**Network**](../reference/app-settings.md#network) | *Address of Danbyte*, *Site certificate*, *Notification channels*, *Allowed internal addresses* |
| | [**Updates**](../reference/app-settings.md#updates) | *Release source*, *Releases*, *Versions*, *Services* and more |
| | [**Backups & retention**](../reference/app-settings.md#backups) | **Backups**, **Retention**: *Change log*, *Disk cleanup* |

Until 0.22 many of these were on other pages. Their old addresses and names still
lead to them. A page asks before you leave it with changes you did not save.

### Levels: whom a setting is for {#levels}

The right of every card says whom it is for: **All tenants**, the name of the
tenant, or a site. Where you may change more than one of them it is a choice, and
the card opens on the one that counts in this tenant.

| Level | What it says |
|---|---|
| All tenants | The default. A line names the tenants that do not follow it: *Danbyte Demo has its own settings.* Changing it does nothing for them. |
| A tenant, a site | **Own settings**. Off, the card shows the settings that count, and nothing can be changed. On, they start as a copy of those, and from then on they are the tenant's or the site's. |

To go back to the default, turn **Own settings** off and save.

**An installation with one tenant** shows no level: a card sets the value for all
tenants, and that tenant follows it. So does a second tenant when you add one.
Only where the tenant already has its own settings do both levels show, as there
are two values then.

A save sends only what you changed, so a change somebody else made to another
field of the card in the meantime stays.

### Search {#search}

The **search box** above the pages finds single settings: by the name of a card
or a field, and by the words people use for it. "logo" gives **Identity**,
"warranty" gives **Support coverage**. Picking a result opens the page at the
right tab and level, brings the card into view and marks it for a moment. Only
what you may change is found. Users, groups, permissions, tags, statuses, custom
fields, webhooks, SNMP profiles and sensors, shared logins, connect protocols and
the device library are found too, though they are in the main menu.

The [global search](search-and-macs.md) reaches the same list, so you can type
"session timeout" from anywhere without opening Settings first.

Links go to a card by its name: `/settings/email#mail-server`. The card opens on
the level that counts; `?scope=deployment`, `tenant` or `site` asks for another.
A card that got another name or page is still found at its old address.

Every page and card is declared once in
`frontend/src/lib/settings-catalog.json` - JSON because two languages read
it: the SPA builds the menu and both searches from it, and the assistant
answers "where do I change X" from the same file. A test fails when a card has
no entry there, when an entry has no card, or when a field can't be found.

A card with a page in these docs links to it: the book beside its name, from `docs`
in its entry. Every card is also on [Settings in Danbyte](../reference/app-settings.md).
`frontend/src/lib/docs-settings.test.ts` fails when that list lacks a card or a field,
when the docs name a setting by a page, tab or card that isn't there, and when a link
from the app has no page or anchor in the docs.

## Managing the catalogs

Both catalogs work the same way: a list page (filterable by their flags), plus
create, edit, and delete. The form gives you a color picker, the flags above, and
a sort weight to control display order. When you delete a status or role that's
in use, Danbyte warns you how many addresses reference it first.

## Display preferences

**Preferences** in the user menu is a page of its own, for how Danbyte looks and
behaves for you. Its cards are in tabs:

| Tab | What is there |
|---|---|
| **Display** | *Appearance*, *Tables*, *Dates and times*, *Maps*, *Table layouts* |
| **Profile** | *Picture*, *Working hours*, *Task emails* |
| **Menu** | *Navigation*, and *Sidebar*, which arranges your menu (see [below](#sidebar)) |
| **Sign-in & keys** | *Password*, *Two-factor authentication*, *My logins*, *API tokens* |

The settings search finds a card by name and opens its tab. Each card has its
own **Save** button and shows *Unsaved changes* until you press it. What you
changed stays when you look at another tab, whose name then reads *Unsaved*, and
leaving the page asks first. Only *Appearance* applies as you change it: theme
and link styling live in the browser, not on your profile.

*Table layouts* lists the tables whose columns you changed, each with **Reset**: it
goes back to the [preset](table-preferences.md#layout-presets-administrators) or
default that applies to you. The columns themselves are changed in the **Columns**
menu of the table.

| Setting | What it does |
|---|---|
| **Theme** | Light, dark or system (follow the operating system) - applied immediately. The top bar's toggle flips between light and dark. |
| **Table density** | Normal or compact rows. |
| **Default page size** | How many rows per page in tables - 10 to 2000. |
| **Timestamps** | Relative ("3h ago") or absolute in tables - the exact form is always on hover. |
| **Date format** | How calendar dates render: ISO (`2026-01-31`), `31.01.2026`, `01/31/2026`, `31 Jan 2026`, … |
| **Clock** | 24-hour (`14:30`) or 12-hour (`2:30 PM`). Chart axes, time pickers and service hours follow it too, whatever the browser's language. |
| **Time zone** | Left alone, times are shown in the zone of your own computer, also when you travel. Pick a zone (e.g. `Europe/Copenhagen`) to see them in that one instead. The list comes from the server's own time zone database; renamed zones (`Europe/Kiev` → `Europe/Kyiv`) are converted on save. |
| **Start page** | Where Danbyte opens right after you log in. |
| **Menu style** | *Standard*, one scrolling list, or [*Side panel*](#side-panel): the sections in one column and the pages of one section in a second. The menu follows the pick at once; **Save** keeps it. |
| **Menu spacing** | *Normal*, or *Compact* to bring the entries of the menu closer together, so more of a long section fits. The menu follows the pick at once; **Save** keeps it. The text stays the same size, and the menu folded to icons is the same in both. |
| **Keep only one menu section open** | Opening a sidebar category (or landing on one of its pages) closes the others, so only the section you are in is unfolded. Off by default: categories stay as you left them, and *Collapse all* / *Expand all* at the top of the menu still work either way. |
| **Striped table rows** | Alternating row shading; on by default. |
| **Show filters over the table** | Opens the filters [over the table](table-preferences.md#floating-filters) instead of beside it; off by default. |
| **Show filters when a list opens** | Whether lists open with their [filter rail](table-preferences.md#hide-filters); on by default. The **Filters** button on a list overrides it for that browser tab. |
| **Ask before deleting** | Whether delete actions ask for confirmation. |

These are saved to your own profile, so they follow you and don't affect other
users. Each acts as a personal override on top of the tenant default.

Date format and clock default to **Auto (tenant default)**: they
follow the *Date & time* card under **Settings → General**, for the tenant or
for [all tenants](#levels). Pick an explicit value to
override just for yourself; set it back to Auto to inherit again. Date pickers
across the app display dates in whatever format resolves for you (the value
stored is always ISO).

### Whose time zone {#time-zones}

Everybody sees times where they are. A person's time zone is, in this order:

1. the one they picked under **Preferences**;
2. the one of their computer, unless an administrator shows one zone to
   everybody;
3. the installation's or tenant's.

**Display time zone** on the *Date & time* card (**Settings → General**) is **Each
user's own** or **One for everyone**. The zone beside it is what
everybody gets, or, with each person's own, what is used where no one person
reads: scheduled reports, digests and mails to a channel.

Mails and bell messages to a person use the same order. Danbyte keeps the last
zone your browser had on your profile for that, overwritten each time, and
always names the zone in them. The calendar feed carries its zone, so your
calendar app shows its own.

Where a time isn't your computer's, it says so: *2026-12-23 01:30 to 02:30
Kyiv time* beside a planned change, a maintenance window or a silence, and in
a date and time field *01:30 Kyiv is 00:30 where you are.* What you type is
always meant in the zone the page shows.

Over the API, `display_timezone` sent without `one_timezone` turns on one zone
for everybody, as it did before 0.22.

### Sidebar {#sidebar}

The *Sidebar* card on **Preferences** trims the menu to what you use. Each
section (IPAM, Circuits, Power, Wireless, VPN, …) has a switch; open a section
to switch single pages off. Drag sections by their grip to reorder them, and
pages within their group. The preview beside the list shows the menu as it
will read. **Save** keeps it; **Reset to default** drops your layout.

With the *Side panel* style the preview has its two columns: click a section in
it to see its pages. The card also has a second list, **Bottom**: what stays
at the foot of the first column. Drag a section or a single page there, and
back. A page moved there gets a row of its own and leaves its section; dropped
anywhere in the upper list, it returns to it. **Governance**, **Customize**,
**Integrations** and **Admin** start there. The standard menu has no bottom and
shows everything in its usual place.

For a quick tidy, right-click a section header in the sidebar (or use the
**⋯** that appears on hover) and pick **Hide section**, or in the side panel menu **Keep at the bottom** and **Move
up**; the toast offers **Undo**. **Customize sidebar** in the same menu opens this card.

- Hiding only tidies the menu. Every page still opens by link, search and
  bookmark, and what you may see or change is unchanged.
- Dashboard and Favorites always stay.
- The layout is saved to your account, so it follows you to every browser and
  tenant.
- Only what you hid and moved is stored, not a copy of the menu. A page or
  section added in a later release shows up in its usual place.

Administrators can publish their own layout as the starting sidebar for
everyone in the tenant who has not saved one: **Settings → Tables & menu → Menu**, **Publish** or **Clear**. Your own layout always wins over
it, and **Reset to default** returns to it.

API: the layout is the `sidebar` key of `GET/PUT /api/me/prefs/` -
`{"v": 1, "order": [section ids], "hidden": [section ids and page URLs],
"items": {section id: [page URLs]}, "bottom": [section ids and page URLs],
"main": [section ids and page URLs]}`, or `null` to reset. `bottom` is what is
kept at the bottom, in order, and `main` what ships there and was moved up;
leave both out for the bottom as shipped. The standard menu is one list and
ignores them. An id can be in one of them only.
Administrators
manage the tenant default at `GET/PUT/DELETE /api/prefs/sidebar/default/`.

### Side panel menu {#side-panel}

**Menu style: Side panel** splits the menu in two columns: the sections, and
the pages of the one you pick under their headings.

- Clicking a section shows its pages and leaves the page you are on. Going to a
  page of another section, by a link or the search, shows that section.
- The « at the top of the pages folds them away and gives the room to the page.
  Danbyte keeps it as you left it in this browser. Folded, a click on a section
  opens its pages over the content until you pick one, press ++escape++ or click
  elsewhere; the » there keeps them open again. Nothing opens or closes because
  the mouse moved.
- The pin beside a section's name, **Keep open**, leaves its pages there when
  you pick another section, for work in several at once. It is filled while it is
  on; **Stop keeping open** undoes it. Not with *Keep only one menu section open*.
- The sidebar button, or ++ctrl+b++, shrinks the first column to icons, with
  the pages beside it or folded.
- ++arrow-up++ / ++arrow-down++ move in a column, ++arrow-right++ goes into the
  pages, ++arrow-left++ back to the section.

Favorites is a section of its own there. In a window under 768 pixels wide you
get the standard menu.

## See also

- [Gateway autospawn](gateway-autospawn.md) - how the gateway role is used.
- [VLANs, VRFs & route targets](ipam-objects.md) - the other IPAM catalogs.
- [Tags & custom fields](tags-and-custom-fields.md) - attach your own attributes.
