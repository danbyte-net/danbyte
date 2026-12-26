---
icon: lucide/sliders-horizontal
---

# Settings of tenants: how it works

How a value is found when it can be set for the installation, a tenant, a site and a user. For users, see [Settings and preferences](../features/preferences.md) and [Settings in Danbyte](../reference/app-settings.md).

## The rows {#the-model}

| Model in `core/models.py` | For | |
|---|---|---|
| `DeploymentSettings` | The installation, one row | All defaults, and what only the installation can have, such as updates |
| `TenantSettings` | A tenant | A switch `override_*` for each group, and its values. Also what has no default above it |
| `SiteSettings` | A site | Only mail |
| `UserProfile.prefs` | A user | Date, time zone, tables and so on |

With `override_*` off, or without a row, the value above counts. The fields have the same names on both models, so code that takes one takes the other.

`core/effective_settings.py` finds the row or value that counts: `effective_email(tenant, site)`, `effective_datetime(tenant)`, `effective_separation(tenant)` and others. **Ask it, never a model.** Then a tenant's own value can be added later without touching the readers. `port_count_virtual(tenant)` is an example: it has no tenant's value yet, but all who need it give the tenant.

Site separation is read once for each request and kept with the permissions. Saving either row empties that.

## Date and time {#date-and-time}

The order is user, tenant, installation. For the time zone, the one of the browser comes after the user's. The app sends it as `X-Danbyte-Timezone` with `/api/me/`, and the last one is kept for mails and exports. `one_timezone` on the tenant or the installation leaves it out.

`/api/me/` has the result in `datetime`, and that is the only place where the app reads it. Use `TimeCell`, `useDateFormat()` or `formatCustom()`, never `toLocaleString()`: that would show the zone of the browser, on one page only. `frontend/src/lib/-raw-dates.test.ts` finds those.

A time that somebody acts on goes through `formatSpan()`, which names the zone when it isn't the one of the computer. `effective_datetime_values(tenant)` never asks a user and is for reports and messages.

## Lines of a topology card {#card-lines}

They have two more levels. The first that is set counts:

1. the device, `Device.topology_card`,
2. the saved view, `state.filters.diagram.fields`,
3. the device role, in `role_overrides`,
4. the tenant's or the installation's list,
5. the default: monitoring, IP, loopback, serial number.

`null` asks the next level. `[]` means only the name. An unknown key is refused when writing and dropped when reading, and a list that loses all its keys asks the next level. So what was read can always be written back. A tenant's own setting replaces both lists of the installation.

## Mail {#what-emails-use-which-relay}

An administrator of a tenant runs its mail server and can read what passes. So codes, invites and reset links only go through it when the account works in that tenant **alone** and isn't an administrator of the installation (`login_api.mail_tenant_for`). Otherwise that administrator could take over the account.

If the installation has no mail server that delivers, they do go through the tenant's. An installation that only set up a tenant's mail would otherwise send none.

A site's server is only for messages about one object of that site. A summary has several sites in it, and at sign-in no site is known.

## LDAP of a tenant {#per-tenant-ldap-the-interesting-part}

Somebody signs in before a tenant is chosen. `ldap_directory_chain(username)` finds where to look:

1. `user@corp.com`, when a tenant has that login domain: only that tenant's directory. A domain can belong to one tenant only.
2. Else the installation's directory, then those of the tenants by name. Then local accounts.

### Rules in `auth_api/ldap.py` {#security-invariants-auth_apildappy}

- `UserProfile.ldap_source_tenant` says which directory an account is from.
- A tenant's directory can only sign in an account that it made or that doesn't exist. This is checked before the directory is asked. Otherwise, whoever runs it could be anybody.
- A new account whose name exists elsewhere is refused and logged. Login domains avoid that.
- It only gives its own tenant.
- A mapping of a tenant can only lead to a group whose permissions all stay in that tenant. That is checked again at each sign-in, because a group can be given more later.

## Two kinds of administrator {#two-admin-tiers}

| | Test | For |
|---|---|---|
| Of a tenant | `can_manage_admin(user, tenant)` | `/api/tenant-settings/` |
| Of the installation | `can_manage_deployment(user)`: superuser, or *change* on users without a limit to tenants | `/api/deployment/`, `/api/system/`, sign-in providers |

`/api/me/` has both. `lib/settings-catalog.json` says for each card who may see it. Restarting services and migrating plugins need a superuser.

An administrator of a site is somebody with *change* on `sitesettings` for it, or a site editor, when `allow_site_settings` is on. That right alone doesn't make somebody an editor of the site's equipment.

## Name, icon and logo {#branding}

They are in the answer of `/api/me/` also before signing in, for the sign-in page. Only pictures that Pillow can read are taken, and no SVG, since that can have a script in it. The cover of reports is in the database and not under `/media/`, because that is served without a session.

## Sessions {#sessions}

The time without use is kept by moving the end of the session. It is written only when it has moved by a minute, or a page with many calls would write as many times. So a session can end a minute early.

**Sign everyone out** deletes all rows of `django_session`. API tokens stay.

## Plugins {#plugins-service-control}

`plugins.PluginConfig` has a row for each tenant and plugin. The one without a tenant is the default. `plugins.resolve.plugin_enabled()` asks the tenant, then the default, then the plugin.

## Calls {#api-summary}

| Call | |
|---|---|
| `GET`, `PUT /api/tenant-settings/` | The tenant's values, with `deployment_defaults` |
| `POST /api/tenant-settings/email/test/` | Sends a test through the server that counts |
| `GET`, `PUT /api/tenant-settings/ldap/`, and `test/`, `test-login/`, `groups/` under it | A tenant's directory |
| `GET /api/deployment/own-values/` | Which tenants have values of their own |
| `GET /api/topology-card/`, `PUT /api/tenant-settings/topology-card/`, `PUT /api/deployment/topology-card/` | Lines of the cards |
| `POST`, `DELETE /api/tenant-settings/report-cover/` | The picture on reports |
| `POST /api/deployment/end-all-sessions/` | Signs everybody out |
