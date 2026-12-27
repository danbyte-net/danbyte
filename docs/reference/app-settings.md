---
icon: lucide/settings
---

# Settings in Danbyte

Every setting you change in Danbyte itself, in the order of the menu. What is set
on the server, in `.env`, is under [Settings on the server](settings.md).

**Settings** and **Preferences** are in the user menu. You see only the pages and
cards you may change. The search above the pages finds a setting by its name.

Each card below says three things:

- **Where it is:** page → tab → card, as on the screen.
- **Level:** whom it is for. With *all tenants, tenant* the value for all tenants is
  the default, and a tenant can turn on **Own settings**. See
  [Levels](../features/preferences.md#levels).
- **Who** may change it. An *administrator of all tenants* may manage users in every
  tenant; an *administrator of the tenant* only in that one. See
  [Permissions](../features/permissions.md).

## General {#general}

`/settings/general`

### Identity {#general-identity}

**Settings → General → Identity**  
Level: all tenants. Who: administrators of all tenants.

How this installation is called and looks.

| Setting | What it does | Default |
|---|---|---|
| **Name** | Shown in the sidebar, the browser tab and on the sign-in page. | Danbyte |
| **Browser tab icon** | A small square PNG or ICO, at most 1 MB. | The Danbyte icon |
| **Logo on the sign-in page** | A wide PNG, at most 2 MB. Reports use it too. | The Danbyte logo |

### Default look {#general-look}

**Settings → General → Default look**  
Level: all tenants. Who: administrators of all tenants.

How Danbyte looks to users who have not picked their own in [Preferences](../features/preferences.md#default-look). The first-time setup asks for the theme and the menu style.

| Setting | What it does | Default |
|---|---|---|
| **Theme** | Light, dark, or the same as the user's computer (**System**). Also for the sign-in page. | System |
| **Menu style** | Standard or [side panel](../features/preferences.md#side-panel). | Standard |
| **Menu spacing** | Normal or compact. | Normal |

### Date & time {#general-datetime}

**Settings → General → Date & time**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

How dates and times are shown. Users can choose their own in [Preferences](#prefs-dates).

| Setting | What it does | Default |
|---|---|---|
| **Date format** | Such as `2026-01-31` or `31.01.2026`. | 2026-01-31 (ISO) |
| **Clock** | 24-hour or 12-hour. | 24-hour |
| **Display time zone** | **Each user's own**, or **One for everyone**. | Each user's own |
| **Time zone** | With **One for everyone**: the zone of every time. Otherwise called **Time zone for reports**: the zone of reports and emails. | The zone of the server |

More: [Whose time zone](../features/preferences.md#time-zones).

### Object numbers {#general-object-numbers}

**Settings → General → Object numbers**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

The short numbers beside objects, such as #27.

| Setting | What it does | Default |
|---|---|---|
| **Show object numbers** | Off hides the numbers. They are not deleted. | On |

More: [Showing the numbers](../features/object-numbers.md#the-human-readable-ids-toggle).

### Report cover {#general-report-cover}

**Settings → General → Report cover**  
Level: tenant. Who: administrators of the tenant.

The cover page of the PDF reports of this tenant.

| Setting | What it does | Default |
|---|---|---|
| **Background** | Waves, a plain color, an image of your own, or none. | Waves |
| **Presets** | Sets the three colors at once. | - |
| **Dark color** | Also the color of a plain background. | `#063d66` |
| **Middle color** |  | `#0b6fb0` |
| **Light color** |  | `#ffffff` |
| **Cover image** | PNG, JPEG or SVG, at most 2 MB. Used when the background is **Own image**. | None |

More: [Report cover settings](../features/reports.md#report-cover-settings).

### Document file types {#general-file-types}

**Settings → General → Document file types**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **Extra file types** | Which other file types users can upload as documents, such as `dwg`. | Empty: only the built-in types |

More: [File types](../features/documents.md#file-types).

## Email {#email}

`/settings/email`

### Mail server {#email-server}

**Settings → Email → Delivery → Mail server**  
Level: all tenants, tenant, site. Who: administrators of all tenants; administrators of the tenant for its own; site administrators for theirs.

The server that sends the emails of Danbyte. **Send test** sends one to the address you type.

| Setting | What it does | Default |
|---|---|---|
| **Send email** | Off: no email is sent at this level. | Off |
| **Mail server** | Name or IP address. | Empty |
| **Port** |  | 587 |
| **Security** | STARTTLS, SSL/TLS or none. | STARTTLS |
| **Username** | Empty signs in to no account. | Empty |
| **Password** | Stored encrypted, never shown again. | Empty |
| **Sender** | The address emails come from. | Empty |

More: [Email and outbound delivery (deployment-wide)](../features/email.md#email-and-outbound-delivery-deployment-wide).

### Summary email {#email-digest}

**Settings → Email → Delivery → Summary email**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

A regular email with status, alerts and recent changes. Each tenant gets its own.

| Setting | What it does | Default |
|---|---|---|
| **Send a summary email** | Sent at 07:00, time of the server. | Off |
| **Frequency** | Daily or weekly. | Weekly |
| **Day of week** | For a weekly email. | Monday |
| **Recipients** | Email addresses, separated with commas or one per line. A tenant is not told who gets the one for all tenants. | Empty: no email is sent |
| **Send a separate email about certificates** | Lists the certificates that expire soon, on the same schedule. | Off |
| **Recipients for certificates** |  | Empty: the recipients above |

More: [Email digest](../features/email.md#email-digest).

### Email preview {#email-preview}

**Settings → Email → Preview → Email preview**  
Level: all tenants. Who: administrators of all tenants.

Shows each email Danbyte sends, with example data. Nothing is saved here.

| Setting | What it does | Default |
|---|---|---|
| **Email** | Which email to show. | - |
| **Recipient** | Whose address the example is for. | - |
| **Send to** | Sends the shown email to this address. | - |

More: [Email and outbound delivery (deployment-wide)](../features/email.md#email-and-outbound-delivery-deployment-wide).

## Tables & menu {#tables}

`/settings/tables`

### Table layouts {#tables-layouts}

**Settings → Tables & menu → Table layouts**  
Level: tenant. Who: administrators of the tenant.

The columns everyone in the tenant starts with. The card lists the tables that have published columns.

| Setting | What it does | Default |
|---|---|---|
| **Table** | The table to publish for. | - |
| **Publish my columns** | Gives everyone the columns you have in that table now. | The columns the table came with |
| **Lock / Unlock** | Locked: everyone uses the published columns and can't change them. | Unlocked |
| **Remove** | The table has the columns it came with again. | - |

More: [Shared defaults (administrators)](../features/table-preferences.md#shared-defaults-administrators).

### Layout presets {#tables-presets}

**Settings → Tables & menu → Layout presets**  
Level: tenant. Who: administrators of all tenants.

Your columns as the default for some users, groups or everyone.

| Setting | What it does | Default |
|---|---|---|
| **Name** |  | Empty |
| **Weight** | If two presets apply to a user, the lower weight is used, then the name. | 100 |
| **Description** |  | Empty |
| **Assigned to** | Users, groups or everyone. | Nobody |
| **Tables** | Copies the columns, order, widths and pinned columns of each table you choose. | None |

More: [Layout presets (administrators)](../features/table-preferences.md#shared-defaults-administrators).

### Menu {#tables-menu}

**Settings → Tables & menu → Menu**  
Level: tenant. Who: administrators of the tenant.

The menu of everyone in the tenant who has not arranged their own.

| Setting | What it does | Default |
|---|---|---|
| **Use my sidebar** | Makes your own menu the default. | Not set |
| **Delete** | The menu is as Danbyte ships it again. | - |

More: [Sidebar](../features/preferences.md#sidebar).

## Devices & maps {#devices}

`/settings/devices`

### Device fields {#devices-fields}

**Settings → Devices & maps → Devices → Device fields**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

Which fields the device page and the device form show. A hidden field keeps its values.

| Setting | What it does | Default |
|---|---|---|
| **Comments** |  | Shown |
| **Location** | Location inside the site. | Shown |
| **Cluster** | Cluster the device belongs to. | Hidden |
| **Airflow** | Front to back, back to front, and so on. | Hidden |
| **Cooling method** | If it differs from the device type. | Hidden |
| **Latitude** | For the site map. | Shown |
| **Longitude** | For the site map. | Shown |

More: [Built-in fields](../dcim/devices.md#built-in-fields).

### Rack capacity {#devices-rack-capacity}

**Settings → Devices & maps → Devices → Rack capacity**  
Level: tenant. Who: administrators of the tenant.

The colors for the use of space, power and ports: on racks, floor plans and the Capacity tab of a site.

| Setting | What it does | Default |
|---|---|---|
| **Amber above** | Percent. | 80 |
| **Red above** | Percent. Must be higher than amber. | 95 |

More: [Capacity](../dcim/racks.md#capacity).

### Saved device configs {#devices-saved-configs}

**Settings → Devices & maps → Devices → Saved device configs**  
Level: tenant. Who: administrators of the tenant.

How long the saved configs of devices are kept.

| Setting | What it does | Default |
|---|---|---|
| **Delete after** | Days. The newest version of a device is never deleted. | Empty: keeps all |
| **Versions per device** | Older versions are deleted. | Empty: keeps all |

More: [Retention](../features/stored-configs.md#retention).

### Faceplates {#devices-faceplates}

**Settings → Devices & maps → Devices → Faceplates**  
Level: all tenants. Who: administrators of all tenants.

How ports look on drawn front and rear panels and on photos.

| Setting | What it does | Default |
|---|---|---|
| **Show ports marked as connected like cabled ports** | For ports that are in use but have no cable in Danbyte. | Off |
| **Show the interface prefix** | The text before each port group, such as `Ethernet1/`. | Off |
| **Port labels** | The text inside each port, also in the 3D room: interface, cable, or the device or port at the other end. A device or a port can have its own choice. | Off |
| **Label color** |  | `#ffffff` |

More: [Front panel](../dcim/device-panel.md).

### Port counting {#devices-port-counting}

**Settings → Devices & maps → Devices → Port counting**  
Level: all tenants. Who: administrators of all tenants.

| Setting | What it does | Default |
|---|---|---|
| **Count virtual interfaces as ports** | Virtual interfaces are SVIs, LAGs, loopbacks, tunnels and subinterfaces. Counting them makes the port use lower. Rear ports are never counted. | Off |

More: [Overview tab](../dcim/devices.md#the-device-page).

### Port pop-up {#devices-port-popup}

**Settings → Devices & maps → Devices → Port pop-up**  
Level: all tenants. Who: administrators of all tenants.

What you see when you point at a port on a front or rear panel.

| Setting | What it does | Default |
|---|---|---|
| **Fields** | Which fields, and in which order. Fields without a value are not shown. | The built-in list |

More: [Front panel](../dcim/device-panel.md).

### Tile pop-up {#devices-tile-popup}

**Settings → Devices & maps → Floor plans → Tile pop-up**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

What you see when you point at a tile of a floor plan.

| Setting | What it does | Default |
|---|---|---|
| **Applies to** | All tiles, or one tile type or device role with a list of its own. | All tiles |
| **Fields** | Which fields, and in which order. Fields without a value are not shown. | The built-in list |

More: [Popover fields](../features/floor-plans.md#detail-panels).

### Detail panels {#devices-panels}

**Settings → Devices & maps → Floor plans → Detail panels**  
Level: tenant. Who: administrators of the tenant.

What the panel beside a floor plan shows for a device, a rack and a cabinet.

| Setting | What it does | Default |
|---|---|---|
| **Layout for** | The default, or one role. | Default |
| **Attributes, Blocks, Custom fields** | What the panel shows, in sections you can name and order. | The built-in layout |

More: [Panel layouts](../features/floor-plans.md#detail-panels).

### Cable lengths {#devices-cable-lengths}

**Settings → Devices & maps → Floor plans → Cable lengths**  
Level: tenant. Who: administrators of the tenant.

How Danbyte calculates the length of a cable from its route.

| Setting | What it does | Default |
|---|---|---|
| **Extra length** | Percent added to every cable, for example for termination. | 10 |
| **Service loop** | Millimeters of extra cable at each end. | 0 |
| **Round up to** | Millimeters. 0 rounds to whole millimeters. | 500 |
| **Port height without a rack** | Millimeters above the floor, for a device that is not in a rack. | 0 |

More: [Lengths](../features/floor-plans/cables.md#lengths).

### Cable routes {#devices-cable-routes}

**Settings → Devices & maps → Floor plans → Cable routes**  
Level: tenant. Who: administrators of the tenant.

Which rack pathways a cable goes through.

| Setting | What it does | Default |
|---|---|---|
| **When Danbyte finds a route** | **Suggest**: the route counts after someone accepts it. **Save**: it is saved when both ends are set. A route you set yourself is never changed. | Suggest |

More: [Cable routes](../dcim/racks/cables.md#cable-ways).

### Card lines {#devices-card-lines}

**Settings → Devices & maps → Topology → Card lines**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

The lines on a device card in the topology diagram.

| Setting | What it does | Default |
|---|---|---|
| **All devices** | Which lines, and in which order. | The built-in list |
| **Device roles** | A role can have lines of its own, or only the name. | As all devices |

More: [Card lines](../features/topology/diagram.md#card-lines).

### Street map {#devices-street-map}

**Settings → Devices & maps → Site map → Street map**  
Level: all tenants. Who: administrators of all tenants.

The background of the site map.

| Setting | What it does | Default |
|---|---|---|
| **Map type** | Vector tiles or raster tiles. | Vector tiles; raster on installations from before them |
| **Vector tile URL** | URL of a TileJSON or style file, with https. | Empty: OpenStreetMap |
| **Attribution** | The credit shown on the map. | Empty: the OpenStreetMap credit |
| **Label language** | The language of the names on the map. Users can choose another. | English |

More: [Vector basemap and label language](../features/site-map/tiles.md#vector-basemap-and-label-language).

### Raster tiles {#devices-raster-tiles}

**Settings → Devices & maps → Site map → Raster tiles**  
Level: all tenants. Who: administrators of all tenants.

Used when the map type is raster tiles, and in browsers without WebGL.

| Setting | What it does | Default |
|---|---|---|
| **Tile URL** | Must start with https and contain `{z}`, `{x}` and `{y}`. | Empty: OpenStreetMap |
| **Attribution** | Shown on the map. Most providers require it. | Empty |
| **Satellite URL** |  | Empty: Esri World Imagery |
| **Satellite attribution** | Shown with the satellite map. | Empty |

More: [Map tiles](../features/site-map/tiles.md#map-tiles-read-this-before-heavy-use).

## Sign-in {#sign-in}

In the group *Access*. `/settings/sign-in`

### LDAP server {#sign-in-ldap}

**Settings → Sign-in → LDAP → LDAP server**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

The LDAP server or Active Directory that users sign in with.

| Setting | What it does | Default |
|---|---|---|
| **This tenant has its own LDAP server** | On the tenant level. Off uses the LDAP server for all tenants, if there is one. | Off |
| **Allow sign-in with LDAP** |  | Off |
| **Server** | `ldaps://` is encrypted. `ldap://` is not, unless you use StartTLS. | Empty |
| **Use StartTLS** | Encrypts an `ldap://` connection. | Off |
| **Do not check the TLS certificate** | Accepts any certificate. Only for a test. | Off |
| **Domains** | On the tenant level. A user who signs in as `name@corp.com` is checked on this server only. | Empty |
| **Account (DN)** | The account Danbyte uses to search for users. | Empty |
| **Password of the account** | Stored encrypted, never shown again. | Empty |
| **Where to search for users** | The base DN. | Empty |
| **Filter for users** | `%(user)s` is the name the user types. | `(sAMAccountName=%(user)s)` |
| **First name attribute** |  | `givenName` |
| **Last name attribute** |  | `sn` |
| **Email attribute** |  | `mail` |
| **Where to search for groups** | The base DN. | Empty |
| **Group type** | Active Directory with nested groups, groupOfNames or POSIX groups. | Active Directory |
| **Only members of** | DN of a group. Only its members can sign in. | Empty: all |

More: [Company directory (LDAP / Active Directory)](../features/sign-in.md#company-directory-ldap-active-directory).

### Test sign-in {#sign-in-test}

**Settings → Sign-in → LDAP → Test sign-in**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

Shows every step of a sign-in with LDAP. Nothing is saved.

| Setting | What it does | Default |
|---|---|---|
| **Username** |  | - |
| **Password** |  | - |

More: [Company directory (LDAP / Active Directory)](../features/sign-in.md#company-directory-ldap-active-directory).

### LDAP groups {#sign-in-ldap-groups}

**Settings → Sign-in → LDAP → LDAP groups**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

Members of the LDAP group get the Danbyte group at each sign-in. Groups without a mapping give no access.

| Setting | What it does | Default |
|---|---|---|
| **LDAP group (DN)** |  | Empty |
| **Name** | The name shown in the list. | Empty |
| **Danbyte group** | The group members get. On the tenant level only groups with permissions for this tenant alone. | None |
| **Make members superusers** | For all tenants only. Stays until you turn it off on the user. | Off |

More: [Company directory (LDAP / Active Directory)](../features/sign-in.md#company-directory-ldap-active-directory).

### Identity providers {#sign-in-providers}

**Settings → Sign-in → Single sign-on → Identity providers**  
Level: all tenants. Who: administrators of all tenants.

The identity providers on the sign-in page.

| Setting | What it does | Default |
|---|---|---|
| **Name** | The text on the sign-in button. | Empty |
| **Slug** | Part of the callback URL. If you change it, also change it at the identity provider. | From the name |
| **Protocol** | OpenID Connect or SAML 2.0. | OpenID Connect |
| **Issuer URL** | OpenID Connect: the address before `/.well-known/openid-configuration`. | Empty |
| **Client ID** | OpenID Connect. | Empty |
| **Client secret** | OpenID Connect. Stored encrypted. | Empty |
| **Scopes** | OpenID Connect. | `openid email profile` |
| **Callback URL** | Shown to copy: the redirect URI for your identity provider. | - |
| **Metadata URL of the identity provider** | SAML: fills in the three fields below and keeps the certificate current. | Empty |
| **Entity ID, SSO URL, X.509 certificate** | SAML: by hand, when Danbyte can't reach the metadata URL. | Empty |
| **Identifier (Entity ID), Reply URL (ACS), Sign on URL, SP metadata URL** | SAML: shown to copy into your identity provider. | - |
| **Email claim** |  | `email` |
| **Username claim** |  | `preferred_username` |
| **First name claim** |  | `given_name` |
| **Last name claim** |  | `family_name` |
| **Groups claim** |  | `groups` |
| **Default tenant** | For new accounts without a tenant. | None |
| **Default group** | Every user who signs in with this provider gets this group. | None |
| **Create accounts at first sign-in** | Off: only users who already have an account can sign in. | On |
| **Enabled** | Shows the button on the sign-in page. | On |

More: [Single sign-on (SSO)](../features/sso.md).

### Single sign-on groups {#sign-in-sso-groups}

**Settings → Sign-in → Single sign-on → Single sign-on groups**  
Level: all tenants. Who: administrators of all tenants.

Users in a group at the identity provider get a group in Danbyte. Groups without a mapping give no access.

| Setting | What it does | Default |
|---|---|---|
| **Group at the identity provider** | In Entra ID: the object ID of the group. | Empty |
| **Danbyte group** |  | None |
| **Make members superusers** | Stays until you turn it off on the user. | Off |

More: [Group mapping](../features/sso.md#group-mapping).

### Local sign-in {#sign-in-local}

**Settings → Sign-in → Single sign-on → Local sign-in**  
Level: all tenants. Who: administrators of all tenants.

| Setting | What it does | Default |
|---|---|---|
| **Hide username and password on the sign-in page** | A link still shows the fields. Local and LDAP accounts can still sign in. | Off |

More: [Hiding the local sign-in form](../features/sso.md#hiding-the-local-sign-in-form).

## Security {#security}

In the group *Access*. `/settings/security`

### Sessions {#security-sessions}

**Settings → Security → Sessions**  
Level: all tenants. Who: administrators of all tenants.

When users are signed out.

| Setting | What it does | Default |
|---|---|---|
| **Sign out after (minutes without activity)** | 0 = never. | 120 |
| **Sign everyone out** | Ends every session, yours too. | - |

### Confirm it's you {#security-confirm}

**Settings → Security → Confirm it's you**  
Level: all tenants. Who: administrators of all tenants.

Danbyte asks before it shows a saved password or key, or sends it to a new host. Only a superuser can change this card.

| Setting | What it does | Default |
|---|---|---|
| **When** | **Always**, **Only before showing or sending a password or key**, or **Never**. | Always |
| **Ask again after (minutes)** | 1 to 60. | 5 |

More: [How often it asks](../access/prove-its-you.md#how-often).

### SSH terminal {#security-terminal}

**Settings → Security → SSH terminal**  
Level: all tenants. Who: administrators of all tenants.

SSH sessions to devices and VMs in the browser. The card also lists the open terminals.

| Setting | What it does | Default |
|---|---|---|
| **Allow the SSH terminal** | Users need the connect permission on the device or VM. Off closes open terminals. Nobody can turn it on while the server [forbids it](settings.md#terminal). | Off |
| **Terminals per user** |  | 5 |
| **Terminals in total** |  | 50 |
| **Close after (minutes without input)** |  | 30 |
| **Longest time open (minutes)** |  | 480 |
| **Wait after page reload (minutes)** | The terminal stays open this long if the page is closed or reloaded. 0 closes it at once. | 2 |

More: [Limits](../features/device-access.md#terminal-limits).

### Personal logins {#security-personal-logins}

**Settings → Security → Personal logins**  
Level: all tenants. Who: administrators of all tenants.

Logins that users save for the SSH terminal. Nobody else can see or use them. The card is there while the SSH terminal is on.

| Setting | What it does | Default |
|---|---|---|
| **Users can save** | Passwords and SSH keys, SSH keys only, or nothing. | Passwords and SSH keys |
| **Enter the login again after (days)** | An older login must be entered again before it can be used. | Empty: never |
| **Users can see their own saved passwords** | Danbyte first asks them to confirm who they are. Off: they can only replace a saved password. | Off |

More: [Rules for the installation](../features/personal-logins.md#rules-for-the-install).

### API tokens and saved passwords {#security-token-secrets}

**Settings → Security → API tokens and saved passwords**  
Level: all tenants. Who: administrators of all tenants.

| Setting | What it does | Default |
|---|---|---|
| **API tokens can read saved passwords and keys** | Only for tokens where a user turned it on. Off: no token can. | On |

More: [API tokens](../access/prove-its-you.md#api-tokens).

### Secret store {#security-secrets}

**Settings → Security → Secret store**  
Level: all tenants. Who: administrators of all tenants.

Where Danbyte stores passwords, keys and other secrets. Changing the store does not move what is already saved.

| Setting | What it does | Default |
|---|---|---|
| **Store** | Local (encrypted in the database), HashiCorp Vault / OpenBao, Azure Key Vault, or one a plugin adds. | None |
| **Vault address, KV v2 mount, Vault token, Allow plain HTTP, Verify TLS certificate** | For Vault. | Mount `danbyte`, certificate verified |
| **Key Vault URL, Directory (tenant) ID, Application (client) ID, Client secret, Sign-in endpoint** | For Azure Key Vault. | Empty |

More: [The secret store (for issuance keys)](../access/secret-store.md).

## Sites & people {#people}

In the group *Access*. `/settings/people`

### Site separation {#people-separation}

**Settings → Sites & people → Site separation**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

What users of one site see and may do.

| Setting | What it does | Default |
|---|---|---|
| **Offer users only their own sites in forms** | For users who can change only some sites. What they can see does not change. | Off |
| **Site administrators can change settings of their site** | Site administrators are users who can edit the site or have the site settings permission. They can set the mail server of the site. | Off |
| **Users can see the names of** | Everyone in the tenant, or users of the same site. | Everyone in the tenant |
| **User pages** | On: users can open the page of another user. Off: only administrators can. | On |

More: [Enhanced site separation](../access/site-separation.md).

### Site access {#people-site-access}

**Settings → Sites & people → Site access**  
Level: all tenants, tenant. Who: administrators of all tenants; administrators of the tenant for its own.

| Setting | What it does | Default |
|---|---|---|
| **Site administrators can give others read access to their site** | Only read access, and only to sites they can edit themselves. | Off |

More: [Letting site editors invite their own viewers](../features/permissions.md#site-roles-local-it-in-one-click).

### Deliveries {#people-deliveries}

**Settings → Sites & people → Deliveries**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **Every site can send to every other site** | Off: the sender must also be allowed to change devices at the site that receives them. | On |

More: [Rights](../features/deliveries.md#rights).

### Last seen {#people-last-seen}

**Settings → Sites & people → Last seen**  
Level: all tenants. Who: superusers.

| Setting | What it does | Default |
|---|---|---|
| **Show when users were last active** | One time per user, for all tenants. Off deletes the saved times. | On |

More: [Last seen](../features/people-pages.md#last-seen).

## Changes {#changes}

In the group *Access*. `/settings/changes`

### Approval rules {#changes-approval-rules}

**Settings → Changes → Approval rules**  
Level: tenant. Who: administrators of the tenant.

Which change sets need approval, and by whom. Each rule is a row.

| Setting | What it does | Default |
|---|---|---|
| **When** | Always, or when the set changes something at a site, a type of object, something with a tag or a device role, has at least a risk, or deletes something. | No rules: no approval needed |
| **Sites, Device roles, Tags, Risk** | What the condition is about. A change set without a risk counts as high. | - |
| **Technical approval** | How many approvals, and from which group. | Not needed |
| **Business approval** | How many approvals, and from which group. | Not needed |

More: [Approval rules](../features/change-sets/approval.md#approval-rules).

### Changes by tokens, scripts and assistants {#changes-write-mode}

**Settings → Changes → Changes by tokens, scripts and assistants**  
Level: tenant. Who: administrators of the tenant.

The most they can do in this tenant: **Write live**, **Propose only** or **Read only**. A single token, script or assistant can have less, not more.

| Setting | What it does | Default |
|---|---|---|
| **API tokens** | Propose only: changes wait in a change set. | Write live |
| **Scripts** | Scripts marked as trusted run only with Write live. | Write live |
| **Assistants** | The assistant in Danbyte and outside assistants. Writing must also be on under [Integrations](#integrations-agent-writes). | Write live |

More: [Propose only](../features/change-sets/propose.md).

## Monitoring {#monitoring}

In the group *Operations*. `/settings/monitoring`

### Schedule {#monitoring-schedule}

**Settings → Monitoring → Checks → Schedule**  
Level: tenant. Who: administrators of the tenant.

How often checks run, and when a result is too old.

| Setting | What it does | Default |
|---|---|---|
| **Run checks** | Off stops all checks that use the global schedule. | On |
| **Default check interval** | For new checks. | 5 minutes |
| **Stale after failed checks** | An address that is down this many checks in a row is marked stale. 0 = never. | 10 |
| **Stale after days down** | 0 = never. | 0 |
| **Outpost offline after** | Minutes. Sends an alert if an Outpost is silent this long. 0 = three times its poll interval. | 0 |
| **Checks under a minute** | How many checks can run more often than once a minute. 0 = none. | 500 |
| **Availability period** | Used in the Availability column of lists. | 30 days |

More: [Schedule modes](../monitoring/checks.md#schedule-modes).

### Do not check IP addresses with this status {#monitoring-skip}

**Settings → Monitoring → Checks → Do not check IP addresses with this status**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **Statuses** | IP addresses with these statuses are not checked, and shown as **Skipped**. | None |

More: [Inherited checks on an IP](../monitoring/checks.md#where-checks-apply).

### Reverse DNS {#monitoring-reverse-dns}

**Settings → Monitoring → Checks → Reverse DNS**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **Get DNS names from reverse DNS** | Saves the PTR record of each monitored IP address as its DNS name. | Off |
| **If the lookup fails and the address is up, keep the name** |  | On |
| **If there is no PTR record, clear the name** |  | Off |
| **Nameservers** | IP addresses, asked in this order. | Empty: the DNS servers of the Danbyte server |

More: [Reverse-DNS enrichment](../monitoring/checks.md#reverse-dns).

### Config drift {#monitoring-drift}

**Settings → Monitoring → Checks → Config drift**  
Level: all tenants. Who: administrators of all tenants.

Starts the automation targets marked **Use for scheduled drift checks**, for every device of
their tenant. If none is marked, nothing starts.

| Setting | What it does | Default |
|---|---|---|
| **Start on a schedule** |  | Off |
| **Every (minutes)** | 1 to 10080 (one week). | 60 |
| **Starts** | The marked targets, with their tenant. To add one, edit the target. | None |

More: [Let Danbyte start the check](../features/iac-runner.md#scheduled-drift-checks).

### Alerting {#monitoring-alerting}

**Settings → Monitoring → Alerts → Alerting**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **Group alerts** | If one check run opens many alerts, each channel gets one message with all of them. | On |
| **Group from (alerts)** |  | 3 |
| **Find the root cause** | If an upstream device is down, its alert is sent and the alerts behind it are not. | On |
| **Hold alerts for** | Seconds an alert waits for the check of the upstream device. 0 sends it at once. | 60 |
| **Hold when** | **Upstream not confirmed**, or **Always**. | Upstream not confirmed |
| **Send reminders** | For open alerts that nobody has acknowledged or silenced. | Off |
| **Every (minutes)** |  | 60 |
| **Escalate old alerts** | Alerts that nobody has acknowledged become critical. | Off |
| **After (minutes)** |  | 120 |

More: [Renotify, escalation, grouping, flapping](../monitoring/alerts.md#fewer-or-more-messages).

### Flapping {#monitoring-flapping}

**Settings → Monitoring → Alerts → Flapping**  
Level: tenant. Who: administrators of the tenant.

When a check that goes up and down counts as flapping.

| Setting | What it does | Default |
|---|---|---|
| **Flapping after (failures)** | 0 = never. | 5 |
| **Within (minutes)** |  | 30 |
| **End flapping automatically** | When the check is stable again. Off: someone must confirm it. | Off |
| **Stable for (minutes)** |  | 30 |
| **Never flapping with this status** | Useful for DHCP addresses, for example. | None |

More: [Flapping](../monitoring/alerts.md#flapping).

### On-call {#monitoring-oncall}

**Settings → Monitoring → Alerts → On-call**  
Level: tenant. Who: administrators of the tenant.

The badge appears when the tenant has an on-call team, for people who may view teams.

| Setting | What it does | Default |
|---|---|---|
| **Show On-call in the top bar** |  | On |
| **Hide it when nobody is on call** |  | Off |

More: [The badge in the top bar](../monitoring/on-call.md#the-badge-in-the-top-bar).

### Certificates {#monitoring-certificates}

**Settings → Monitoring → Alerts → Certificates**  
Level: tenant. Who: administrators of the tenant.

Alerts before a certificate expires.

| Setting | What it does | Default |
|---|---|---|
| **Alert before a certificate expires** | Off resolves the certificate alerts there are. | On |
| **Warning** | Days before the end. | 30 |
| **Critical** | Days before the end. Not more than the warning. | 7 |
| **Not seen for** | Days after which an address no longer counts as using the certificate, and a watched endpoint gets an alert that it can't be read. | 7 |

More: [Expiry alerting](../monitoring/certificates.md#expiry-alerting).

### Address discovery {#monitoring-address-discovery}

**Settings → Monitoring → Discovery → Address discovery**  
Level: tenant. Who: administrators of the tenant.

Danbyte pings the prefixes and adds the addresses that answer.

| Setting | What it does | Default |
|---|---|---|
| **Find new addresses** |  | Off |
| **For all prefixes** | Off: only prefixes with auto-discover on, and their child prefixes. | Off |
| **Every** |  | 30 minutes |
| **Largest prefix** | A prefix larger than this is not pinged. 22 means /22. | 22 |
| **Delete old addresses** | Only addresses that Danbyte found itself. | Off |
| **Not seen for (days)** |  | 30 |

More: [Address discovery](../monitoring/address-discovery.md).

### Host discovery {#monitoring-host-discovery}

**Settings → Monitoring → Discovery → Host discovery**  
Level: tenant. Who: administrators of the tenant.

Reads packages and open ports of devices and VMs.

| Setting | What it does | Default |
|---|---|---|
| **All tenants** | Discovery for the installation. Only administrators of all tenants can change it, and nobody while `DANBYTE_DISCOVERY_ENABLED` is set on the server. | Off |
| **SSH key login** |  | On |
| **SSH password login** |  | On |
| **WinRM over HTTPS** |  | Off |
| **nmap** | Uses nmap to recognize services better. It must be installed on the server first. | Off |
| **Accept findings automatically** | For discovery profiles without a setting of their own. | Off |
| **Map software to its product** | With the one above: which applications are mapped too, so that they are checked for vulnerabilities. Unless off, also sets clear end-of-life products. | When the source names the product |
| **Never scan these prefixes** | One prefix per line, in any VRF. | Empty |

More: [Switches in Danbyte](../features/discovery-settings.md#switches-in-danbyte).

### SNMP discovery {#monitoring-snmp-discovery}

**Settings → Monitoring → SNMP → SNMP discovery**  
Level: tenant. Who: administrators of the tenant.

What a poll fills in on interfaces and addresses.

| Setting | What it does | Default |
|---|---|---|
| **Import ports of missing stack members** | Stack switches also report ports of members that are not installed. | Off |
| **Never add interfaces** | SNMP then only updates the interfaces you have. | Off |
| **Skip VLANs without routing** | Cisco switches list every VLAN as an interface. SVIs are still imported. | Off |
| **Default VRF for discovered IPs** | If the interface and the device don't name a VRF. | None |
| **Use the MAC address of the connected device** | Saves the MAC address learned on the port, not the address of the port itself. | Off |

More: [SNMP discovery](../features/snmp-discovery.md).

### MAC tracking {#monitoring-mac-tracking}

**Settings → Monitoring → SNMP → MAC tracking**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **MAC addresses shown per port** | 0 shows all. | 4 |
| **Uplink if more than** | A port with more MAC addresses than this is an uplink. 0 turns this off. | 4 |
| **Ports with a switch as LLDP neighbour are uplinks** | A port with an IP phone is not an uplink. | On |
| **Delete MACs not seen for** | Days. | 30 |
| **Poll devices every** | For all devices that this server polls. Outposts poll their own devices. | Off |

More: [MAC tracking](../features/snmp-discovery/macs.md#mac-settings).

### Switch port suggestions {#monitoring-arp-sources}

**Settings → Monitoring → SNMP → Switch port suggestions**  
Level: tenant. Who: administrators of the tenant.

Suggests the switch port of each IP address, from the ARP and MAC tables.

| Setting | What it does | Default |
|---|---|---|
| **Routers for the ARP table** | The routers and firewalls of the network. | Empty: the ARP table of each switch |

More: [Switch-link suggestions & the uplink guard](../features/snmp-discovery/drift.md#switch-link-suggestions).

### MAC vendors {#monitoring-mac-vendors}

**Settings → Monitoring → SNMP → MAC vendors**  
Level: all tenants. Who: administrators of all tenants.

Shows the vendor of a MAC address.

| Setting | What it does | Default |
|---|---|---|
| **Download from URL** | Where to get the IEEE list as a CSV file. | Empty |
| **Upload CSV** | Reads the list from a file. | - |
| **Download with my browser** | For a server without internet access. | On when update checks are off |

More: [Vendors](../ipam/mac-addresses.md#vendors).

## Vulnerabilities & lifecycle {#lifecycle}

In the group *Operations*. `/settings/lifecycle`

### Vulnerability data {#lifecycle-vulnerabilities}

**Settings → Vulnerabilities & lifecycle → Vulnerability data**  
Level: all tenants. Who: administrators of all tenants.

Known vulnerabilities (CVE) for the software versions on your devices, VMs and applications.

| Setting | What it does | Default |
|---|---|---|
| **Enabled** |  | Off |
| **Source** | File import, the server or your browser. | File import |
| **NVD API key** | NVD then allows more requests. Sent only to NVD. | Empty |
| **Get EPSS scores** |  | On |
| **Get CISA KEV** |  | On |
| **Get Microsoft updates** | For Windows hosts that Discovery has read. | On |
| **Use own mirrors** | Own servers with a copy of the data. An empty field uses the public server. | Off |
| **What is in the file** | With file import: the kind of the file you import. | - |

More: [Turn it on](../features/vulnerabilities.md#turn-it-on).

### Vulnerability priority {#lifecycle-priority}

**Settings → Vulnerabilities & lifecycle → Vulnerability priority**  
Level: tenant. Who: administrators of the tenant.

When a vulnerability is Fix first, High or Medium. All others are Low. The card is there while vulnerability data is on.

| Setting | What it does | Default |
|---|---|---|
| **CISA KEV entries are Fix first** |  | On |
| **Fix first EPSS** | This EPSS score and the CVSS score below are both needed. | 0.5 |
| **Fix first CVSS** |  | 9.0 |
| **High CVSS** | From this CVSS score, with any EPSS score. | 9.0 |
| **Medium CVSS** | From this CVSS score. | 4.0 |
| **High CVSS with EPSS** | This CVSS score and the EPSS score below are both needed. | 7.0 |
| **High EPSS** |  | 0.1 |

More: [Priority](../features/vulnerabilities.md#priority).

### Vulnerability notifications {#lifecycle-notifications}

**Settings → Vulnerabilities & lifecycle → Vulnerability notifications**  
Level: tenant. Who: administrators of the tenant.

One message with all new matches, to the notification channels of the tenant. The card is there while vulnerability data is on.

| Setting | What it does | Default |
|---|---|---|
| **Send notifications** |  | On |
| **Which matches** | Fix first, critical CVSS, CISA KEV. Matches with an exception are not sent. | All three |

More: [Notifications](../features/vulnerabilities.md#notifications).

### End-of-life data {#lifecycle-eol}

**Settings → Vulnerabilities & lifecycle → End-of-life data**  
Level: all tenants. Who: administrators of all tenants.

End-of-life dates of operating systems.

| Setting | What it does | Default |
|---|---|---|
| **Enabled** |  | Off |
| **endoflife.date** | Use this source. | Off |
| **Source URL** |  | Empty: endoflife.date |
| **Days before the end** | From then on, a device shows Support ending. | 180 |

More: [Turn it on](../features/end-of-life-data.md#turn-it-on).

### Browser sync {#lifecycle-browser-sync}

**Settings → Vulnerabilities & lifecycle → Browser sync**  
Level: all tenants. Who: administrators of all tenants.

A page of its own, opened from the *Vulnerability data* card: your browser downloads the data and gives it to the server.

More: [Browser mode](../features/vulnerabilities/data.md#browser-mode).

### Support coverage {#lifecycle-coverage}

**Settings → Vulnerabilities & lifecycle → Support coverage**  
Level: tenant. Who: administrators of the tenant.

When support or warranty shows as Expiring.

| Setting | What it does | Default |
|---|---|---|
| **Warn before the end** | Days, 1 to 730. | 90 |

More: [Notifications](../features/support-coverage.md#notifications).

## Integrations {#integrations}

In the group *Operations*. `/settings/integrations`

### Proxmox VE sync {#integrations-proxmox}

**Settings → Integrations → Integrations → Proxmox VE sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import clusters, nodes, VMs, interfaces and IP addresses. | Off |

More: [Proxmox VE sync](../features/virt-proxmox.md).

### vCenter sync {#integrations-vcenter}

**Settings → Integrations → Integrations → vCenter sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import clusters, hosts, VMs, interfaces and IP addresses. | Off |

More: [Turning it on](../features/external-sync.md#turning-it-on).

### Cloud Director sync {#integrations-vcloud}

**Settings → Integrations → Integrations → Cloud Director sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import organizations, VDCs, vApps, VMs, interfaces and IP addresses. | Off |

More: [Turning it on](../features/external-sync.md#turning-it-on).

### Datalix sync {#integrations-datalix}

**Settings → Integrations → Integrations → Datalix sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import KVM servers as VMs and dedicated servers as devices. | Off |

More: [Datalix sync](../features/virt-datalix.md).

### Azure sync {#integrations-azure}

**Settings → Integrations → Integrations → Azure sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import virtual networks as prefixes, and virtual machines with their addresses. | Off |

More: [Microsoft Azure](../features/virt-azure.md).

### DHCP sync {#integrations-dhcp}

**Settings → Integrations → Integrations → DHCP sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Read scopes, leases and reservations from Windows DHCP. | Off |

More: [Windows DHCP & DNS sync](../features/windows-sync.md).

### DNS sync {#integrations-dns}

**Settings → Integrations → Integrations → DNS sync**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Compare DNS records on Windows servers with the DNS names of your IP addresses. | Off |

More: [Windows DHCP & DNS sync](../features/windows-sync.md).

### Zabbix monitoring {#integrations-zabbix}

**Settings → Integrations → Integrations → Zabbix monitoring**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Show the monitoring status from Zabbix. | Off |

More: [Zabbix](../monitoring/zabbix.md).

### PRTG monitoring {#integrations-prtg}

**Settings → Integrations → Integrations → PRTG monitoring**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Show the status and sensors from PRTG on devices and VMs. | Off |

More: [PRTG monitoring](../features/prtg.md).

### Oxidized config backups {#integrations-oxidized}

**Settings → Integrations → Integrations → Oxidized config backups**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Show the saved config of a device, older versions and the differences. | Off |

More: [Oxidized config backups](../features/oxidized.md).

### ServiceNow {#integrations-servicenow}

**Settings → Integrations → Integrations → ServiceNow**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import devices and sites from ServiceNow, after you review them. | Off |

More: [ServiceNow](../features/servicenow.md).

### Catalyst Center {#integrations-catalyst}

**Settings → Integrations → Integrations → Catalyst Center**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Import switches, routers, access points and interfaces, after you review them. | Off |

More: [Cisco Catalyst Center](../features/catalyst-center.md).

### Discovery {#integrations-discovery}

**Settings → Integrations → Integrations → Discovery**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Read installed packages and open ports. Discovery must also be on for the installation: [Host discovery](#monitoring-host-discovery). | Off |

More: [Discovery](../features/discovery.md).

### Agent access (MCP) {#integrations-agent}

**Settings → Integrations → Assistant → Agent access (MCP)**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Let outside AI assistants read the data of this tenant. | Off |

More: [Turning it on](../features/agent-access.md#turning-it-on).

### Agent access: allow writes {#integrations-agent-writes}

**Settings → Integrations → Assistant → Agent access: allow writes**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Let outside AI assistants also add, change and delete objects. | Off |

More: [Turning it on](../features/agent-access.md#turning-it-on).

### Assistant chat {#integrations-chat}

**Settings → Integrations → Assistant → Assistant chat**  
Level: tenant. Who: administrators of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Ask questions about the data of this tenant. | Off |

More: [Turning it on](../features/assistant.md#turning-it-on).

### Assistant model {#integrations-model}

**Settings → Integrations → Assistant → Assistant model**  
Level: all tenants. Who: administrators of all tenants.

The model behind the chat. It decides where your data goes, so it is set for all tenants.

| Setting | What it does | Default |
|---|---|---|
| **Provider** | Anthropic, OpenAI-compatible, Azure OpenAI or a local model. | None |
| **Model** |  | Empty |
| **Server address** | For a gateway, a local model or Azure. | Empty |
| **API key** | Stored encrypted, never shown again. | Empty |
| **Check the TLS certificate** | Azure is always checked, so the switch isn't there. | On |

Only for **Azure OpenAI**:

| Setting | What it does | Default |
|---|---|---|
| **Deployment name** | The name you gave the model in Azure. | Empty |
| **Sign-in** | **Entra ID** signs in as an application. **API key** uses a key of the resource. | Entra ID |
| **Directory (tenant) ID** | The directory of the application. | Empty |
| **Application (client) ID** | The application Danbyte signs in as. | Empty |
| **Client secret** | Its value, not its ID. Stored encrypted, never shown again. | Empty |
| **Sign-in endpoint** | Empty uses the public Azure cloud. | Empty |

More: [Turning it on](../features/assistant.md#turning-it-on) and [Azure OpenAI](../features/assistant.md#azure).

### Plugins {#integrations-plugins}

**Settings → Integrations → Plugins → Plugins**  
Level: tenant. Who: administrators of the tenant.

The plugins installed on this server, with a switch for this tenant.

| Setting | What it does | Default |
|---|---|---|
| **On** | Whether the plugin works in this tenant. | As the plugin says, usually on |
| **Upload plugin** | Only superusers. The plugin runs its own code on the server. | - |

More: [Installing a plugin](../getting-started/plugins.md).

## Network {#network}

In the group *This installation*. `/settings/network`

### Address of Danbyte {#network-address}

**Settings → Network → Address of Danbyte**  
Level: all tenants. Who: administrators of all tenants.

| Setting | What it does | Default |
|---|---|---|
| **Address** | Where users open Danbyte, such as `https://danbyte.example.com`. Emails, chat messages and webhooks have no links until you set it. | Empty |

More: [Address of Danbyte](../features/email.md#address-of-danbyte).

### Site certificate {#network-certificate}

**Settings → Network → Site certificate**  
Level: all tenants. Who: superusers.

The TLS certificate of the Danbyte website.

| Setting | What it does | Default |
|---|---|---|
| **Replace certificate → Get from Let's Encrypt or another CA** | Requests a certificate and renews it. | - |
| **Replace certificate → New self-signed certificate** | For the names it has, or for other names. | - |
| **Replace certificate → Upload certificate** | **Certificate**, **Private key** and, if there is one, the **Certificate chain**. | - |
| **Renews by itself** | Makes a new self-signed certificate when fewer than 30 days are left. | On |
| **Expiry alert** | Alerts in the tenant you are in, before the certificate expires. | Off |

More: [The site's own certificate](../monitoring/certificates/site.md).

### Server protection {#network-protection}

**Settings → Network → Server protection**  
Level: all tenants. Who: superusers.

Shows if the server is [hardened](../getting-started/hardening.md#firewall), and what the firewall and fail2ban do now. The page can't change the server. It shows the command to run there. With Docker there is nothing to see.

| Row | What it shows |
|---|---|
| **Firewall**, **fail2ban**, **SSH**, … | If the part is as it was set, or what differs. |
| **Open ports** | Each port, and for whom it is open. |
| **Blocked now** | The addresses that fail2ban blocks, why and until when. |
| **Last look** | The server looks every hour. |
| **Commands** | To add, remove or unblock an address, and to take it all away. |

An Outpost that went quiet after the hardening is named here. Then its address is most likely not on the list.

### Notification channels {#network-proxy}

**Settings → Network → Notification channels**  
Level: all tenants. Who: administrators of all tenants.

For Slack, Teams, Discord, PagerDuty and webhooks. Email does not use these settings.

| Setting | What it does | Default |
|---|---|---|
| **Timeout** | Seconds to wait for an answer. | 5 |
| **HTTP proxy** |  | Empty: connects directly |

More: [Email and outbound delivery (deployment-wide)](../features/email.md#email-and-outbound-delivery-deployment-wide).

### Allowed internal addresses {#network-allowed}

**Settings → Network → Allowed internal addresses**  
Level: all tenants. Who: administrators of all tenants.

Danbyte blocks connections to internal addresses that users enter, for example for webhooks or a mail server.

| Setting | What it does | Default |
|---|---|---|
| **Allowed addresses** | One IP address or prefix per line. Addresses in `DANBYTE_SSRF_ALLOWLIST` on the server are allowed too. | Empty |

More: [Internal addresses](settings.md#outbound-requests-ssrf-guard).

## Updates {#updates}

In the group *This installation*. `/settings/updates`

At the top is the version that runs and **Upgrade to** when there is a newer one. [**Security problems**](../getting-started/upgrading.md#security-problems) is there when your version has any. During an upgrade its progress is there.

### Release source {#install-source}

**Settings → Updates → Release source**  
Level: all tenants. Who: administrators of all tenants.

Where Danbyte looks for new versions, and whether it installs them itself.

| Setting | What it does | Default |
|---|---|---|
| **GitHub address** | Where Danbyte looks for new versions. | Empty: the official source |
| **GitHub token** | Only for a private repository. | Empty |
| **This server has no internet access** | Danbyte then never looks for new versions. | Off |
| **Hide "Update available" in the top bar** |  | Off |
| **Install updates automatically** | At the days and times you set, or as soon as a release is out. | Off |
| **Versions** | **Stable only**, or **Also pre-releases**. | Stable only |
| **Days, From, To** | When automatic updates may run, in UTC. | Empty: any time |

More: [Upgrade to a new version](../getting-started/upgrading.md#from-danbyte).

### What's new {#install-whats-new}

**Settings → Updates → What's new**  
Level: all tenants. Who: administrators of all tenants.

| Setting | What it does | Default |
|---|---|---|
| **Show what's new after updates** | Off: users can still open it from the user menu. | On |

More: [What's new](../features/whats-new.md).

### Security problems {#install-security}

**Settings → Updates → Security problems**  
Level: all tenants. Who: administrators of all tenants.

The known security problems of the version you run, and the release that fixes each. The card is there only when your version has any.

More: [Security problems in your version](../getting-started/upgrading.md#security-problems).

### Upgrade with a release bundle {#install-bundle}

**Settings → Updates → Upgrade with a release bundle**  
Level: all tenants. Who: administrators of all tenants.

For servers without internet access.

| Setting | What it does | Default |
|---|---|---|
| **Release bundle** | The `.tar.gz` of a release. | - |

More: [Upgrade to a new version](../getting-started/upgrading.md#from-danbyte).

### Releases {#install-releases}

**Settings → Updates → Releases**  
Level: all tenants. Who: administrators of all tenants.

The releases there are, one line each. Open one to read what changed. **Upgrade** is on those newer than yours. Nothing is set here.

More: [Upgrade to a new version](../getting-started/upgrading.md#from-danbyte).

### Steps after the upgrade {#install-notes}

**Settings → Updates → Steps after the upgrade**  
Level: all tenants. Who: administrators of all tenants.

What is still to do by hand after an upgrade. Open a step for the text and the commands, and press **Done** after it. The card is there while something is left.

More: [After an upgrade](../getting-started/upgrading.md#after-an-upgrade).

### Last upgrade {#install-last-upgrade}

**Settings → Updates → Last upgrade**  
Level: all tenants. Who: administrators of all tenants.

How the last upgrade went, with its log. The card is there after the first one.

More: [When something goes wrong](../getting-started/upgrading.md#when-something-goes-wrong).

### Past highlights {#install-highlights}

**Settings → Updates → Past highlights**  
Level: all tenants. Who: administrators of all tenants.

The highlights of every release.

More: [What's new](../features/whats-new.md).

### Versions {#install-version}

**Settings → Updates → Versions**  
Level: all tenants. Who: administrators of all tenants.

The versions of Danbyte, Python, PostgreSQL and more, with **Download SBOM**.

More: [Danbyte's SBOM](../getting-started/sbom.md).

### Services {#install-services}

**Settings → Updates → Services**  
Level: all tenants. Who: administrators of all tenants.

| Setting | What it does | Default |
|---|---|---|
| **Restart Danbyte** | Restarts all services. The database keeps running. | - |
| **Background workers** | How many jobs run at the same time, 1 to 64. Saving restarts the workers. | 8 |
| **Restart** | Restarts one service. | - |

More: [Worker pool size](../features/jobs.md#worker-pool-size).

## Backups & retention {#backups}

In the group *This installation*. `/settings/backups`

### Targets {#backups-targets}

**Settings → Backups & retention → Backups → Targets**  
Level: all tenants. Who: administrators of all tenants.

Where backups are stored.

| Setting | What it does | Default |
|---|---|---|
| **Name** |  | Empty |
| **Kind** | Local directory, S3-compatible bucket, or SCP / SFTP server. | Local directory |
| **Default target** | *Back up now* and uploads use it. | The folder on this server |
| **Enabled** |  | On |

The other fields go with the kind; see the linked page.

More: [Targets](../getting-started/backup-restore.md#targets).

### Schedules {#backups-schedules}

**Settings → Backups & retention → Backups → Schedules**  
Level: all tenants. Who: administrators of all tenants.

When backups are made by themselves.

| Setting | What it does | Default |
|---|---|---|
| **Name** |  | Empty |
| **What to back up** | Database, media and config. **Components** in the table. | Database, media and config |
| **Target** |  | The default target |
| **Frequency** | Hourly, daily, weekly or monthly, with the time. | Daily |
| **Weekday, Day of month** | For weekly and monthly. | - |
| **Keep** | **Number of backups** or **Days**. Backups over either limit are deleted after each run. Shown as **Retention**. | 14 backups |
| **Send result to** | Notification channels. Shown as **Notify**. | None |
| **Enabled** |  | On |

More: [Schedules](../getting-started/backup-restore.md#schedules).

### Backups {#backups-list}

**Settings → Backups & retention → Backups → Backups**  
Level: all tenants. Who: administrators of all tenants.

The backups there are.

| Setting | What it does | Default |
|---|---|---|
| **What to back up** | With **Back up now**. | Database, media and config |
| **Target** | Where the backup is stored. | The default target |
| **Upload backup** | Adds a `.dbk` file. | - |
| **Protected** | A protected backup is not deleted by a schedule. | Off |
| **What to restore** | When you restore one. | - |

More: [Backups](../getting-started/backup-restore.md#schedules).

### Restores {#backups-restores}

**Settings → Backups & retention → Backups → Restores**  
Level: all tenants. Who: administrators of all tenants.

The restores that were made. The card is there after the first one.

More: [Restore](../getting-started/backup-restore.md#restore).

### Change log {#backups-change-log}

**Settings → Backups & retention → Retention → Change log**  
Level: all tenants. Who: administrators of all tenants.

What is saved in the change log, and for how long. 0 keeps it forever.

| Setting | What it does | Default |
|---|---|---|
| **What to save** | **Changes only**, or **Changes and all syncs**: also syncs and polls that change nothing. Only a superuser can change this. | Changes only |
| **Keep changes for** | Days. | 730 |
| **Keep user and permission changes for** | Days. Kept at least as long as other changes. | 1825 |
| **Keep sync entries for** | Days. | 30 |

More: [How long entries are kept](../features/change-log.md#how-long-entries-are-kept).

### Disk cleanup {#backups-cleanup}

**Settings → Backups & retention → Retention → Disk cleanup**  
Level: all tenants. Who: administrators of all tenants.

Deletes old upgrade files and logs every night and after each upgrade.

| Setting | What it does | Default |
|---|---|---|
| **Upgrade backups to keep** | Backups of the database and of the code. At least 1. | 3 |
| **Delete logs after (days)** | 0 keeps them. | 30 |
| **Clean up now** |  | - |

More: [Housekeeping](../getting-started/backup-restore.md#housekeeping).

## Preferences {#preferences}

In the user menu. `/preferences`

### Appearance {#prefs-appearance}

**Preferences → Display → Appearance**  
Level: you. Who: every user.

Only for this browser. Saved right away.

| Setting | What it does | Default |
|---|---|---|
| **Theme** | Light, dark or system. | System |
| **Show an icon after links** |  | Off |
| **Link color** |  | Empty: the text color |

More: [Display preferences](../features/preferences.md#display-preferences).

### Tables {#prefs-tables}

**Preferences → Display → Tables**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Table density** | Normal or compact. | Normal |
| **Default page size** | 10 to 2000 rows. | 25 |
| **Striped table rows** |  | On |
| **Show filters over the table** | The table keeps its full width. | Off |
| **Show filters when a list opens** |  | On |

More: [Filter rail](../features/table-preferences.md#filter-rail).

### Dates and times {#prefs-dates}

**Preferences → Display → Dates and times**  
Level: you. Who: every user.

**Auto** uses the default of the tenant.

| Setting | What it does | Default |
|---|---|---|
| **Timestamps** | How long ago, or the date and time. | How long ago |
| **Date format** |  | Auto |
| **Clock** |  | Auto |
| **Time zone** | Only needed to see times in another time zone. Not there when the tenant has one zone for everyone. | The zone of your computer |

More: [Whose time zone](../features/preferences.md#time-zones).

### Maps {#prefs-site-map}

**Preferences → Display → Maps**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Space map, IPv4** | The smallest prefix the space map shows. | /31 |
| **Space map, IPv6** | The smallest prefix the space map shows. | /128 |
| **Site map language** | The language of the names on the map. | Auto |

More: [Vector basemap and label language](../features/site-map/tiles.md#vector-basemap-and-label-language).

### Table layouts {#prefs-table-layouts}

**Preferences → Display → Table layouts**  
Level: you. Who: every user.

The tables whose columns you changed.

| Setting | What it does | Default |
|---|---|---|
| **Reset** | The table has the default columns again. | - |

More: [Where your settings live](../features/table-preferences.md#customizing-a-table).

### Picture {#prefs-picture}

**Preferences → Profile → Picture**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Picture** | Shown beside your name. | Your initials |

More: [Avatars](../features/sign-in.md#avatars).

### Working hours {#prefs-working-hours}

**Preferences → Profile → Working hours**  
Level: you. Who: every user.

Shown on your user page and your contact.

| Setting | What it does | Default |
|---|---|---|
| **Hours** | From and to, for each day. | Empty |
| **Time zone** |  | The zone of your computer |

More: [Working hours](../features/people-pages.md#working-hours).

### Task emails {#prefs-task-emails}

**Preferences → Profile → Task emails**  
Level: you. Who: every user.

Which emails you get about tasks.

| Setting | What it does | Default |
|---|---|---|
| **Assigned to me** |  | On |
| **New work for my team** | Your team gets a task that nobody has taken. | On |
| **Comments** | On a task you created, work on or commented on. | On |
| **@mentions** |  | On |
| **Daily list of my tasks** | Every morning, if you have overdue or upcoming tasks. | On |
| **Change sets** | One waits for your approval, or yours is approved or sent back. | On |
| **Site changes** | Sites you look after, all sites you can change, or never. | Sites you look after |
| **Deliveries** | To or from a site you look after, also when late. | On |
| **Problems** | The team answers your report, or a note mentions you. | On |

More: [Personal emails, the bell & @mentions](../features/planning/boards.md#personal-emails-the-bell-mentions).

### Microsoft Teams {#prefs-teams}

**Preferences → Profile → Microsoft Teams**  
Level: you. Who: every user.

Whom Teams mentions when you are on call.

| Setting | What it does | Default |
|---|---|---|
| **Microsoft account** | The address you sign in to Teams with. Only needed when it is not your email address. | Empty |

More: [Microsoft Teams](../monitoring/notifications.md#microsoft-teams).

### On-call calendar {#prefs-oncall-calendar}

**Preferences → Profile → On-call calendar**  
Level: you. Who: everybody who may see on-call teams.

Make a link that shows your turns in Outlook, Google Calendar or Apple Calendar, make a new one, or remove it.

More: [In your own calendar](../monitoring/on-call.md#calendar).

### Navigation {#prefs-navigation}

**Preferences → Menu → Navigation**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Start page** | Where Danbyte opens after you sign in. | Dashboard |
| **Menu style** | Standard or side panel. | Standard |
| **Menu spacing** | Normal or compact. | Normal |
| **Keep only one menu section open** |  | Off |
| **Ask before deleting** |  | On |

More: [Display preferences](../features/preferences.md#display-preferences).

### Sidebar {#prefs-sidebar}

**Preferences → Menu → Sidebar**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Sections and pages** | Hide pages and change the order. Hidden pages still open from a link. | The menu of the tenant |

More: [Sidebar](../features/preferences.md#sidebar).

### Password {#prefs-password}

**Preferences → Sign-in & keys → Password**  
Level: you. Who: every user.

For an account with a password in Danbyte.

| Setting | What it does | Default |
|---|---|---|
| **Current password** |  | - |
| **New password** |  | - |
| **Confirm new password** |  | - |

More: [Changing your own password](../features/sign-in.md#changing-your-own-password).

### Two-factor authentication {#prefs-two-factor}

**Preferences → Sign-in & keys → Two-factor authentication**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Authenticator app or email code** | A second step when you sign in. | Off, unless an administrator requires it |

More: [Two-factor sign-in (MFA)](../features/sign-in.md#two-factor-sign-in-mfa).

### My logins {#prefs-my-logins}

**Preferences → Sign-in & keys → My logins**  
Level: you. Who: every user.

The logins you save for the SSH terminal. The card is there while users can save them.

| Setting | What it does | Default |
|---|---|---|
| **Name** |  | Empty |
| **Kind** | SSH password or SSH key. | SSH password |
| **Username** |  | Empty |
| **Port** |  | 22 |
| **Password** | Or a **Private key** with its **Passphrase**. | Empty |
| **Use first on** | Where this login is offered first: devices, VMs, tags, device roles, device types or sites. | Empty |

More: [Saving one](../features/personal-logins.md#saving-one).

### API tokens {#prefs-api-tokens}

**Preferences → Sign-in & keys → API tokens**  
Level: you. Who: every user.

| Setting | What it does | Default |
|---|---|---|
| **Name** |  | Empty |
| **Tenant** | The tenant the token works in. | - |
| **Changes** | The most the token can do: write live, propose only or read only. | Write live |
| **Can read saved passwords and keys** | Only where the installation allows it. | Off |

More: [API tokens](../access/prove-its-you.md#api-tokens).
