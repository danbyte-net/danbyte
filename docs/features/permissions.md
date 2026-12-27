---
icon: lucide/shield
---

# Permissions

Permissions decide who can see and change what. A person can do what you give to them or to one of their groups, and nothing else.

| To | See |
|---|---|
| Let people sign in, and handle passwords and two-factor | [Users and sign-in](sign-in.md) |
| Use your company's sign-in | [Single sign-on](sso.md), [LDAP](sign-in.md#company-directory-ldap-active-directory) |
| Give each site its own IT staff | [Local IT per site](../access/local-it.md), [Site separation](../access/site-separation.md) |
| Use the API | [Users and permissions API](../reference/api/access.md) |

You need *change* on users to open **Admin → Access**. Whoever has that is an administrator.

## Start with the three groups {#built-in-roles}

| Group | What its members can do |
|---|---|
| **Administrator** | Everything, also users and permissions |
| **Operator** | See, add and change everything except users, groups and permissions. Not delete |
| **Read-only** | See everything except users, groups and permissions, and [reported problems](../architecture/problems.md#access) |

Put people in a group under **Admin → Access → Users**. None of the three can read a stored password, open a terminal on a device or read a device's configuration. Give those by a permission of your own.

A **superuser** can do everything without any permission. Have one or two, and use the group *Administrator* for the rest.

## Make a permission {#permissions}

1. Open **Admin → Access → Permissions** and press **Add permission**.
2. Give it a name that says what it does, such as *Edit production prefixes*.
3. Pick the kinds of object, or **All object types**.
4. Tick what is allowed: view, add, change, delete, and more for some kinds (see [below](#more-than-view-and-change)).
5. Limit it if you want:

    | Limit | What it does |
    |---|---|
    | Tenants | Only in these. It also **opens** the tenant for the people who get it |
    | Sites | Only what is at these sites. What has no site can then be seen but not changed |
    | Row constraints | Only rows that match, such as prefixes with a certain status |

6. Give it to groups or users, and save.

**All object types** leaves out users, groups and permissions. Tick those three yourself to make somebody an administrator. They can't be limited to sites or rows.

To see what somebody can do, open the user. A line at the top says it in words.

### More than view and change {#more-than-view-and-change}

| Permission | On | Allows |
|---|---|---|
| **connect** | Devices, virtual machines | Open a [terminal or a launcher](device-access.md) |
| **use** | Shared logins | Sign in with one without reading it |
| **reveal** | Logins, wireless networks, IPsec profiles | Read the password or key |
| **view config** | Devices, virtual machines | Read [configurations](oxidized.md#who-can-read-a-config) |
| **scan** | Discovery profiles | Run a [discovery](discovery-safety.md#permissions) |
| **deploy** | Blueprints | [Deploy one](blueprints.md#permissions) |
| **subscribe** | Notification channels | Join and leave channels |
| **set default** | Topology views | Choose the view everybody opens |
| **view credits**, **view cost** | SLAs, support contracts | See the money |
| **merge** | Change sets | [Put the changes live](change-sets.md#permissions) |
| **approve**, **approve business** | Change sets | [Approve](change-sets/approval.md#permissions) them |
| **grant superuser** | Users | Make somebody a superuser, or take it away. Only without a limit to tenants. [Who can give it](#grant-superuser) |

*Change* never includes them, so give each one yourself. Administrators have **deploy**, the money and those on change sets from the start. Operators have **merge**.

**Compliance triage** is a kind of its own. Changing a rule and [accepting a violation](compliance.md#triage-acknowledge-and-snooze) can be given to different people.

### Who can make superusers {#grant-superuser}

Only a superuser, or somebody who has **grant superuser**, can give that right to others. For everybody else, administrators too, Danbyte refuses to:

- tick **grant superuser** on a permission,
- add people or groups to a permission that has it, turn it on, or remove its limit to tenants,
- put somebody in a group that has it, or [map](sign-in.md#company-directory-ldap-active-directory) a company group to it,
- change the password, name, mail address or sign-in of a user who has it.

An administrator can still take somebody out, and do everything else with users, groups and permissions.

No built-in group has **grant superuser**.

## People of one site {#site-roles-local-it-in-one-click}

Press **Site role** under **Permissions** and pick the sites and the people.

![The Site role dialog: the role, the sites, and the users and groups who get it](../assets/admin/permission.png){ width="560" }

| Role | Can do |
|---|---|
| **Site editor** | Add, change and delete everything at the sites, and see everything else. Tick **Can only see their own sites** to hide the rest |
| **Site viewer** | See the sites, and nothing else |

Both can use the device types, roles, statuses and other catalogs, but not change them. Neither can rename or delete a site.

- A site's own page has the same under **Access**, with **Assign people**.
- A new user can get it at once: tick **Site-scoped access** on the form.
- **Sites → Set up local IT** makes a group for every site. See [Local IT per site](../access/local-it.md).
- With **Site administrators can give others read access to their site** on, under [**Settings → Sites & people**](../reference/app-settings.md#people), a site editor can invite viewers to that site.

A cable belongs to a site when both its ends do.

## Which tenants somebody reaches {#which-tenants}

- those on the user's page,
- those named on a permission that is turned on and given to the user or a group,
- all of them, for a superuser.

## Many at once {#many-at-once}

Tick rows in a list. Users can be activated, deactivated and deleted, permissions enabled, disabled and deleted, and groups deleted. Danbyte first shows what will happen.

Some can't be deleted: your own account, the last superuser, the three groups, and the permission that makes you an administrator.

When a site or tenant is deleted, a permission that was only for it is deleted too. It never becomes one for everything.

## Good to know

- All changes to users, groups and permissions are in the [change log](change-log.md#access).
- A group can have a **Starting dashboard**, which its members open first. It gives them no rights. See [what opens first](dashboard.md#what-opens-first).

How it works inside: [Users and permissions: how it works](../architecture/access.md).
