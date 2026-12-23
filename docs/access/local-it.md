# Local IT per site

Many organisations have IT staff at each site who run that site and nothing
else. Danbyte makes a group per site for them in one go. You then add the
people.

## Where to set it up

- **First-time setup**, the step *Who manages your sites?*
  ([First-time setup](../features/onboarding.md)). It covers every site.
- **Sites → Set up local IT**. It starts with the rows you selected, or every
  site, and you can tick others.
- **Sites → Add Site → Create a local IT group**, for the new site. It is
  ticked by default only in a tenant that chose local IT.

All three list what will be made before anything is saved. It is all or
nothing, and the choice, each group and its starting dashboard are in the
[change log](../features/change-log.md).

Groups are for all tenants, so this takes an administrator who may
add groups, the same as making a group by hand. A tenant's own administrator
does not get the step, the button or the tick box.

## What is made

| Group | Gets |
|---|---|
| `<Site> IT`, one per site | The [site editor role](../features/permissions.md#site-roles-local-it-in-one-click) for that site. **Local IT can see: All sites** reads the whole tenant; **Only their own** is the strict variant of the role, which also sees objects that belong to no site. |
| `Head office`, optional | The site editor role at every site of this tenant, also sites added later: it sends and receives [deliveries](../features/deliveries.md) anywhere. Users, groups, permissions and the site records stay with administrators. Its members start on the [Sites dashboard](../features/dashboard.md). |

They are ordinary groups: rename them, change their permissions or delete them
under **Groups** and **Permissions**. Nobody is added to a group. Add people on
the **Users** page, or let a directory or SSO group fill them ([From AD or
SSO](#from-ad-or-sso)).
Until every group made here has somebody in it, **Getting started** lists *Add
people to your site groups*.

### Names

Group names are unique across the deployment. When `North IT` is taken, by
another tenant's site or by a group somebody made, the new group is called
`North IT (<tenant>)`, then `North IT (<tenant>) 2`. The group that has the
name is not touched.

## From AD or SSO {#from-ad-or-sso}

A site group can take its members from a group in your directory (LDAP /
Active Directory) or a group your SSO provider asserts, for example
`CN=AD-Site-North-IT,OU=Groups,DC=example,DC=com` → `North IT`.

- **Map it** on the site's **Access** tab under **Directory groups**: **Add
  mapping**, pick the source, the site's group or Head office, and type the DN
  or the SSO group value. **Set up local IT** and the setup step also take a
  directory group per row, made in the same save. Under [**Settings → Sign-in**](../reference/app-settings.md#sign-in)
  these are ordinary [group mappings](../features/permissions.md#company-directory-ldap-active-directory).
- **How it syncs.** At every sign-in the person's Danbyte groups are replaced
  by the groups their directory or SSO groups map to. In the North and South
  groups, they edit both sites; in the Head office group, every site. Out of a
  directory group, they lose the site group at their next sign-in.
- **Fail closed.** Only mapped groups grant anything. A directory group that
  is missing, renamed, or not in the sign-in grants nothing, and an SSO sign-in
  without a groups claim leaves the person in no site group. A tenant's own
  directory or SSO provider only fills groups whose permissions all stay in
  that tenant: one given a wider permission later is skipped at sign-in, and
  another tenant's directory or provider never fills this tenant's groups.

The sources offered are the ones you may manage on their settings page: the
deployment directory and SSO providers take an administrator, the
tenant's own directory its administrator. A source that is not set up is not
shown. A DN or group value maps to one group per source. Mappings that grant
superuser stay on the settings page.

## Running it again

Danbyte remembers which group it made for which site, whatever the group is
called now. A site that has its group keeps it exactly as it is, and only the
missing ones are made. The list shows what a kept group can do today, also when
that differs from what you picked. To change it, edit its permissions, or delete
the group and run it again.

A group you made by hand, also with a site role, is not recognised as a site's
group. The site gets one of its own.

## Site separation is not changed

[Enhanced site separation](site-separation.md) is not needed for this and is
left as it is. The permissions themselves keep a group to its site, so nobody
else in the tenant gains or loses anything. When separation is already on, the
new groups also edit their site's local catalog entries.

## Whose names they see

Local IT sees the names of everyone in the tenant, unless you limit it to
[people who share a site](site-separation.md#names-of-colleagues) with them.

## When a site changes

- **Renamed**: the group keeps its access and its name. Rename the group under
  **Groups** if you want them to match.
- **Deleted**: the permission to edit the site is deleted with it. The group
  and its members stay; a group that could see all sites still can. A new site
  with the old name gets a group of its own.

## One IT team {#one-it-team}

*One IT team* is the default in first-time setup and makes nothing: the built-in
Administrator, Operator and Read-only groups cover it. In a tenant that chose
local IT, picking it stops new sites from getting a group by default. Existing
groups stay.

## API

`/api/rbac/site-access/`, deployment administrators who may add groups.

| Request | Body | Answer |
|---|---|---|
| `GET` | - | `{see, head_office, sites: [{id, name, group}]}`. `see` is `all` or `own` in a tenant that chose local IT, else null. |
| `POST` | `sites` (ids, or `"all"`), `see` (`all`, the default, or `own`), `head_office` (bool), `preview` (bool: change nothing), `remember` (bool, default true: new sites get a group by default), `mode` (`local`, the default, or `one`: make nothing and forget the choice), `new_site` (a name, with `preview` only), `directory` (`{source, groups: {<site id> or head_office: DN or value}}`, optional) | `{preview, groups: [{action, kind, site, group_id, name, sees, edits, notes, directory}], changes}`. `action` is `create` or `reuse`; `directory` is `{value, action, taken_by}` with `create`, `reuse` or `taken` (mapped to another group); `changes` is what happens to new sites. `400` with a message per field, also when a directory group is taken, `403` without the rights, `409` when a group changed at the same moment. Nothing is saved then. |

`/api/rbac/site-access/directory/`, for the sources the caller may manage:

| Request | Body | Answer |
|---|---|---|
| `GET` | `?site=<id>` (optional: that site's group and Head office) | `{sources: [{id, kind, name}], groups: [{id, name, kind, site, mappings: [{id, source, source_name, value}]}]}`. A source id is `ldap`, `tenant_ldap` or `sso:<provider id>`. Empty for someone who may manage none. |
| `POST` | `source`, `group_id` (a site group of this tenant), `value` (a full DN for LDAP) | The mapping, `201`. `400` with a message per field. |
| `DELETE` | `directory/<mapping id>/` | `204`, or `404` for a mapping that is not here. |
