# Enhanced site separation

Big organisations often run **one tenant with many sites**, each with local IT
that runs its own site - and must not touch anyone else's. Enhanced site
separation makes each site behave like a **mini-tenant** for site-scoped
users, while HQ (admins and users with cross-site grants) keeps full
visibility and control.

It's **off by default**. Turn it on under **Settings → Sites & people → Site separation**, for all
tenants or [for one](../features/catalogs-and-settings.md#levels).

It is not needed for local IT that edits only its own site: the permissions
[Local IT per site](local-it.md) makes do that with this mode off.

To show one site's objects in the app without changing what anyone may see,
use the [working site](working-site.md) instead.

## Who counts as "site-scoped"

A user whose write permissions all carry a **sites** limit - the shape the
[Site editor role](../features/permissions.md#site-roles-local-it-in-one-click)
creates. Admins, superusers, and anyone holding an *unscoped* write grant are
never affected by this mode.

## What it changes

With the switch **off**, the write *boundary* is already enforced: a
site-scoped editor can't create, move, or bulk-edit objects into a foreign
site - the server rolls such writes back. The mode adds strictness and
ergonomics on top:

| | Off (default) | On |
|---|---|---|
| Site pickers in forms | offer every site | offer only the user's editable site(s); locked when there's exactly one |
| Referencing another site's objects (a prefix, a device …) as a write target | rejected after save (403) | also rejected at validation (400) - the picker simply doesn't offer them |
| Creating without picking a site | refused (the object would be site-less, which site-scoped users may never write) | the site is filled in automatically for single-site users; IPs inherit their prefix's site |
| Reading other sites | per the user's read grants | **unchanged** - separation fences *writes*, never reads |
| Shared (site-less) objects - e.g. a company-wide supernet | readable, never writable | same |

!!! note "Reads stay open on purpose"
    The common pattern is *"local IT edits their site, sees everything"* -
    the Site editor recipe grants exactly that. Separation doesn't narrow
    reads, so cross-site troubleshooting keeps working. If someone should
    only *see* their own site, give them the **Site viewer** role instead.

!!! note "Read scope is honoured everywhere"
    When a grant *is* site- or tenant-scoped (the **Site viewer** role, or any
    `ObjectPermission` with `sites`/`tenants` set), that scope applies uniformly
    - not just on the primary list and detail pages, but on every secondary
    surface that reaches related rows: global search, a tag's *usage* panel,
    custom-field scope previews, prefix space maps, device topology/traces, the
    site map, generic CSV/JSON imports (including the objects a row *references*
    by name), automation-target deploys, monitoring-engine stats, and audit /
    journal history. A Site-A viewer never sees Site-B rows through a side door,
    and a note can only be attached to an object the author may actually view.

    Rows attached to an object - documents, contact and certificate
    assignments, maintenance impacts, planned changes, task links and Zabbix
    provisioning rules - follow the scope of the object they are attached to,
    with separation on or off. A site-limited user lists, opens, edits and
    deletes only the rows on objects they may view; another site's row is a
    404, even with a grant on the row's own type, and a user who may not view
    the object's type at all sees none of its rows. Creating one needs view on
    the object, and an edit or delete checks the object again. A planned
    create, which names no object yet, stays visible with its task.

    A row the viewer *may* read never names a related row they can't: an IP
    address shows its prefix, device, interface, switch and VM as empty when
    those belong to another site - in the API, the spreadsheet export and the
    context line of a search hit. The same holds for an application flow
    whose other end is another site's address, range or prefix: that end
    reads *Hidden* (no address, DNS name, device or VM) in tables, the
    Application map, the flow diagram and its PDF, and a flow search does
    not match on it. A flow an
    [application requirement](../features/application-flows.md#requirements)
    generated is an ordinary flow with the same rule, and its name reads
    *Hidden* where it names the hidden host - in the API, its picker, the
    export, templates, search, custom-field labels, the change log and the
    requirement's excluded pairs and journal - also once the flow is
    detached or released, until someone renames it. A pair's
    `binding_key`, which names its address and host by id, reads `null`
    there. A support coverage entry in the change log names its device
    as *Hidden* once the device is at a site the reader can't view. The
    requirement itself is a
    tenant-wide catalog the site roles read, its fixed ends hidden the same
    way, and its list of hosts without an address counts the hosts the
    reader can't view without naming them. A cooling intake connected to another site's feed or
    CDU outflow shows its upstream as *Hidden*, an outflow the intakes it
    serves on another site the same way, and a device's cooling path blanks
    the hops the reader can't open. A floor-plan tile linked to another
    site's device, rack, cabinet, panel, feed, cooling source or plan keeps
    its place but reads *Hidden* in the editor, the 3D room, the exports
    and the API, and can't be opened; a site-map marker's device the reader
    can't view is left out of the marker, and the map's cable lines and
    links carry only the cables they may view
    ([floor plans](../features/floor-plans.md#tenancy-permissions-audit),
    [site map](../features/site-map.md#permissions)).

    Counts on catalog objects count only what the reader may view: a
    platform's devices and virtual machines, a device type's or role's
    devices, a manufacturer's device and module types, a rack or cabinet
    role's racks, a status's usage, a region's sites, and the like. So do a
    tag's usage, a contact's or contact role's assignments, a custom-field
    group's fields, the circuits on a provider network, a cluster's or VM
    group's virtual machines, a location's devices, racks, cabinets and
    rooms, a room's devices, racks and cabinets, a
    cabinet's devices, a floor plan's tiles, an L2VPN's VTEPs, a module
    type's interface templates, and the sub-groups of regions, platform
    groups and contact groups. A tenant's sites, prefixes, VLANs and IP
    addresses count the same way, each tenant by the grants held in it, and
    a tenant group counts only the tenants the reader can open. A prefix's
    child prefixes, IP addresses, static routes and DNS records count only
    the ones the reader may view; its utilisation still measures every
    address in it. A VRF's prefixes, VLANs and IP addresses, a shared
    VLAN's prefixes, the VRFs importing or exporting a route target and an
    L2VPN's terminations count the same way. The number on a tab matches the table under it, and says
    nothing about other sites.

## Deliveries between sites

A [delivery](../features/deliveries.md) is the one way a device or part leaves
the sender's own sites: local IT may send to any site of the tenant without
rights there. [**Settings → Sites & people → Deliveries → Every site can send to every other
site**](../reference/app-settings.md#people-deliveries) turns this
off, so sending then also needs change on devices at the destination. A
delivery is a row of both its sites, so people at either side see it.

## Links between sites

A site editor adds, edits and deletes the cables whose ends are all at their
sites. A cable whose ends are at two sites needs both: a site editor
[proposes it](../features/planning.md#links-between-sites), and the other
site's editor or head office accepts it. A proposal is a row of both sites,
so people at either side see it.

## Which rows belong to a site

A row belongs to a site through its own site, or through the object it hangs
off:

- an **IP address** - its own site, else its prefix's. An address inside
  Site B's prefix is Site B's even when the prefix doesn't copy its site onto
  addresses; only an address in a site-less prefix is shared;
- a **service** - its device's or VM's site, else its address's;
- **NAT rules, virtual chassis, site-map markers** - their device's (the
  master's, for a virtual chassis);
- **IP ranges, DHCP scopes** - their prefix's; DHCP reservations and leases,
  their scope's prefix's;
- **VLAN groups** - their site, else their cluster's;
- **circuit terminations** - their own site, else the site of the VM whose
  interface they land on;
- **FHRP group assignments, tunnel and L2VPN terminations** - their
  interface's device or VM (an L2VPN's VLAN, for a VLAN termination);
- **routing rows** - BGP address families, redistributions and IGP
  interfaces, their instance's device or VM; VTEP memberships, their VTEP's
  device;
- **virtual disks, virtual switches** - their VM's, their cluster's;
- **power feeds, cooling feeds** - their power panel's, their cooling
  source's;
- **DNS records and drift, certificate bindings** - their IP address's;
- **config snapshots and state, BMC endpoints, port-utilization rules, Zabbix
  host links and pending changes, virtualization changes** - their device's
  or VM's.

A site-limited grant narrows all of these, for reading and writing. Types
that only *refer* to a site-bound row stay tenant-wide: FHRP groups, wireless
LANs, prefix-list rules, notification channels, virtualization networks and
placement rules, Zabbix connections and adoption rules. Check assignments,
monitoring policies, alert rules and silences follow the object they target,
and cables follow their ends: a site-limited grant writes a cable only when
every end - before and after the edit - is at one of its sites, on every path
that writes one (the cable form, bulk create, routing on a floor plan, a
stack's auto-connect, an applied planned change, a blueprint).

A site limit never writes the tenant itself or its tenant-wide
configuration, even on a grant for every type (`*`): the tenant row (deleting
it would take every other site with it), export templates, webhooks, model
packs, and the PRTG, Zabbix, virtualization, Windows Server, ServiceNow and Catalyst Center
connections.
The grant still reads them. Give those rights with a second grant that has no
site limit.

A grant limited to some tenants likewise never creates a tenant and never
adds, changes or deletes a tenant group; both are organisation-wide. It may
still change the tenants it names.

Circuits, tunnels and L2VPNs are tenant-wide, but their ends are not: a
circuit, tunnel or L2VPN lists only the terminations the reader may view.

## Creating prefixes: your space, or a fresh one

A site editor can create prefixes two ways:

1. **Carve inside your own site's space** - allocate a child of any prefix
   already assigned to your site. This is the normal "here's your /18, subnet
   it however you like" flow.
2. **Stand up a brand-new range that collides with nothing** - a *dark* or
   non-routed subnet (say a private `192.168.50.0/24` for an isolated lab). As
   long as it overlaps **no** existing prefix - not the shared/global space,
   not another site's - it's allowed and stamped to your site.

What you can't do is overlap someone else's space: carving inside the shared
(site-less) supernet, or inside another site's range, is refused with a clear
message. That's what keeps a site's "dark" ranges from colliding with the
global plan.

!!! note "Cleaner errors"
    Trying to create a prefix that already exists, or (in a VRF that rejects
    overlaps) one that partially overlaps another, now returns a plain
    *"already exists"* / *"overlaps …"* message instead of a server error.

## Local vs global catalog entries

Catalogs - tags, device types, module types, manufacturers, statuses, IP
roles, [prefix roles](../features/prefix-crud.md#prefix-roles), VRFs, route targets, custom fields, [zones](../models/zone.md), device
roles, platforms, [device profiles](../features/device-profiles.md#local-and-global-profiles),
[label templates](../features/label-templates.md#local-and-global-templates) and
[blueprints](../features/blueprints.md) - are shared per tenant. Component
templates take the locality of their device or
module type.
With separation **on**, they gain a locality dimension so a site can't "fix"
(break) what every other site relies on:

- Every catalog entry is either **Global** (usable everywhere, badge
  "Global") or **Local - \<site\>** (visible and usable only within that
  site).
- A site-scoped user **sees** global entries plus their own site's local
  ones; other sites' local entries don't exist for them.
- They can **edit or delete only their own local entries** - global entries
  are read-only, and referencing them (a device on a global device type, a
  global tag on a prefix) is always fine.
- Anything they **create** becomes local to their site automatically -
  including device types imported from YAML (and any manufacturers the
  import mints along the way).
- **A local entry stays at its site.** A row at another site, a row of no
  site and a global catalog entry can't name one: the server refuses it on
  create, edit, bulk edit, import, in a change set and through the API, for
  every catalog here, tags and custom fields included ("Core is local to
  site-02."). Moving a device to another site with a local role, platform or
  type on it asks for a replacement. Rows that belong to no site by nature,
  such as circuits and rack types, may name any entry.
- **Rows from before that rule** keep what they have: saving one with the
  value unchanged works, for a site editor too, and the form shows the
  entry's name with **Local to site-02**. The site is left out for a reader
  who may not view it. In the API, the detail answer of such a row carries
  `local_elsewhere`: `{"role_id": {"id", "name", "site"}}`.
- **Promote / re-home**: tenant-wide editors (HQ, admins) can promote a good
  local entry to global, or make a global one local to a site with **Make
  local**, from the entry's detail page. While other sites use the entry it
  stays global: the dialog lists those sites with how many objects each has,
  and offers **Make a local copy** where the catalog has one. In the API,
  `POST /api/<catalog>/{id}/assign-site/ {site_id}` then answers 400 with
  the list under `used_elsewhere`, and
  `GET /api/<catalog>/{id}/used-elsewhere/?site=<site id>` gives it
  beforehand. An entry that itself names a local one, such as a platform of
  a local manufacturer, goes only where that one is usable. The entry must belong to the active tenant and the site to
  the entry's tenant. A legacy tag with no tenant (shared by every tenant)
  is a superuser's to promote, and is never tied to one tenant's site.
- **Local copies**: to change a global device or module type, a site copies
  it to the site and changes the copy. Head office sees what the copy
  changed and can promote it or merge it back
  ([local copies](../dcim/device-catalog.md#local-copies)).
- **Make a local copy**: a global device role, platform, device profile or
  label template a site can't change offers **Make a local copy** on its
  page: a copy local to the site, named "\<name\> (\<site\>)" until renamed,
  with the original's settings, tags and custom fields. A reference the site
  can't use - another site's local manufacturer, tag or role - is left empty
  on the copy. The site's people pick the copy from then on; head office can
  promote it later (`POST /api/<catalog>/{id}/copy/ {site_id, name?}`, the
  sites offered from `GET …/copy-sites/`).
- **Forms**: an add form shows **Scope** - the user's own site preselected
  for a site editor (locked when they have one), **Global** first for head
  office. Lists show the **Scope** column; a global entry a site editor
  can't change reads **Read only** on its page and offers **Make a local
  copy** where Edit would be. The role and platform pickers in device and VM
  forms offer global entries and the device's site's own, its own listed
  first under **Local - \<site\>**; the API takes `?usable_at=<site id>` for
  the same filter on these catalogs and the other local ones.
- VLANs use their existing *site* field as locality: HQ pushes site-less
  (shared) VLANs everyone can read; sites create their own.

With separation **off**, the locality stamp is kept but not enforced -
catalogs behave tenant-wide exactly as before.

The [site roles](../features/permissions.md#site-roles-local-it-in-one-click)
read the catalogs their objects use, a silo editor and a viewer included: with
separation on, global entries and their own sites' local ones; with it off,
the tenant's whole catalog. Catalogs without locality - rack and cabinet
types, platform groups, applications and the like - read tenant-wide either
way.

A device profile local to a site goes only on that site's devices and VMs,
and names only global rows or its site's own (parent, platform, tags, custom
fields); a global profile names only global ones. A label template's device
types and roles follow the same rule, and its **default** flag is per scope:
a site's local default comes first in that site's print menu, the global one
stays head office's.

Export templates stay tenant-wide and read-only to site-limited users. A
template is code that renders with the rights of whoever runs it - head
office, or an automation runner's token - and its output goes back to the
site as a pushed config, the drift view's intended config or a stored config
version. A template a site could write would read other sites' data through
someone else's render, so export (config) templates are not local.

!!! warning "Tags are tenant-scoped now (independent of this mode)"
    Tags used to live in one global table - every tenant saw every other
    tenant's tag names. Tags now belong to the tenant that created them; a
    migration assigned existing tags to the tenant(s) using them (cloning a
    tag that several tenants shared). Old, never-used tags remain visible to
    all tenants but only a superuser can edit or delete them; pickers mark
    them with a `global` chip.

    A tag name exists once among what a tenant sees - its tags, its sites'
    local tags and the global ones (case ignored) - so a site-local tag can't
    reuse a tenant-wide or global tag's name. Older same-name pairs are
    resolved with **Merge into…** on the Tags list, which only merges into a
    tag of the same site, a tenant-wide tag or a global one
    ([details](../features/tags-and-custom-fields.md#unique-names)).

## Names of colleagues

**Settings → Sites & people → Site separation → Users can see the names of** decides whose
names a person gets. It works with separation on or off, as the installation-wide
default or for one tenant.

- **Everyone in the tenant** (the default).
- **Users of the same site.** Local IT sees the people who have rights at
  one of their own sites. Everyone else is **Another user** with a grey icon:
  no name, picture, address or id, on the page or in the API.

With the second choice, these people still see **every** name:

- superusers and administrators;
- anyone with rights in the whole tenant: a permission without a site limit on
  something that belongs to a site, such as devices or prefixes. This is what
  head office has;
- anyone who may **view users**. To let one person or a group of local IT see
  all names, give them a permission with *view* on *Users*. It also lets them
  open the users list, with addresses.

And everybody sees the names of:

- themselves, and the people with rights in the whole tenant, so local IT knows
  who at head office to ask;
- the people they work with. That is everyone on a **task** you made or are
  assigned to, on a **change set** you made or worked on (who submitted,
  approved, reviewed, merged and undid it too), and the sender, the responsible
  person and whoever closed a **delivery** you are part of. Somebody you work
  with is named everywhere, not only on that task;
- the **contacts** assigned to one of their sites.

A person who has no rights at any site, and none in the whole tenant, shares a
site with nobody. They see the names above, and local IT sees them as Another
user. Rights through a group count like rights of your own.

A name you see leads to [that person's page](../features/people-pages.md);
*Another user* doesn't. **User pages**, on the same card, turns the pages
off for everybody but administrators.

What to expect:

- Pickers, mentions and search offer only the people you see. To put somebody
  from another site on a task, ask somebody who sees them.
- Filtering, sorting or searching by a name you do not see finds nothing, as if
  the person did not exist. Counts of rows stay right.
- A hidden person on a task, a planned change, a delivery or an agreement stays
  on it when you save. An import leaves cells that say *Another user* alone.
- A [custom field](../features/tags-and-custom-fields.md) that holds a hidden
  person reads *Another user*, also in the API and in templates. Sending that
  text back keeps the person in place.
- When an account is deactivated or deleted, its
  [contact](../features/contacts.md#people-as-contacts) stays hidden from those
  who could not see the person. Contacts whose account went before this version
  can't be told apart from plain ones and stay visible.
- The [change log](../features/change-log.md) keeps every name. Administrators
  and head office read it whole.
- A picture is refused to somebody who may not see its person, also by its
  address.
- A name kept without an account (somebody whose account was deleted) reads
  Another user for local IT.

Not covered, because Danbyte cannot know who is meant or who reads it:

- text people type: a name in a note, a description or a contact that is not
  linked to an account. A mention (`@name`) reads Another user;
- messages to a shared channel or mailbox and [webhooks](../features/webhooks.md).
  The alert messages and the daily digest leave names out when this is on.

## Rollout notes

- The tenant override is its own group - overriding separation does **not**
  detach the tenant from the defaults of anything else.
- Flipping the switch off restores the default behaviour exactly; nothing is
  migrated either way.
- The companion switch **"Site administrators can change settings of their site"**
  unlocks the level of the site on [**Settings → Email → Delivery → Mail server**](../reference/app-settings.md#email-server): local IT overrides
  their site's mail relay (more groups later). A *site admin* is a site editor of that site, or
  anyone holding a `sitesettings` permission scoped to it - grantable to
  users or groups, so you can build a "Site X admins" group. Tenant admins
  can always edit any site's settings. Site alerts about that site's objects
  then use the site relay; sign-in codes and digests stay tenant-level.
