---
icon: lucide/building-2
---

# ServiceNow

Danbyte imports devices and sites from a ServiceNow CMDB and keeps them in
step. What it finds waits in a review list: nothing enters the inventory until
someone accepts it, unless you choose the automatic mode.

Danbyte only reads. The client has no call that writes to ServiceNow; its one
`POST` asks for an access token.

## Setting up ServiceNow

Press **Setup script** in the *Add connection* dialog, or on a connection's
page, and paste the script into ServiceNow. It does steps 2 and 3 below, and
opens four tables that `cmdb_read` leaves closed. Step 4 stays manual.

### The setup script

1. In ServiceNow, elevate your role to `security_admin` (user menu → **Elevate
   role**). Creating access rules needs it.
2. **System Definition → Scripts - Background**: paste the script, keep the
   scope *global* and run it. Do this outside working hours: the sign-in
   property clears the instance's caches, which took 17 seconds on a small one.
3. Read the result. Every step says *created*, *updated* or *already there*.
   `DONE` is the last line; `STOPPED` gives the reason.
4. Do step 4 below.

| It makes | Details |
| --- | --- |
| The user | `danbyte.sync`, or the name you type. An existing user gets an empty first or last name filled in and the identity type *Machine*. An admin account is refused. |
| Role `cmdb_read` on the user | ServiceNow's own role. |
| Role `danbyte_read` on the user | New. It opens only the read rules below. |
| Read rules | `core_company`, `sys_dictionary`, `sys_db_object` and `sys_glide_object`, each also with `.*` for the fields. |
| The sign-in property | See step 3 below. |

It is safe to run again. It holds no password or secret and sets none. Danbyte
only generates the text; it does not contact ServiceNow for it.

!!! note "LEFT OUT"
    In ServiceNow the rule with the most specific name can decide alone. The
    first rule on a table or its fields could then take over from a broader one
    and lock other users out. The script therefore adds a read rule only beside
    an active one with the same name, where passing either is enough. Otherwise
    it says `LEFT OUT` and changes nothing there. Run **Test connection** to see
    whether the table is readable anyway. If it is not, a ServiceNow
    administrator has to decide how to open it.

    For the same reason, a later run removes Danbyte's rule (`REMOVED`) when
    the rule beside it is gone or switched off.

Without `core_company`, ServiceNow leaves manufacturer, vendor and company out
of every record. Without the other three, columns have no types.

### Undoing it

The **Undo** tab has a script that removes the role `danbyte_read` and the read
rules that ask for that role alone, also elevated to `security_admin`.

- The user stays, with `cmdb_read`. Delete it if nothing else uses it.
- The sign-in setting stays on: other integrations may rely on it.
- The role stays while another access rule uses it.
- The OAuth application is yours to delete.

### By hand

Menu names differ a little between releases.

1. **Plugins**: none. The Table API and the CMDB tables are part of the base
   system. Discovery, Event Management and Software Asset Management are not
   needed.
2. **User Administration → Users → New**: a user such as `danbyte.sync`. Give it
   a first and last name: the form in step 4 finds users by name. Set
   **Identity type** to *Machine* or, where the form has it instead, tick *Web
   service access only*. Then add the role `cmdb_read`, not `admin`, on the
   user's **Roles** tab. Assets, locations, models and column definitions may
   need a further read right; the connection test shows which.

    ![The integration user in ServiceNow, with a first and last name and the identity type Machine](../assets/servicenow/integration-user.webp){ width="420" }

3. **System Properties → All Properties**: set
   `glide.oauth.inbound.client.credential.grant_type.enabled` to `true`. Create
   it as a true/false property if it is not there. Creating it clears
   the instance's caches, so do this outside working hours on a busy one.
4. **System OAuth → Application Registry → New → New Inbound Integration
   Experience → New integration → Client credentials grant**. Name it
   `Danbyte`, type the same as the provider name, and choose the user from
   step 2 as the OAuth application user. The auth scope `useraccount` gives
   Danbyte what that user may read. If
   that field is missing, add it with **Configure → Form Builder**. Copy the
   client ID and client secret into a password manager.

    ![ServiceNow's Client credentials grant form: name, provider name, application user and auth scope](../assets/servicenow/oauth-application.webp)

5. Only if the test says the sign-in worked but the Table API answered 401:
   check **System Web Services → API Access Policies** and the user's roles.

A personal developer instance goes to sleep when nobody uses it, and is
reclaimed after a period without activity. Sign in to it now and then.

## Connecting

1. Turn on **Settings → Integrations → Integrations → ServiceNow**. It is off by
   default, per tenant. While it is off, its page and API answer 404.
2. Open **Integrations → ServiceNow → Add connection**.

![The Add ServiceNow connection dialog, with the Setup script button](../assets/servicenow/add-connection.webp){ width="560" }

| Field | Meaning |
| --- | --- |
| **Name** | Unique in the tenant. |
| **Instance** | `dev12345`, `dev12345.service-now.com` or the pasted https address. Only the host is kept. |
| **Sign-in** | *OAuth client credentials*, or *Username and password* for an instance without that grant. |
| **Client ID / Client secret** | From step 4. Encrypted at rest and never shown again. |
| **Verify TLS certificate** | On by default. |

Adding asks only for the sign-in. Saving opens the new connection and runs
[Test connection](#test-connection) by itself. When and how the import runs is
set in the last step of the [import setup](#importing-devices-and-sites).

Editing a connection also shows its **Schedule**:

| Field | Meaning |
| --- | --- |
| **Mode** | *Review* (default), *Automatic* or *Manual*. See [Modes](#modes). |
| **Interval in minutes** | Time between runs, 60 by default. |
| **Missing after days** | Days a record may be gone before it is reported, 7 by default. |
| **Address VRF** | Where primary addresses are looked up, and whether other VRFs are tried for an address that fits nowhere in it. |

Leave the login blank on an edit to keep the stored one. Changing the instance
address or the sign-in asks for the secret again, so a stored secret is never
sent to a new address.

## The connection's Overview

The Overview starts with three rows, each with its own button:

| Row | Done when | Button |
| --- | --- | --- |
| **Connected** | The last test signed in. | **Test connection** |
| **Import set up** | The [import setup](#importing-devices-and-sites) was saved. | **Set up import** / **Change setup** |
| **First sync** | A run has finished. The row is then **Last run**: its state, time and counts. | **Sync now** |

Until the import is set up, **Review**, **Linked**, **Runs** and **Unmatched
models** say *Set up import first*, with the button.

The ServiceNow list shows, per connection, the last test, the import (its
mode, or *Not set up*), the last sync and the number of open review rows.

## Test connection

**Test connection** signs in and tries each table. The result stays on the
connection's Overview:

| Data | Table |
| --- | --- |
| Network gear | `cmdb_ci_netgear` |
| Servers | `cmdb_ci_server` |
| Locations | `cmn_location` |
| Models | `cmdb_model` |
| Companies | `core_company` |
| Hardware assets | `alm_hardware` |
| Column definitions | `sys_dictionary` |
| Table definitions | `sys_db_object` |
| Column types | `sys_glide_object` |
| Choice lists | `sys_choice` |

| Access | Meaning |
| --- | --- |
| **Readable** | With the number of rows ServiceNow counts. |
| **Partly readable** | ServiceNow held back some of the first 100 rows it counted. |
| **Not allowed** | Refused, or the table has rows but none were returned. |
| **Not found** | The instance has no such table. |

The last three tables are optional: without them the column list has no types.

The connection's badge turns amber, **Partial access**, only when a table the
import needs is not readable: its CI tables (one of network gear and servers
before the setup), locations, and hardware assets when asset categories are
picked. When only other tables are closed, the badge stays **OK** and a muted
line names them, such as *Import works; Companies is missing*.

!!! warning "A short answer does not mean rows are gone"
    ServiceNow applies its row limit before its access rules, and its count
    can include rows the account may not see. A page can come back short or
    empty although there are more rows. Danbyte pages by the size it asked
    for, and never treats a missing row as a deleted one.

A test is not an edit, so it is not in the change log.

## Columns

The **Columns** tab reads one table's columns live: label, name, type, choices
and up to three sample values.

- Types, labels and choices come from ServiceNow's own definitions, including
  those inherited from parent tables.
- Where the account cannot read the definitions, the columns are taken from 20
  sampled records and marked **Type unknown**.
- Password fields never show samples.

## Importing devices and sites

**Import setup** on the connection's page has five steps, listed on the left;
a step already done can be gone back to there. The footer stays in view and its
button names the next step (*Continue to Sites*). Nothing is saved before the
last one.

1. **Equipment**: network gear and servers. Each can have a role for its new
   devices. **Planned and stock equipment** is one switch for the
   [hardware assets](#hardware-assets), with the model categories of the
   chosen tables picked; **Change** lists every category. Any other CI table
   (`cmdb_ci_…`, `u_…`, `x_…`) is added under **Advanced**.
2. **Sites**: the locations the chosen records are in, with the number of
   records each, most first. **Show all locations** lists the others. Pick
   the site a location is, or tick **Create site**. A device gets the site of
   its own location, or else of the nearest location above it.
3. **Fields**: what happens when both sides have a different value, and which
   ServiceNow columns go into [custom fields](#custom-fields).
4. **Preview**: a dry run that changes nothing. It shows each record as new,
   matched, changed or skipped, with the reason, the custom-field values a new
   device gets, and what saving does to custom fields. Records that match no
   single device are listed apart under **Could not match**. When new devices
   would have no site, it says how many, with **Fix in Sites**. Schedule
   opens only once the preview is read; when it fails, **Retry** reads it
   again.
5. **Schedule**: mode, interval, missing-after days, address VRF and what to do
   with an address outside it, filled in with the connection's current values.

On a first setup the Sites step starts filled in: a location with the name or
the short name (code) of a site you may see is that site, case ignored, and
every other location that holds records becomes a new site, unless a location
above it already is one. Two buttons do the same later: **Match by name** for
the locations without a site, and **Create sites for the rest**. The counts
read only the location column of the chosen tables, up to 50,000 records per
table; **Counted in part** says when they stopped early.

**Save** stores the setup and the schedule and runs nothing: the first run
comes one interval later (never, in *Manual*), or on **Sync now**. A run
under way stops and does not start again, and a request limit that waits
longer is kept. **Save and sync now** also starts a first run at once, or
starts the stopped run again under the new setup. While new devices would have no
site, both buttons ask first: such devices wait in the review, and accepting
many at once skips them. Changing the setup later starts over the same way:
open proposals are made again, ignored ones and links stay.

### Who is right

| Rule | When both sides have a different value |
| --- | --- |
| **Keep Danbyte** (default) | Danbyte's value stays. Nothing is proposed. |
| **Use ServiceNow** | ServiceNow's value is proposed. |
| **Merge** | You choose in the review, in every mode. |

A field that is blank in Danbyte is filled under all three rules. A field that
is blank in ServiceNow never clears one in Danbyte. The fields are name, serial
number, asset tag, device type, site, primary IP and description. Text longer
than a field allows is left out, and markup is removed.

A primary IP is only recorded inside a prefix Danbyte has, and never taken from
another device.

### Custom fields

The Fields step lists the columns of the chosen tables with label, ServiceNow
type and up to three sample values. Columns the import already reads into
device fields, and password columns, are not offered. It shows the ticked
columns and the suggested ones: the instance's own columns (`u_…`, `x_…`) and
common ones such as environment, support group, owner, business unit, cost
center and used for, when the sampled records have values in them. **Show
all** lists every column, also empty ones.

| Column | Meaning |
| --- | --- |
| Tick | Bring the column over. On a first setup, the instance's own columns (`u_…`) that have values are ticked. |
| **Custom field** | An existing custom field, **New field** or **Tag**. A field with the same key or label is picked for you. |
| **Type** | For a new field: text, integer, decimal, boolean, date, URL or selection. Guessed from ServiceNow's type. For a tag: an optional prefix for the tag's name. |
| **Choices** | The choices a selection field gets, or gains. |
| **When both differ** | Keep Danbyte, Use ServiceNow or Merge, as for device fields. |

Saving the setup creates the new fields for devices, with the column named
in their description. An existing field can gain choices, and devices when it
applied only to other objects. Nothing is removed from a field, and unticking a
column leaves its field and values alone. The preview lists each field as
*New*, *Changed* or *As it is*.

| ServiceNow column | Stored as |
| --- | --- |
| Choice | Its label, as a selection. ServiceNow's labels are proposed as choices. |
| Reference | The text ServiceNow shows, such as a group's name. |
| Date or date and time | The date. |
| True/false, number, URL | The value. A URL must start with `http://` or `https://`. |

A value that does not fit the field is left out with a note on the record, such
as *Environment: Staging is no choice yet*. Values that are no choice yet are
remembered, and the Fields step proposes them the next time it is opened.

Without the rights to read `sys_dictionary` or `sys_choice`, the columns come
from sampled records: names and values, without labels or types. The step says
**Definitions not readable**, guesses the type from the samples, and you set it.

Making a field needs the right to add custom fields for the whole tenant.
Adding choices or devices to one needs the right to change it.

### Tags

A column set to **Tag** puts one tag on each record's device instead of a
value in a field. The tag's name is the prefix followed by the value: with the
prefix `Category: `, the value *Hardware* becomes the tag *Category: Hardware*.
Choice and reference columns use the text ServiceNow shows. A blank value or
`-` gives no tag. Several columns can go into tags.

- The tenant's tag of that name is used, case ignored. A missing one is made
  for the whole tenant on accept, with the default colour and a slug from the
  name. Tags of other tenants are never used, and a tag local to another site is
  skipped.
- When ServiceNow's value changes, the tag this column added before is swapped
  for the new one. Tags added by hand are never removed, also when they have
  the name the column would use. A value that turns blank leaves the tag.
- The review shows the tag as its badge, marked *New* when accepting makes it.
  The preview lists each tag column with its tags and how many records get
  each one.

Making a tag needs `add` on tags, checked when the row is accepted. Under
[site separation](../access/site-separation.md) a grant limited to some sites
cannot make a tag for the whole tenant. Without the right, the device gets the tags that
exist and the accept says which were skipped. Automatic mode makes them.
Making a tag and adding it to a device are in the change log with the cause
*ServiceNow sync*.

### How a record finds its device

In this order: the stored link, serial number, asset tag, then the exact name at
the same site. Blank and placeholder values (`N/A`, `To be filled by O.E.M.`,
`0000`) match nothing.

Anything else is an **Unclear match**: several devices fit, two records fit one
device, two new records have the same serial number or name, the name is at
another site or differs in case, or the serial number contradicts the match.
Danbyte does not guess and picks none of them; pick the device in the review.
The preview lists these under **Could not match**, and so does the run's
record.

### Types, roles and sites

| ServiceNow has no | The new device |
| --- | --- |
| Type Danbyte knows | Has no type. The model is listed under **Unmatched models**. |
| Role | Gets the role chosen for its table in the setup, or none. |
| Site | Waits in the review until someone accepts it with a site, or without one. |

A type is found by manufacturer and part number, then by model name. A
[local copy](../dcim/device-catalog.md#local-copies) of a type is never the
match: its origin is. Danbyte
never creates a type: import it from the
[device library](../dcim/model-packs.md#browse-the-library), where **Find in the
library** on an unmatched model searches for it, and the next full run proposes
it for the devices that have none. A Catalyst 9000 ordering code
(`C9300-48P-A`) without a type of its own takes its hardware's (`C9300-48P`).

Skipped: records without a name, virtual servers, and new records that are
*Retired* or *Absent* in ServiceNow.

## Hardware assets

Assets (`alm_hardware`) show what is on order or in stock for each site. They
end up in the same places as equipment entered by hand: the
[Sites overview](site-overview.md) counts them under **Arriving** and
**In stock**, and a site's [Equipment tab](../models/site.md#the-equipment-tab)
lists them.

The setup picks assets by **model category**. A category whose CI class is
one of the chosen tables is ticked on a first setup, so *Network Gear* comes
with network gear and laptops stay out. Without the right to read
`cmdb_model_category`, the categories of the first 1,000 assets are offered and
the step says **Categories not readable**. No ticked category: no assets are
read.

| Asset state | Becomes |
| --- | --- |
| **On order** | A planned device at its site, with the PO number as its order reference and the delivery date as **Expected on**. |
| **In stock** | A stock item at its site, named after its model. Its location is the Danbyte location named like its stockroom, or like a ServiceNow location below the site; else the site alone. |
| **In use** | Linked to its device. |
| Retired, missing, consumed, in maintenance, in transit, build | Reported under skipped. Nothing changes. |

An asset finds its device by the device its CI is linked to, then by serial
number, asset tag, and the CI's name at the same site, as
[a record does](#how-a-record-finds-its-device). An asset in stock may also be
a stock item with the same serial number or asset tag. A new device is named
after its CI, else its asset tag.

When the state changes later:

| From | To | Proposed |
| --- | --- | --- |
| Planned device | In stock | **Received**: the device gets *Inventory* (else *Staged*). It stays a device. |
| Planned or not installed device | In use | **Installed**: the device gets *Active*. |
| Stock item | In use, with a device found | **Out of stock**: the stock item is removed and the device stands for the asset. Only a person can accept it, in every mode. |
| Any | An earlier state | Nothing. A device is never made planned again. |
| Any | Retired, missing | Reported; the device or stock item stays. |

Blank serial numbers and asset tags are filled; while a device is planned, so
are its order reference and expected date.

A new planned device needs a device status marked
[Planned](catalogs-and-settings.md#statuses); without one the asset is skipped
with *No device status is marked Planned*. It gets the role of the CI table
its category belongs to.

An asset that disappears is reported as **Missing** like a record, after a
complete full read of the assets; unlinking it leaves the device or stock item.
A category with no assets does not hold back the devices' own missing check.

## Review

The **Review** tab lists what the last runs proposed. The filter rail on its
left narrows the list by **Change**, **Site** and **State** (*Ready*, *Needs a
choice*, *Failed*).

| Change | Accepting it |
| --- | --- |
| **New site** | Creates the site. |
| **New device** | Creates the device with status *Active* and links it. |
| **Matched** | Links the record to the device and applies what you chose. |
| **Changed** | Applies the new values. |
| **Unclear match** | Pick the device first. |
| **Missing** | Removes the link. The device stays. |

An asset's row names what it does instead: *Planned device*, *Stock*,
*Received*, *Installed* or *Out of stock*, with one line that says why.

Open a row to see it side by side: one line per field that differs, with
Danbyte's value selected. Choose per field, or use **All from Danbyte** and
**All from ServiceNow**. **Accept** applies everything together, as one
change-log entry.

- Keeping Danbyte's value is remembered. The field comes back only when
  ServiceNow's value changes. **Ignore** works the same way.
- If the device or the record changed while the row was open, nothing is
  applied and the new values are shown.
- To use a third value, edit the device.

Tick rows to accept or ignore many at once. Rows that still need a choice, and
new devices without a site, are skipped and counted.

More than ten changes are accepted in a
[background run](import-export.md#large-files): close the page and it goes on.
Where the button was, the page counts along, "Accepting 312 of 796…", also after a
reload and for everybody else who sees the review list. Open it for the details.
Whoever started it, or a tenant administrator, can **Stop** it; what was accepted
stays. At the end the page, and the bell of whoever started it, say how many were
accepted, need a choice or failed. **Show** lists only what was not accepted,
also when a later run has compared it again.

A connection has one accept at a time. A run that is due or asked for meanwhile
starts when the accept is through, and an accept started during a run waits for
that run to end.

## Modes

| Mode | What happens |
| --- | --- |
| **Review** | Runs on the interval. Everything waits in the review. |
| **Automatic** | As above, but new sites and new, matched and changed records are accepted by themselves. |
| **Manual** | Runs only with **Sync now**. Everything waits in the review. |

Automatic never applies a first run, a Merge choice, an unclear match, a missing
record, a new device without a site, or an asset taken out of stock.

A normal run reads only records that changed. Once a night, after 02:00 server
time, and with **Sync now**, everything is read. The runs use the existing
[external sync](external-sync.md) timer, and one connection never has two runs
at a time.

### Records that disappear

Danbyte never deletes a device. A linked record is reported as **Missing** when
full runs have not met it for the number of days in **Missing after days**. Only a
complete full run counts. One where ServiceNow hid rows, failed, ran out of time
or returned an empty table reports nothing. Such a connection shows the number
under **Hidden by ServiceNow**.

## Runs

Every run leaves a short record on the connection's **Runs** tab, and the
newest is the **Last run** row of the Overview's setup list:

| Column | Meaning |
| --- | --- |
| **State** | *OK*, *Failed* (with the error), *Stopped* (the setup changed, or the connection or integration was turned off) or *Running*. |
| **Read** | *Full*, or *Changes* for a run that read only changed records. |
| **Created**, **Updated** | Devices made, and records applied to devices, by Automatic mode. |
| **Skipped**, **In review** | Records skipped, and proposals open when the run ended. |
| **Made** | Sites and tags the run made, and custom fields the setup before it made. |
| **Could not match** | The records it could not match, with the reason. |

The newest 200 runs per connection are kept. A run's record is a log, not an
edit, so it is not in the change log. The names of records it could not match
are shown to those who may see the review list.

## On the device

A linked device has a **ServiceNow** line with a link to the record and the time
of the last sync. The connection's **Linked** tab lists them all; **Unlink**
removes the link and leaves both sides alone.

Changes from a run or an accept carry the cause *ServiceNow sync* in the change
log.

## Permissions

The object type is **ServiceNow connections** (`servicenowconnection`). `view`
shows the connection and the last test result. **Test connection** and
**Columns** use the stored login and need `change`. **Setup script** needs `add`
or `change`. A grant limited to some sites reads connections but never changes
or uses them, and gets no script.

| Object type | `view` | `change` | `delete` |
| --- | --- | --- | --- |
| **ServiceNow connections** | The connection and its unmatched models | Setup, preview, **Sync now** | Remove it |
| **ServiceNow changes** | The review list | Accept, ignore, pick a device | |
| **ServiceNow links** | The links and the device page's line | | Unlink |

Accepting also needs the right to add or change what it writes, such as the
device, site, IP address, tag or stock item, checked at that moment. Taking an
asset out of stock needs the right to delete the stock item. Someone limited to some
sites sees and accepts only what belongs to those sites.

## Errors

| Message | What to check |
| --- | --- |
| ServiceNow refused the client ID or client secret | Step 4; the secret may have been replaced. |
| ServiceNow does not allow client credentials | The system property in step 3. |
| The sign-in worked, but the Table API answered 401 | Step 5. |
| *holds a value Danbyte can't store, so it was left out* | One record, named under Skipped. The rest of the run is done. Correct the value in ServiceNow and sync again. |
| ServiceNow answered with a web page instead of data | A sleeping developer instance: sign in to wake it. |
| ServiceNow answered with a redirect | The address. Redirects are never followed. |
| ServiceNow's request limit is reached | Wait; the message gives the time when ServiceNow does. |
| ServiceNow did not answer in time | One request may take 20 seconds, a whole test 45. |

The [outbound guard](external-sync.md#internal-hosts-and-the-outbound-allowlist)
applies. ServiceNow's cloud has public addresses, so it needs no allow-list
entry.

## API

`/api/servicenow-connections/` with the usual list, create, change and delete.

- `POST /api/servicenow-connections/<id>/test/` answers 200 also when the test
  failed: `ok`, `status` (`ok`, `partial`, `failed`), `error` and `tables`.
- `GET /api/servicenow-connections/<id>/columns/?table=cmdb_ci_netgear` takes
  any table starting with `cmdb_`, `alm_`, `cmn_`, `core_`, `u_` or `x_`. When
  ServiceNow fails it answers 502 with `detail`, `code` and `retry_after`.
- `GET /api/servicenow-connections/setup-script/?user=danbyte.sync` returns
  `user`, `setup` and `undo`. The name takes up to 40 letters, digits, dots,
  dashes and underscores.
- `sync_mode` is `review`, `auto` or `manual`. `poll_interval_minutes`,
  `grace_days`, `vrf_id` and `vrf_mode` are the other sync settings.
- `GET` and `PUT /api/servicenow-connections/<id>/setup/`: `tables`,
  `assets`, `locations`, `rules` (`danbyte`, `servicenow` or `merge` per
  field) and `columns`. `PUT` replaces all of it and starts a run. An `assets`
  entry is a model category: `sys_id`, `name` and `ci_class`. `PUT` also
  takes `sync` (default `true`; `false` stores without starting a run, and the
  timer waits one interval) and `schedule`, an object of the sync settings
  above, stored in the same request. The answer's `queued` says whether a run
  was started.
- The list and a single connection carry `open_review`: the open review rows
  the reader may see, or `null` without the right to see the review.
- `GET …/<id>/asset-categories/?table=cmdb_ci_netgear&table=…` lists the model
  categories with `suggested` for those of the given tables, and `readable`.
- A `columns` entry has `column`, `label`, `rule`, `choices` (labels), and
  either `custom_field` (an id) or `create` (`key`, `label`, `type`). A tag
  column has `tag: true` and an optional `prefix` (up to 40 characters)
  instead.
- `GET …/<id>/fields/?table=cmdb_ci_netgear&table=…` lists the columns of the
  chosen tables with `guess`, `key`, `match`, `choices` and `suggested`, and
  the custom fields they can go into. It needs `change`.
- `GET …/<id>/locations/?table=cmdb_ci_netgear&table=…` lists the locations
  with `match` (a site the reader may see), `match_by` (`name` or `code`) and,
  when tables are given, `records`; `counted` and `counts_complete` say
  whether and how fully they were counted.
- `POST …/<id>/preview/` takes the same body as `setup`. It adds
  `custom_fields`, with `tags` on a tag column, `new_choices`,
  `may_add_tags` and `no_site`, the new records that would have no site.
- `POST …/<id>/sync/` and `GET …/<id>/models/`.
- `GET …/<id>/runs/` lists the newest runs: `started_at`, `finished_at`,
  `state`, `full`, `counts` (`created`, `updated`, `skipped`, `waiting`),
  `made` (`sites`, `custom_fields`, `tags`, each `id` and `name`),
  `unmatched` and `unmatched_count`, and `error`. A connection has
  `last_run`.
- `GET /api/servicenow-changes/`, with the filters `connection`, `device`,
  `kind`, `search` and `ignored`. An asset's row has `table` `alm_hardware`
  and `asset`: `action` (`plan`, `stock`, `link`, `receive`, `install`,
  `fill` or `unstock`), `label`, `summary`, `status`, `from`, `fills`, `item`
  and `location`. A preview row has `asset` with `action`, `label` and
  `summary`.
- `POST /api/servicenow-changes/<id>/accept/` takes the `version` that was shown
  and `choices` (`danbyte` or `servicenow` per field). For a new device it also
  takes `site_id`, `role_id` and `device_type_id`. It answers 409 with the
  current `change` when a side moved.
- `POST /api/servicenow-changes/<id>/pick/` takes a `device_id`.
- `POST /api/servicenow-changes/accept-selected/`, `ignore-selected/` and
  `restore-selected/` take up to 100 `ids`. `accept-selected/` with
  `"background": true` takes up to 10,000 of one connection: more than 10 start
  a background run (`202` with `run`), or answer `409` when one is going on.
- `GET /api/servicenow-connections/<id>/accepting/` answers the accept going on,
  else the last one, as `run`. `?ids=1` adds the changes it has not come to,
  `?left=<run id>` the changes that run could not accept, for a week.
- `/api/servicenow-links/`: list, read and delete, with the filters
  `connection`, `device` and `search`.

ServiceNow is a trademark of ServiceNow, Inc. Danbyte is not affiliated with or
endorsed by ServiceNow, Inc.
