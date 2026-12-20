---
icon: lucide/building-2
---

# ServiceNow

Danbyte connects to a ServiceNow instance, tests what it may read and lists
the columns of the inventory tables.

!!! note "What works today"
    In 0.22 phase 1 Danbyte **only connects and lists**. Nothing is imported:
    no device, site, custom field or other object is created or changed, and
    nothing runs on a schedule.

Danbyte only reads. The client has no call that writes to ServiceNow; its one
`POST` asks for an access token.

## Setting up ServiceNow

Press **Setup script** in the *Add connection* dialog, or on a connection's
page, and paste the script into ServiceNow. It does steps 2 and 3 below, and
opens three tables that `cmdb_read` leaves closed. Step 4 stays manual.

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
| Read rules | `core_company`, `sys_dictionary` and `sys_db_object`, each also with `.*` for the fields. |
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
of every record. Without the other two, columns have no types.

### Undoing it

The **Undo** tab has a script that removes what the setup script made, also
elevated to `security_admin`. The setup script keeps that record in the
description of the role `danbyte_read`, so don't edit it.

- A user, role or property from before stays. A property that was `false` is
  set back. A name or identity type filled in on an existing user stays.
- Turning the property off also stops other integrations that came to rely on
  client credentials.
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

1. Turn on **ServiceNow** under **Settings → Integrations**. It is off by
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

Leave the login blank on an edit to keep the stored one. Changing the instance
address or the sign-in asks for the secret again, so a stored secret is never
sent to a new address.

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
| Choice lists | `sys_choice` |

| Access | Meaning |
| --- | --- |
| **Readable** | With the number of rows ServiceNow counts. |
| **Partly readable** | ServiceNow held back some of the first 100 rows it counted. |
| **Not allowed** | Refused, or the table has rows but none were returned. |
| **Not found** | The instance has no such table. |

The last three tables are optional: without them the column list has no types.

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

## Permissions

The object type is **ServiceNow connections** (`servicenowconnection`). `view`
shows the connection and the last test result. **Test connection** and
**Columns** use the stored login and need `change`. **Setup script** needs `add`
or `change`. A grant limited to some sites reads connections but never changes
or uses them, and gets no script.

## Errors

| Message | What to check |
| --- | --- |
| ServiceNow refused the client ID or client secret | Step 4; the secret may have been replaced. |
| ServiceNow does not allow client credentials | The system property in step 3. |
| The sign-in worked, but the Table API answered 401 | Step 5. |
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
- `sync_mode` (`review`, `auto`, `manual`; default `review`) is stored for the
  later sync and has no effect yet.

ServiceNow is a trademark of ServiceNow, Inc. Danbyte is not affiliated with or
endorsed by ServiceNow, Inc.
