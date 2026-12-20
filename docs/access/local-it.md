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

Groups are deployment-wide, so this takes a deployment administrator who may
add groups, the same as making a group by hand. A tenant's own administrator
does not get the step, the button or the tick box.

## What is made

| Group | Gets |
|---|---|
| `<Site> IT`, one per site | The [site editor role](../features/permissions.md#site-roles-local-it-in-one-click) for that site. **Local IT can see: All sites** reads the whole tenant; **Only their own** is the strict variant of the role, which also sees objects that belong to no site. |
| `Head office`, optional | The site editor role at every site of this tenant, also sites added later: it sends and receives [deliveries](../features/deliveries.md) anywhere. Users, groups, permissions and the site records stay with administrators. Its members start on the [Sites dashboard](../features/dashboard.md). |

They are ordinary groups: rename them, change their permissions or delete them
under **Groups** and **Permissions**. Nobody is added to a group. Add people on
the **Users** page, or map a directory group under LDAP or single sign-on.
Until every group made here has somebody in it, **Getting started** lists *Add
people to your site groups*.

### Names

Group names are unique across the deployment. When `North IT` is taken, by
another tenant's site or by a group somebody made, the new group is called
`North IT (<tenant>)`, then `North IT (<tenant>) 2`. The group that has the
name is not touched.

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
| `POST` | `sites` (ids, or `"all"`), `see` (`all`, the default, or `own`), `head_office` (bool), `preview` (bool: change nothing), `remember` (bool, default true: new sites get a group by default), `mode` (`local`, the default, or `one`: make nothing and forget the choice), `new_site` (a name, with `preview` only) | `{preview, groups: [{action, kind, site, group_id, name, sees, edits, notes}], changes}`. `action` is `create` or `reuse`; `changes` is what happens to new sites. `400` with a message per field, `403` without the rights, `409` when a group changed at the same moment. Nothing is saved then. |
