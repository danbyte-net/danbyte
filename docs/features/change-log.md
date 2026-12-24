---
icon: lucide/history
---

# Change log

The change log is Danbyte's automatic record of who changed what, and when. Every
time someone creates, edits, or deletes an object, Danbyte writes an entry - you
never have to remember to log anything.

Each entry shows a **field-by-field diff**: the old value and the new value for
everything that changed, with friendly labels (you'll see "VLAN 10: prod", not a
raw ID).

Open any entry for the full view: the **Difference** summary and the complete
**Pre-/Post-change** snapshots both resolve related objects to their names -
where a field points at another object (a device, interface, prefix, tenant…)
you see the object's name with its raw UUID kept beside it, muted, so nothing is
lost. Names that can't be resolved (the object was later deleted) fall back to
the UUID.

A related object you can't view - a device at another site that a shared
address was bound to - shows as **hidden**: no name and no UUID, in the
diff, the snapshots and the API. In the API its value is `null`, with
`old_hidden` / `new_hidden` set on the diff and the snapshot keys listed in
`hidden_related`. For a user with limited access, a deleted related object
also shows as hidden, since its scope can no longer be checked.

A generated application flow is named after the hosts at its ends, and
keeps that name after it is detached or released until someone renames it.
When you can't view one of them, its entries name it as the flow's API does
- *WMS to Broker: wms-1 → Hidden* - in the entry, its `name` diff and
snapshots, and a search of the log, and its `binding_key` (which names the
ends by id) is `null`; see
[application flows](application-flows.md#permissions).

A support coverage entry is titled after its device (*Coverage of edge-01*;
older entries read *contract → device*). When you can't view that device -
it has since moved to another site, or is gone - the entry reads *Coverage
of Hidden*, on the global page and the object's tab, and a search of the
log does not match the device's name; an older title leaves out a contract
you can't view. The stored entry is unchanged.

A tenant can limit local IT to the
[names of people who share a site](../access/site-separation.md#names-of-colleagues).
Changes by others then read **Another user**. The entry keeps the name, and
administrators and head office see it.

!!! note "Change log vs. journal"
    The change log is the *automatic* record of what changed. A
    [journal](journals.md) is where people write *their own* notes about an
    object. They sit side by side.

## Where to find it

| Place | What it shows |
|---|---|
| **Governance → Change log** | The global feed across the whole tenant. Filter by action, object type, user, or **source** - UI (a browser session), API (a token request), Assistant (a write the in-app assistant made), or System (workers and shell) - and search. An Assistant entry still names the person who asked for it: it acts with their access, not its own. Click any entry to expand its diff. Filters and the page number live in the URL, so the back button returns to the view you left and a filtered view can be shared as a link. |
| **Change log tab** on a detail page | Just that one object's history. |

One name everywhere: the global page and the per-object tab are both called
**Change log** - the same record at two scopes (the page was previously
"Audit log", the tab "History"; the URLs `/audit-log` and `?tab=history`
still work).

Every object you can edit has a **Change log** tab on its detail page - prefixes, IP
addresses, devices, sites, VRFs, VLANs, manufacturers, device types, cables,
interfaces, IP statuses and roles, route targets, custom fields, tags, tenants,
locations, compliance rules, and the rest. If a model can be changed, its
changes are tracked and shown there (next to the **Journal** tab).

## What's recorded

The change log covers the things people edit:

- **IPAM & DCIM** - prefixes, IP addresses, VRFs, VLANs, sites, route targets,
  manufacturers, device types, devices, interfaces, ports, cables, IP statuses,
  IP roles.
- **Configuration** - custom fields, monitoring check templates and assignments,
  alert rules, notification channels, silences, deployment settings.
- **Organization** - tenants and tags.

!!! note "Changed in 0.21"
    Status edits were not recorded after the IP status model became the
    shared Status catalog; they are again, under the type `api.status`
    (the Audit log's *Status* filter). Entries from before that change keep
    the type `api.ipstatus` and still link to the status.

Bulk edits (changing many rows at once) are recorded too - one entry per affected
object, each with its own diff. A relation changed in bulk (a status, a VRF, a
peer group) shows by name, as a single edit does.

A saved topology view's layout can run to megabytes, so its entries summarise
it - the top-level parts that changed and the size before and after - rather
than copying the whole layout. Its name still diffs as usual. See
[saved views](topology.md#saved-views).

### Events and a machine's logins

Some entries record something that happened rather than a changed field: a
stored secret was shown, a terminal was opened, a build was asked for. They
read as facts: *Host 10.0.0.5, Connected as admin*. In the API these are the
`facts` list (`key`, `label`, `value`); `changes` keeps the raw values. The
**Secrets shown** and **Connected** tabs of the change log list them.

A device's or virtual machine's own log also says what happens to its logins:
one was added, changed or removed, its password or key was replaced or shown,
or a terminal was opened with it. Names and user names only, never a value. Who
may view the machine but not its credentials sees that something happened, not
which login or user name.

### Cause

A change Danbyte derives from another one says why. The flows an
[application flow requirement](application-flows.md#requirements) writes
carry a **cause** - *Requirement 'WMS to Broker': WMS client installed on
wms-07* - shown under the entry's changes, with the user and request of the
change that triggered them, so the installation and the flows it documented
group together. The nightly sweep's entries read *nightly sweep* and are
written by the system. Ordinary edits have no cause. The API returns it as
`cause` on `/api/changelog/`. A reader who can't view every address, range
and prefix reads a flow's cause as just *Requirement 'WMS to Broker'*: what
set it off may be a host at another site.

Not every writer is a person. An [Outpost](../monitoring/outposts.md) writes as
itself, and is named that way - `outpost:probe-1` - with no linked user account,
because there is no user to link. The name is the whole record of who, which is
what you want it to say.

### Access

Who may do what is logged too, since 0.22. Pick **Access** in the type filter
for all of it, or one type:

| | What an entry says |
|---|---|
| **User** | Made, changed, activated or deactivated, deleted, superuser given or taken, tenants, groups joined and left. That a password was changed or reset and that a link to choose one was sent, never the password. Two-step sign-in turned on, off or required |
| **Group** | Made, renamed, deleted. Who joined or left is one entry, on the user; the group's own Change log tab shows it as well |
| **Permission** | Which object types, actions, sites, tenants, groups and users came and went |
| **API token** | Made, changed, revoked, for whom and what it may do. Of the token only the prefix the list shows |
| **Identity providers and group mappings** | Every field. Secrets only as *changed* |
| **Directory settings, separation, names of colleagues, approval rules** | As any other setting, and found under **Access** |

One save is one entry per object, whatever it touches. A save or a sign-in that
changes nothing writes nothing, so a directory with thousands of people does not
fill the log.

Changes nobody made by hand are by **System**, and say why: *Sign-in through
Entra* when a provider or the directory moves somebody between groups,
*Upgrade to 0.22.0* when a release changes a built-in group.

The user, group and permission forms have a **Change log** tab for the history
of that one.

**Who reads them.** These objects belong to the installation, not to a tenant.

- A deployment administrator reads every entry.
- A tenant administrator reads those that concern the tenant: its users, the
  groups and permissions that give rights in it, its tokens. Names from other
  tenants are left out and counted: *2 outside this tenant*.
- Nobody else reads any, whatever they may view.

Settings and approval rules stay readable as before for those who can view them.

**They stay as written.** Nothing in the interface or the API edits or deletes
an entry. These are kept for five years, see
[below](#how-long-entries-are-kept).

They are not sent to [webhooks](webhooks.md), also not to one
that takes every type.

Sign-ins and failed sign-ins are not in the change log. In the API,
`/api/changelog/?access=1` lists the entries.

!!! note "Changed in 0.22"
    Logging of accounts, groups, permissions and tokens starts with this
    version. What was changed before the upgrade was not recorded and can't be
    recovered.

### Syncs and polls

Danbyte reads a source such as PRTG, Zabbix, a Windows server or a hypervisor
every few minutes and writes down when it did and what came of it. That is no
change to the object, so by default it is not logged, and an entry about a real
change leaves those columns out. What a sync changes stays logged by
**System**: a DHCP reservation that moved, a connection that was turned off.

A company that wants a record of everything sets **What to save** to
**Changes and all syncs** under **Settings → Backups & retention → Retention → Change log**.
Only a superuser can,
and the switch is an entry itself.

| | Changes only (default) | Changes and all syncs |
|---|---|---|
| What people change | Yes | Yes |
| What a sync changes on an object | Yes | Yes |
| Each sync and poll | No | Yes, as a small entry with only the columns that moved |

Those entries stay out of the change log until you turn on **Show syncs** in
its filters; the download then has them too. In the API, add `routine=1` to
`/api/changelog/`. They carry `routine: true`. Measured with the default
intervals:

| One of these, per day | Up to 0.21 | Changes only | Changes and all syncs |
|---|---|---|---|
| PRTG connection, 400 groups | 1,008 entries, 85 MB | 0 | 1,008 entries, 0.6 MB |
| Zabbix connection | 312 entries, 0.6 MB | 0 | 312 entries, 0.1 MB |
| Windows server, 35 scopes, reservations and zones | 10,656 entries, 11 MB | 0 | 10,656 entries, 3.9 MB |
| Proxmox source | 288 entries, 7.8 MB | 0 | 288 entries, 0.1 MB |

High-volume data such as individual check results is never in the change log.

#### Entries of syncs from before 0.22

They stay until a superuser deletes them, with **Remove…** under [**Settings →
Updates → Steps after the upgrade**](../reference/app-settings.md#install-notes) or **Settings → Backups & retention → Retention → Change log**,
or on the server:

```bash
.venv/bin/python manage.py remove_sync_entries            # what would go
.venv/bin/python manage.py remove_sync_entries --delete
```

Only updates go that name no person and no cause, and whose every changed column
is one the system keeps for itself. An entry that shows anything else stays. With **Changes and all syncs**, only entries older than **Keep sync entries for** go. It works in small
steps while Danbyte is in use, and writes one entry that says how many went.

The database reuses the space at once and gives most of it back to the disk.
`--give-back-disk` rewrites the table to give back the rest: everything that
saves waits while it runs, seconds for each gigabyte that is left, so do that
at a quiet moment.

### Large values

A value over 8 KB is not copied into an entry: a structure shows as its keys and
size, a text as its beginning and length. One copy of an object is 64 KB at
most. Files and images are named, never copied. The code of scripts, export
templates and label templates is kept whole, because earlier versions are read
back from the log.

## How long entries are kept

Old entries are pruned automatically. By default they're kept for **730 days**
(two years), after which they're removed. Entries about [access](#access) are
kept for **1825 days** (five years), and never shorter than the others.

Entries of [syncs and polls](#syncs-and-polls), if you log them, are kept for
**30 days**.

A deployment administrator changes these under **Settings → Backups & retention → Retention → Change log**; 0 keeps
entries forever.

## Related

- [Journals](journals.md) - your own notes on an object.
- [Permissions & access](permissions.md) - who can change things in the first
  place.
