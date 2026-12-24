---
icon: lucide/building-2
---

# ServiceNow

Danbyte reads devices and sites from your ServiceNow CMDB, and shows what it found for you to accept. It never changes anything in ServiceNow.

## Before you begin: ServiceNow {#setting-up-servicenow}

Danbyte needs a user in ServiceNow and an OAuth application. A script does most of it.
{ #the-setup-script }

1. In Danbyte, turn on ServiceNow under [**Settings → Integrations → Integrations**](../reference/app-settings.md#integrations). Open **Integrations → ServiceNow**, press **Add connection**, then **Setup script**, and copy it.
2. In ServiceNow, open your user menu, choose **Elevate role** and take `security_admin`.
3. Open **System Definition → Scripts - Background**, paste the script and run it in the scope *global*. The last line must be `DONE`.
4. Open **System OAuth → Application Registry → New → New Inbound Integration Experience → New integration → Client credentials grant**.
5. Give it the name `Danbyte`, the same provider name, the user `danbyte.sync` as the application user, and the scope `useraccount`.
6. Copy the client ID and the client secret.

!!! warning "Run the script outside working hours"
    It turns on a sign-in setting, and that empties ServiceNow's caches. On a small instance it took 17 seconds.

![ServiceNow's form for the OAuth application: name, provider name, application user and scope](../assets/servicenow/oauth-application.webp)

The script makes a user with the role `cmdb_read` and a role `danbyte_read` for four tables that it can't read otherwise. It has no password in it, and can be run again. `LEFT OUT` in its answer means that opening a table could have locked others out, so it did nothing there. Your ServiceNow administrator must then decide.

To take it back, use the **Undo** tab. To do it by hand, see [Without the script](servicenow/setup.md).
{ #undoing-it }

## Connect it {#connecting}

1. In Danbyte, fill in the name of the instance, such as `dev12345`, the client ID and the secret.
2. Save. Danbyte tests the connection by itself.
3. Press **Set up import** and go through the five steps.

![The form for a connection, with the button Setup script](../assets/servicenow/add-connection.webp){ width="560" }

The test lists each table. **Partial access** means that one the import needs can't be read: check the user's roles. *Import works* with a table missing is fine. Without *Companies* you get no manufacturers.
{ #test-connection }

## Set up the import {#importing-devices-and-sites}

| Step | What you choose |
|---|---|
| **Equipment** | Network gear, servers, other tables, and [what is ordered or in stock](servicenow/fields.md#hardware-assets) |
| **Sites** | Which location is which site. A location with the name of a site is matched. The rest become new sites |
| **Fields** | Who is right when both have a value, and which columns go in [custom fields or tags](servicenow/fields.md) |
| **Preview** | What would happen. Nothing is changed yet |
| **Schedule** | The mode, how often, and when something counts as gone |

**Save and sync now** starts it. **Save** waits for the next time, one hour unless you change it.

### Who is right {#who-is-right}

| Rule | When the values differ |
|---|---|
| **Keep Danbyte** | Yours stays. The default |
| **Use ServiceNow** | ServiceNow's is suggested |
| **Merge** | You choose each time |

An empty field in Danbyte is always filled, and an empty one in ServiceNow never empties yours.

### Modes {#modes}

- **Review:** everything waits for you.
- **Automatic:** clear changes are accepted by themselves. The first run, unclear matches, devices without a site and what is gone still wait.
- **Manual:** only when you press **Sync now**.

## Review {#review}

| Row | What accepting does |
|---|---|
| **New site**, **New device** | Adds it |
| **Matched** | Links it to the device you have |
| **Changed** | Takes the new values |
| **Unclear match** | Pick the device first |
| **Missing** | Removes the link. The device stays |

Open a row to see both sides and choose for each field. **Ignore** hides it until ServiceNow's value changes. Tick rows to accept many. More than ten go on in the background, also when you close the page, and **Stop** ends it.

A record finds its device by serial number, then asset tag, then by the exact name at the same site. If two fit, or something contradicts, it is an unclear match. Danbyte doesn't guess.
{ #how-a-record-finds-its-device }

A model that Danbyte doesn't have is under **Unmatched models**. **Find in the library** looks for it in the [device library](../dcim/model-packs.md). The device is added without a type until then.
{ #types-roles-and-sites }

## When something is gone {#records-that-disappear}

Danbyte never deletes a device. After 7 days without it in complete runs, it is listed as **Missing**. If ServiceNow hides rows from the user, nothing is reported, and the connection says **Hidden by ServiceNow**.

## If it doesn't work {#errors}

| You see | Do this |
|---|---|
| ServiceNow refused the client ID or client secret | Check both. The secret may be a new one |
| ServiceNow does not allow client credentials | Run the script, or [set the property](servicenow/setup.md) |
| The sign-in worked, but the Table API answered 401 | In ServiceNow, check **System Web Services → API Access Policies** and the user's roles |
| A web page instead of data | A developer instance is asleep. Sign in to it |
| ServiceNow's request limit is reached | Wait. It goes on by itself |
| Something was skipped | The **Runs** tab has the reason for each |

## Permissions

| To | You need |
|---|---|
| See, set up and sync a connection | *view* and *change* on ServiceNow connections, not limited to sites |
| Get the script | *add* or *change* on them |
| Accept | *change* on ServiceNow changes, and the right to what it writes, such as devices |
| Unlink a device | *delete* on ServiceNow links |

The calls are on [Integrations API](../reference/api/integrations.md#servicenow). How it works inside: [Integrations: how it works](../architecture/integrations.md#servicenow).

ServiceNow is a trademark of ServiceNow, Inc. Danbyte is not affiliated with or endorsed by ServiceNow, Inc.
