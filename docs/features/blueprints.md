---
icon: lucide/drafting-compass
---

# Blueprints

A blueprint describes a site's worth of racks, devices, interfaces,
cabling, VLANs, prefixes and IP addresses once, with a few settings. You
deploy it at a site, and it makes all of it in one go: all or nothing,
recorded as one deployment, every change log entry saying which blueprint
made it.

Blueprints live under **Organization → Work → Blueprints**. A blueprint is
global to the tenant, or local to one site, like other
[catalogs](../access/site-separation.md#local-vs-global-catalog-entries).

A blueprint can also pick the next free prefix, address or VLAN ID, use
objects already at the site (a core switch to cable to, a parent prefix),
and adopt an object that is already there instead of failing on it. See
[Picking free values](#picking-free-values),
[Existing objects](#existing-objects) and [Adopting](#adopting-what-is-there).
A blueprint can [include other blueprints](#includes), such as one
wiring closet per floor.
What a deployment made can be [removed](#removing-a-deployment), a
deployment can be [staged as a planned change](#staging-a-deployment), and
[compared](#compare) with its blueprint.

## Writing a blueprint

**Add blueprint** opens a form with a name, a description and the body,
written in the [Builder](#builder-and-yaml) or as YAML. The body is checked
as you type: a problem is underlined on its line, and
under the editor the form says what the blueprint makes (*Makes 1 rack ·
2 devices · asks 3 settings*). Saving runs the same check. With site
separation on, **Scope** picks Global or one of your sites, as for other
local catalogs; on edit it shows the blueprint's scope, changed with
**Promote to global** on its page.

Every save that changes the body raises the version (*v1*, *v2*, …) and
keeps that body in the blueprint's [versions](#versions). When editing,
**Version note** says what changed. Each deployment keeps a copy of the
body it used, so changing or deleting a blueprint never changes what a
deployment says it did.

The body has two parts: `parameters`, the settings the person deploying
fills in, and `objects`, what to make, in order.

```yaml
parameters:
  switches: {type: integer, label: Access switches, default: 2, min: 1, max: 8}
  model:    {type: object, object: devicetype, label: Switch model}
  mgmt:     {type: prefix, label: Management prefix, default: 10.0.0.0/24}
  gw:       {type: ip, label: Switch 1 address, default: 10.0.0.10/24}
  uplinks:  {type: boolean, label: Cable the uplinks, default: true}

objects:
  - rack: {ref: r1, name: "{{ site.short_name }}-R1", role: network, u_height: 42}
  - device:
      ref: "sw{{ index }}"
      count: "{{ switches }}"
      name: "{{ site.short_name }}-SW{{ index:02 }}"
      device_type: "{{ model }}"
      role: access-switch
      rack: r1
      position: "{{ index }}"
      face: front
  - interface: {device: sw1, name: Vlan10, type: virtual}
  - cable:
      when: "{{ uplinks }}"
      a: {device: sw1, port: Gi1/0/48}
      b: {device: sw2, port: Gi1/0/48}
      type: cat6
  - vlan: {ref: users, vid: 10, name: users}
  - prefix: {ref: mgmt, prefix: "{{ mgmt }}", vlan: users}
  - ip: {address: "{{ gw }}", prefix: mgmt, interface: {device: sw1, name: Vlan10}}
```

### Parameters

Each parameter has a `type`, and optionally `label`, `help`, `default` and
`required`. At most 50.

`help` is shown under the setting in the wizard. It can name other settings
as `{{ name }}`, filled in as they are typed: with `help: "Network
10.{{ base }}.0.0/16"`, a base of 5 shows *Network 10.5.0.0/16*. A picked
object, or a setting not filled in yet, shows `…`.

| Type | Takes | Extra keys |
|---|---|---|
| `text` | any text | `min_length`, `max_length`, `pattern` (the whole value must match; a [slow one](../reference/settings.md#pattern-deadline) is refused) |
| `integer` | a whole number | `min`, `max` |
| `boolean` | yes or no (default no) | |
| `choice` | one of a list | `choices` |
| `prefix` | a prefix, `10.0.0.0/24` | |
| `ip` | an address with its mask, `10.0.0.1/24` | |
| `object` | a catalog row, or an object at the site | `object`: `devicetype`, `devicerole`, `platform`, `rackrole`, `racktype`, `vlangroup` or `vrf`; or `device`, `vlan` or `prefix` |

An `object` parameter is always required, and offers only the rows the
person deploying may view, global or local to the target site. A `device`
is one at the target site; a `vlan` or `prefix` one at the site or without
a site.

### Objects

Each entry in `objects` is one kind with its fields. A field a kind does not
know is an error.

| Kind | Fields (required in bold) |
|---|---|
| `rack` | **`name`**, `role`, `rack_type`, `status`, `u_height`, `facility_id`, `description` |
| `device` | **`name`**, **`device_type`**, **`role`**, `platform`, `status`, `rack`, `position`, `face`, `description` |
| `interface` | **`device`**, **`name`**, **`type`**, `description`, `enabled`, `mtu`, `mgmt_only` |
| `cable` | **`a`**, **`b`**, `type`, `status`, `color`, `length`, `length_unit`, `label`, `description` |
| `vlan` | **`vid`** or **`from`**, **`name`**, `group`, `status`, `description` |
| `prefix` | **`prefix`** or **`from`** with **`length`**, `vrf`, `vlan`, `status`, `role`, `description` |
| `ip` | **`address`** or **`from`**, `prefix`, `interface`, `status`, `role`, `dns_name`, `description` |

`rack`, `device`, `interface`, `vlan`, `prefix` and `ip` also take
`adopt: true` (see [Adopting](#adopting-what-is-there)).

- **`ref`** names an entry so later entries can point at it: a device's
  `rack`, an interface's `device`, a prefix's `vlan`, an address's `prefix`,
  and cable ends. Refs are unique in the blueprint. Any of them can name an
  object already at the site instead (see [Existing objects](#existing-objects)).
- **Catalog fields** (device type, role, platform, status, rack role and
  type, VLAN group, VRF, IP role) take an `object` parameter, or a slug - a
  device type's model, a VRF's or rack type's name. It must match exactly
  one row the person deploying may view, global or local to the site.
- **Cable ends** are `{device: <ref>, port: <name>}`, with `kind` when the
  port is not an interface (`front_port`, `rear_port`, `console_port`,
  `console_server_port`, `power_port`, `power_outlet`). The port can come
  from the device type's templates or from an `interface` entry.
- **An IP address** sits in a prefix the blueprint makes: the one its
  `prefix` names, or else the most specific one that holds it. If the
  site's gateway policy already gave that prefix the same address, the
  blueprint takes it over (adding the interface, DNS name and description)
  instead of refusing, so a router can be its own prefix's gateway.
- **`count`** (0 to 128) repeats an entry, with `{{ index }}` counting from 1.
  **`when: "{{ flag }}"`** or `"{{ not flag }}"` keeps or drops an entry.
- Devices get their interfaces and other ports from their device type, as
  on the Add device form.

A blueprint makes at most 500 objects. The body is at most 64 KB.

### Placeholders

`{{ name }}` puts a parameter in. `{{ name.name }}` and `{{ name.slug }}`
read an object parameter. `{{ index:02 }}` pads the counter to two digits.

The target site and location are `site` and `location`:

| Placeholder | Value |
| --- | --- |
| `{{ site.name }}` | The site's name, e.g. *København HQ* |
| `{{ site.code }}` | The site's short name, e.g. *KBH*; empty when not set |
| `{{ site.short_name }}` | The short name when set, else the name |
| `{{ location.name }}`, `.code`, `.short_name` | The same for the location; empty when none is picked |
| `{{ location.slug }}` | The location's slug |

Use `{{ site.short_name }}` to build names, so a device at *København HQ*
with the short name *KBH* is called `KBH-SW01`, not `København HQ-SW01`.
Set the short name on the site's or location's form. `.code` and
`.short_name` exist only on `site` and `location`. A field that is just
one placeholder keeps the value's type, so `position: "{{ index }}"` is a
number. Nothing else is evaluated: there are no expressions, filters or
loops, and an unknown name is an error.

The YAML is read safely: anchors, aliases and tagged values are refused,
and so are numbers such as `.nan` and `.inf` and characters no text can hold. The
message names the line.

### Picking free values

Instead of a fixed value, a prefix, an address or a VLAN can take the next
free one with `from`:

| Entry | `from` | Picks |
|---|---|---|
| `prefix` (with `length`) | a prefix's `ref`, a CIDR, or a `prefix` parameter | the lowest free `/length` inside it |
| `prefix` (with `length`) | `{status: container}` or `{tag: <slug>}` | the same, in the first prefix at the site with that status or tag that has room |
| `ip` | a prefix's `ref`, a CIDR, or a `prefix` parameter | the next free address in it, with its mask |
| `vlan` | `{group: <slug>}`, `{range: "100-199"}` or both | the lowest free VID in the group's range, or among the site's VLANs without a group |

```yaml
parameters:
  supernet: {type: object, object: prefix, label: Allocate from}

objects:
  - vlan: {ref: users, name: users, from: {range: "100-199"}}
  - prefix: {ref: net, from: "{{ supernet }}", length: 24, vlan: users}
  - ip: {from: net, description: printer}
```

A new prefix goes in its parent's VRF. An address follows the prefix's own
rules: allocation ranges when it has them, never the network or broadcast
address, and never one taken in the VRF. The site's gateway policy runs
first, so a new prefix's `.1` is already its gateway and the next free
address is `.2`.

Picking uses the same free-space code and lock as **Allocate** on a prefix,
so two deployments, or a deployment and someone allocating by hand, never
get the same block.

### Existing objects

A field that takes a ref can name an object already at the site with
`existing`, by name or with an `object` parameter:

| Field | `existing` names |
|---|---|
| a device's `rack` | a rack at the site, by name |
| an interface's `device` | a device at the site, by name |
| a prefix's `vlan` | a VLAN at the site or without a site, by VID or name |
| an address's `prefix`, a `from` | a prefix at the site or without a site, by CIDR |
| a cable end | `{existing: {device: <name>, port: <name>}}`, with `kind` as usual |
| an address's `interface` | `{existing: {device: <name>, name: <interface>}}` |

```yaml
parameters:
  core:  {type: object, object: device, label: Core switch}
  model: {type: object, object: devicetype, label: Switch model}

objects:
  - device: {ref: sw1, name: "{{ site.short_name }}-SW09", device_type: "{{ model }}", role: access-switch}
  - cable:
      a: {device: sw1, port: Gi1/0/48}
      b: {existing: {device: "{{ core }}", port: Te1/1/1}}
```

Only objects the person deploying may view, in the tenant, at the target
site, are found. A name that matches none, or more than one, is an error on
that entry; use a parameter to pick one.

Cabling an existing device's port, adding an interface to it, or giving one
of its interfaces an address changes that device, so it needs *change* on
that device as well. The review lists each existing object once, marked
**Existing** when it is only used (a parent prefix, a rack) or **Changed**,
with one line for each change (*Te1/1/1 cabled to KBH-SW01 Gi1/0/48*).

### Adopting what is there

An object that already exists is an error by default: *VLAN 99 already
exists here*. When the object with the same identity is already at the
site, the review offers **Adopt** on that row. An adopted object is left
exactly as it is, later entries can use it, and the deployment records it
as adopted. `adopt: true` on an entry adopts it whenever it exists, and
makes it when it does not.

| Kind | The same object is |
|---|---|
| `rack`, `device` | the same name at the site |
| `interface` | the same name on its device |
| `vlan` | the same VID in its group, else among the site's VLANs without a group |
| `prefix` | the same CIDR in the same VRF, at the site or without a site |
| `ip` | the same address in its prefix's VRF |

### Includes

An `include` entry makes everything another blueprint makes, as part of
this one:

```yaml
objects:
  - include:
      blueprint: access-closet    # the slug of the blueprint to include
      as: "closet{{ index }}"    # the name its objects go by here
      count: 2
      version: 3                  # optional: leave out for its current version
      values: {closet: "IDF{{ index }}"}
```

- **`blueprint`** is the slug of a blueprint you may view, global or local
  to the target site. A global blueprint includes only global ones; a local
  one also includes blueprints local to its own site.
- **`version`** pins a saved [version](#versions). Without it the included
  blueprint's current version is used. The review says which (*closet1 -
  Access closet v4*).
- **`values`** fills in the included blueprint's settings, with
  placeholders from this one's. Its defaults apply to the rest; a required
  one left out is an error on the include. An `object` setting takes an
  object setting of this blueprint of the same kind, like `"{{ core }}"`.
- **`as`** names the include (letters, digits, `-` and `_`). Its refs read
  as `as.ref` in later entries: `{device: closet1.sw1, port: Gi1/0/48}`.
- **`count`** and **`when`** work as on any entry.

Includes nest up to three deep. A blueprint that includes itself, directly
or through another, is refused with the chain (*Includes go round: campus →
access-closet → campus*). The 500-object limit counts everything the
includes make; each body keeps its own 64 KB limit. One blueprint includes
at most 50 different blueprints (1 MB of YAML together), and its includes
expand to at most 2,000 entries and copies, also ones that make nothing. A problem inside an
included blueprint shows on the include entry.

The review groups each include's objects under it, folded. Deploying needs
*deploy* on this blueprint only, *view* on each included one, and *add* on
what they make. The deployment keeps the included bodies and versions it
used, so [Compare](#compare), [Remove](#removing-a-deployment) and a
[staged apply](#staging-a-deployment) work from what was deployed even
after an included blueprint changes or is deleted. A staged apply checks
again that each included blueprint is there and that you may view it.

A blueprint's Overview lists the blueprints that include it under **Used
by**. Changing a blueprint's scope (Promote to global, a new site) checks
its includes again. The Builder offers only the blueprints this one may
include.

### Builder and YAML

The **Contents** of the form switch between **Builder** and **YAML**. Both
edit the same body; the form remembers which one you used last.

- **Settings** lists the parameters: name, type, label, default, required,
  help, and the keys only that type takes (pattern, min and max, choices, the
  object it picks). **Add setting** adds a text setting.
- **Objects** lists the entries in order, each with its kind's fields.
  **Add object** adds one of a kind, already pointing at the entries before
  it: a new device sits in the last rack, a new prefix on the last VLAN.
  Reference fields offer the refs of earlier entries, catalog fields the
  settings that pick that kind of object, and **When** the yes/no settings.
  Move entries up and down; order matters, since an entry can only point at
  earlier ones.
- **Add object → Include a blueprint** adds an [include](#includes): pick
  the blueprint and a version (or *Current*), name it with **As**, and fill
  in its settings. An empty setting takes its default.
- The server's check runs as you edit, and its problems show on the entry or
  setting they belong to.

The fields come from the same key lists as the check, so a field the schema
knows always has a box. An entry the Builder can't show as a form (an
unknown kind or field, a list where a value goes) is kept as it is, marked
**Edit in YAML**, and saved unchanged.

The Builder writes the YAML itself, so comments in the YAML are dropped
once you change something in the Builder. If the YAML doesn't read at all,
the Builder says where and sends you back to fix it.

The [in-app assistant](assistant.md#asking-it-for-a-blueprint) can also
write a blueprint: it checks the YAML with the same check, then saves it or
shows it to paste. It never deploys.

## Versions

The **Versions** tab on a blueprint lists every saved version, newest first:
the number, when and by whom, the note, and how many deployments used it.

- **View** shows a version's YAML.
- **Compare** shows the line differences between two versions;
  **Compare to latest** on a row starts there.
- **Restore** saves that version's YAML as a new version (*Restored v2*).
  Nothing is lost: the version it replaces stays in the list. Restoring
  needs *change* on the blueprint, and the body goes through the same check
  as a save, with the change log entry reading *Restored v2*.

A deployment's page names the saved version its body is. When the body it
used matches no saved version (a blueprint changed before versions were
kept), it says *Not a saved version*; its own copy of the YAML is still on
its YAML tab. Upgrading to 0.22 keeps each blueprint's current body as its
current version, and the body of each older version a deployment used.

## Save as blueprint

**Save as blueprint** in a site's **More** menu (or **Save a site** on the
Blueprints list, which asks for the site) turns what is at a site into a
blueprint body. Tick what to take along:

| Kind | Taken |
|---|---|
| Racks | Name, role, rack type, status, height, facility ID |
| Devices | Name, type, role, platform, status, rack, position and face |
| Interfaces | Only those added beyond the device type's templates |
| Cables | Between two captured devices, one port at each end |
| VLANs and prefixes | Those of the site; a prefix keeps its VRF and VLAN |
| IP addresses | On a captured interface, or the prefix's gateway |

Names that start with the site's short name, or its name, become
placeholders: at a site with the short name *KBH*, `KBH-SW01` is saved as
`{{ site.short_name }}-SW01`, and deploying it at *AAR* makes `AAR-SW01`.
Device types are named by model and roles by slug; tick **Ask for device
types and roles when deploying** to turn each into an `object` setting
instead, for sites whose catalog differs.

**Open in editor** opens the body in **Add blueprint** to review and name;
nothing is saved until **Create**. Only what you may view is read. A site
with more than 500 objects to take is refused: untick some kinds. What
can't be captured (a cable to another site, a port the device type doesn't
have) is left out, and the editor says so.

## Import and export

**Export → YAML file** on a blueprint downloads it as `<slug>.yaml`: the
body with a short header of comment lines, so the file also pastes into the
editor as it is.

```text
# Danbyte blueprint
# name: Branch office
# version: 3
# description: One rack, a router and a switch.
```

**Import** on the Blueprints list adds a blueprint from such a file. The
name comes from the header (or the file name) and can be changed first.
The body goes through the same check as **Add blueprint**; when it fails,
**Fix in editor** opens it there. The file is read as YAML with the same
safe loader as every body, and nothing in it is run. Files are at most
68 KB. With site separation on, **Scope** picks Global or one of your
sites, as for other local catalogs; a site editor with one site gets it
preselected. Importing needs *add* on blueprints, and the new blueprint's
first version notes *Imported from a file*.

## Examples

Each one can be pasted into **Add blueprint** as it is. Slugs such as
`router` or `access-switch` must match roles in your own catalog, so change
them to yours first. Pick device types when you deploy.

### Small branch office

One rack, a router and a switch cabled together, a management VLAN and its
prefix, and the router's address on it. The site's short name names
everything.

```yaml
parameters:
  router: {type: object, object: devicetype, label: Router model}
  switch: {type: object, object: devicetype, label: Switch model}
  mgmt:   {type: prefix, label: Management prefix, default: 10.20.0.0/24}
  gw:     {type: ip, label: Router address, default: 10.20.0.1/24}

objects:
  - rack: {ref: rack, name: "{{ site.short_name }}-R1", u_height: 12}
  - device:
      ref: rtr
      name: "{{ site.short_name }}-RTR01"
      device_type: "{{ router }}"
      role: router
      rack: rack
      position: 10
      face: front
  - device:
      ref: sw
      name: "{{ site.short_name }}-SW01"
      device_type: "{{ switch }}"
      role: access-switch
      rack: rack
      position: 8
      face: front
  - interface: {device: rtr, name: Vlan99, type: virtual}
  - cable:
      a: {device: rtr, port: Gi0/1}
      b: {device: sw, port: Gi1/0/48}
      type: cat6
  - vlan: {ref: mgmt_vlan, vid: 99, name: "{{ site.short_name }}-mgmt"}
  - prefix: {ref: mgmt, prefix: "{{ mgmt }}", vlan: mgmt_vlan}
  - ip: {address: "{{ gw }}", prefix: mgmt, interface: {device: rtr, name: Vlan99}}
```

The port names `Gi0/1` and `Gi1/0/48` come from the device types' templates.
If your models name their ports differently, change them here.

### A wiring closet

Up to twelve access switches in one rack, each uplinked to its own port on a
core switch. `count` repeats an entry and `{{ index }}` numbers the copies, so
switch 3 goes in U3 and is cabled to the core's port 3.

```yaml
parameters:
  closet:   {type: text, label: Closet name, required: true}
  switches: {type: integer, label: Access switches, default: 4, min: 1, max: 12}
  core:     {type: object, object: devicetype, label: Core switch model}
  access:   {type: object, object: devicetype, label: Access switch model}

objects:
  - rack: {ref: rack, name: "{{ site.short_name }}-{{ closet }}", u_height: 42}
  - device:
      ref: core
      name: "{{ site.short_name }}-{{ closet }}-CORE"
      device_type: "{{ core }}"
      role: core-switch
      rack: rack
      position: 40
      face: front
  - device:
      ref: "sw{{ index }}"
      count: "{{ switches }}"
      name: "{{ site.short_name }}-{{ closet }}-SW{{ index:02 }}"
      device_type: "{{ access }}"
      role: access-switch
      rack: rack
      position: "{{ index }}"
      face: front
  - cable:
      count: "{{ switches }}"
      a: {device: "sw{{ index }}", port: Gi1/0/48}
      b: {device: core, port: "Gi1/0/{{ index }}"}
      type: smf
```

### Office VLANs, guest network optional

No devices: the VLANs and prefixes a new office gets. The guest network is
made only when the box is ticked, and the status applies to every prefix.

```yaml
parameters:
  base:   {type: text, label: Second octet, required: true, pattern: "[0-9]{1,3}"}
  guest:  {type: boolean, label: Guest Wi-Fi, default: true}
  status: {type: choice, label: Status, choices: [active, reserved], default: reserved}

objects:
  - vlan: {ref: users, vid: 10, name: users}
  - vlan: {ref: voice, vid: 20, name: voice}
  - vlan: {ref: guest, vid: 30, name: guest, when: "{{ guest }}"}
  - prefix: {prefix: "10.{{ base }}.10.0/24", vlan: users, status: "{{ status }}"}
  - prefix: {prefix: "10.{{ base }}.20.0/24", vlan: voice, status: "{{ status }}"}
  - prefix:
      when: "{{ guest }}"
      prefix: "10.{{ base }}.30.0/24"
      vlan: guest
      status: "{{ status }}"
      description: Guest Wi-Fi, internet only
```

### Access closet on an existing core

One access switch, uplinked to a port on the site's core switch, with a
users VLAN, its prefix carved from a supernet you pick, and the switch's
address. The VID, the prefix and the address are the next free ones; the
review shows what it picked, and the core switch is marked changed.

```yaml
parameters:
  core:     {type: object, object: device, label: Core switch}
  uplink:   {type: text, label: Core port, default: Te1/1/1}
  supernet: {type: object, object: prefix, label: Allocate from}
  access:   {type: object, object: devicetype, label: Access switch model}

objects:
  - device:
      ref: sw
      name: "{{ site.short_name }}-SW01"
      device_type: "{{ access }}"
      role: access-switch
  - interface: {device: sw, name: Vlan10, type: virtual}
  - cable:
      a: {device: sw, port: Gi1/0/48}
      b: {existing: {device: "{{ core }}", port: "{{ uplink }}"}}
      type: smf
  - vlan: {ref: users, name: "{{ site.short_name }}-users", from: {range: "100-199"}}
  - prefix: {ref: net, from: "{{ supernet }}", length: 24, vlan: users}
  - ip: {from: net, interface: {device: sw, name: Vlan10}}
```

### Two wiring closets on one floor

The [wiring closet](#a-wiring-closet) above, saved with the slug
`wiring-closet`, included twice, and the two cores cabled together.

```yaml
parameters:
  core:   {type: object, object: devicetype, label: Core switch model}
  access: {type: object, object: devicetype, label: Access switch model}

objects:
  - include:
      blueprint: wiring-closet
      as: "idf{{ index }}"
      count: 2
      values:
        closet: "IDF{{ index }}"
        switches: 2
        core: "{{ core }}"
        access: "{{ access }}"
  - cable:
      a: {device: idf1.core, port: Gi1/0/47}
      b: {device: idf2.core, port: Gi1/0/47}
      type: smf
```

## Deploying

**Deploy blueprint** is on the Blueprints list, on a blueprint's page, on the
Blueprint deployments list, and on a site's page. The wizard leaves out any
step with nothing to ask:

1. **Blueprint** - which one. Skipped when opened from a blueprint.
2. **Where** - the site, and optionally a location. It is filled in from the
   page you came from, a local blueprint's own site, your only site, or your
   working site.
3. **Settings** - the parameters, filled in with their defaults. Skipped
   when the blueprint has none.
4. **Review** - every object, grouped by kind (and under its
   [include](#includes), folded), with what it will be: a
   device's type, role and rack position, a cable's two ends. Each is
   marked **New**, **Adopted**, **Existing** or **Changed**, with a line
   saying why. A problem is shown on the object it belongs to; a clash with
   an object that could be adopted has an **Adopt** button. Values picked
   for you are listed first under **Picked for you**: type a free value of
   your own over any of them (a prefix of the entry's `length`), or
   **Pick for me** to go back. **Checks** and **Parts** come with it:
   see [Parts and checks](#parts-and-checks). Nothing has been made yet.

**Apply** makes everything. When the review has rack warnings, Apply asks
once, naming them; they never stop it. The last screen links to each object made and
to the deployment. **Stage as planned**, beside it, makes nothing yet: see
[Staging a deployment](#staging-a-deployment).

The review is a real dry run: each object goes through the same checks as
adding it by hand - your rights on that kind of object at that site, its
form's rules, unique names, rack space - and then everything is undone.
Apply runs the same steps again and keeps them.

### Parts and checks

The review counts what the blueprint makes and checks the racks it fills.

**Parts** lists the device types (manufacturer, model, how many, U each and
in total), the racks by rack type (or height when a rack has none), and the
cables by type and length. Only objects the blueprint makes are counted: an
adopted or existing object needs nothing bought. **Copy CSV** and
**Download CSV** take the list as it is shown. There are no prices. A
deployment's page shows the same list, as it was when it was applied (or
staged).

**Checks** reads, inside the dry run, the same figures a rack's page shows:
for every rack the blueprint makes, and every existing rack it puts a
device in, so the review says what the rack page will say after apply. One
row per rack, a badge per check:

| Check | Warning when |
|---|---|
| Space | No free U is left in the rack |
| Power | The draw is over the rack's power budget, or else its feeds or PDUs |
| Cooling | The heat is over the rack's cooling capacity, or else its cooling feeds |
| Weight | The device types' weight is over the rack's max weight |

Where a figure is missing, an info line says so, once per check: *No power
budget or supply; no power figures for 3 device types*. It never shows as
fine. A rack you can't view gets no figures, only *a rack you can't see*.
A clash in position, or a device off the end of the rack, is still a
problem on the device's own row and holds Apply back. Warnings do not:
Apply asks once and goes ahead. Apply works the checks out again and
returns them, but they are not part of the conflict check.

For example, an access closet that puts two switches of 3.6 kW each into
the existing rack R1, which has a 6 kW power budget and no max weight:

| Rack | | |
|---|---|---|
| R1 | Power (warning) | Power 7.2 kW of 6.0 kW |
| | Weight (info) | No max weight |

| Kind | Part | Size | Count | Total U |
|---|---|---|---|---|
| Device | Cisco C9300 | 1 U | 2 | 2 |
| Cable | CAT6 | 2 m | 2 | |

### When something changed

Apply only goes through if nothing the review read has changed since: the
blueprint, the values, the site and location, every catalog row and
existing object it uses, the values picked for you, and the objects it
adopts. Apply picks again under the allocation lock; if a block or address
was taken in the meantime, it says so. If something changed, or an object
fails on the way, nothing is made: the wizard says what changed and shows
the fresh review. Apply that one, or go back and
fix what it names. **Check again** reviews anew at any time.

## Deployments

**Blueprint deployments** (from the Blueprints list, or a blueprint's
Deployments tab) lists each deployment: the blueprint and version, the site,
what it made, who and when. A deployment made from an older version than the
blueprint's current one shows a **vN available** badge. A deployment's page shows its settings, links to
every object it made, adopted or changed (an object since deleted is marked
so; one you may not view is not named), its parts list, and the YAML it used.

Every change log entry written by a deployment reads *Deployed from blueprint
Branch v3 (deployment #12)*.

A deployment has a state: **Planned** (staged, nothing made yet),
**Applied** (its objects were made) or **Removed** (what it made was
deleted). A deployment is never deleted; a removed one stays as the record.

A device, rack, VLAN, prefix or IP address a deployment made shows **Part
of** *Branch #12* in its page header, linking to the deployment.

### Staging a deployment

**Stage as planned** in the wizard's Review records the deployment as a
[planned change](planning.md#planned-changes) instead of making it. It asks
for the planned change's title, date, responsible person and, optionally, a
task, like any planned change. The deployment is listed as **Planned**, and
the change waits on the [Planned](planning.md#planned) list and the site's
Planning tab.

Applying that change (**Apply** on it, or [Apply several](planning.md#apply-several))
runs the blueprint then, with the YAML and settings that were reviewed,
including values typed over a pick and objects chosen to adopt - a
later edit of the blueprint does not change what was planned. It goes
through every check of Deploy for the person applying: *deploy* on the
blueprint at the site, *add* on each kind of object, names still free. If
anything fails, nothing is made and the change stays open. **Cancel** or
delete the change and the planned deployment goes with it.

A deployment is staged as **one** planned change, not one per object: its
objects point at each other (a cable to a device that does not exist yet),
and a planned change of its own can only point at objects that exist.

### Removing a deployment

**Remove deployment** on an applied deployment's page deletes what it made.
A review comes first:

- **Deleted** - what it made that is unchanged.
- **Kept** - with the reason:
    - *Edited after the deployment.*
    - *Has … which the blueprint did not make*: a cable to another port,
      addresses added later, a device put in its rack, a prefix using its
      VLAN. Something the remover may not view reads *something you can't
      see*.
    - *Holds …, which is kept*: a rack holding a kept device, a device
      holding a kept interface, and so on.
    - *Was there before the deployment; never deleted*: an object the
      deployment adopted rather than made.
- **Already gone** - deleted since.

Tick a changed object to delete it anyway. Objects the deployment did not
make are never deleted.

Deleting is permanent and can't be undone. It is all or nothing, in order:
cables, IP addresses, prefixes, interfaces, devices, VLANs, racks - each
through the same checks as deleting it by hand. A prefix's other addresses
move to the prefix that still holds them, as on any prefix delete. If
anything changed since the review, nothing is deleted and the review is
shown again. Every change log entry reads *Removed deployment #12 of
blueprint Branch*. The deployment is marked **Removed**.

### Compare

An applied deployment's **Compare** tab renders the YAML it used again,
with its settings at its site, and compares each object with what is there
now:

- **Unchanged** - an adopted object counts as unchanged while it is there:
  the blueprint never set its fields;
- **Changed** - which fields differ, what is there and what the blueprint
  says. Only the fields the blueprint sets are compared;
- **Missing** - deleted since;
- **Not there** - an object the blueprint would make that the deployment
  has no record of.

Compare checks a deployment against the version it was made from, so a newer
blueprint version alone does not make it differ. Values the blueprint picked
(`from`, a prefix's `length`) are not compared. It reads only. A blueprint's **Deployments** tab says how many of its applied
deployments differ, worked out when the tab opens.

### Upgrading a deployment

When the blueprint has a newer version than an applied deployment - or a
blueprint it [includes](#includes) without a pinned `version` does - the
deployment's page shows **Upgrade to vN** (or **Upgrade** when only an
included one changed), and the blueprint's **Deployments** tab shows an
**Upgrade** link beside **vN available**. Both need the rights of Deploy.
The wizard:

1. **Settings** - only the parameters the new version adds, filled in with
   their defaults. The deployment's other settings are kept as they are.
   Skipped when there are none.
2. **Review** - every object of the new version, matched to what the
   deployment has, in groups:
    - **New** - made as Deploy makes it, with values picked for you and the
      **Adopt** offer.
    - **Changed** - the fields the new version sets differently, each
      *from → to*. They are written as an edit by hand would be: *change* on
      that object, its form's rules.
    - **Conflicts** - a field the new version changes that was also edited
      by hand since the deployment was applied. The hand edit is **kept**;
      tick **Overwrite the hand edit** to write the new value.
    - **Gone from the blueprint** - objects the new version no longer makes.
      They are **kept**; tick **Delete it** to delete one. Only what Remove
      would delete can be ticked: made by the deployment, unchanged, and
      holding nothing that stays.
    - **Same** - folded away.

   **Checks** and **Parts** come with it, for what the upgrade makes.

An object is matched by its `ref` first (with its include, `closet1.sw1`),
then by its kind and name, and by its position in the blueprint only as a
last resort. A row matched by name or position says so. Position matches
only an object without a `ref` that the old version still makes at that
position, in the same include: never an object kept from an earlier
upgrade, an adopted one, or any object when the old YAML no longer renders.
An object matched without its old YAML has every difference listed as a
conflict. A field that can't
be changed in place - a cable's ends, the device of an interface, a picked
value - is named on its row and left as it is.

**Apply** does everything in one go, or nothing: it asks once when it
deletes something or the racks have warnings. If anything changed since the
review, nothing is changed and the fresh review is shown, as for Deploy.
Every change log entry reads *Upgraded deployment #12 to v5*. The
deployment moves to the new version, YAML, settings and included versions;
its page lists each upgrade under **Upgrades** (when, from and to, what it
made, changed and removed, and who), and keeps the old YAML and settings.
After an upgrade, "edited since the deployment" counts from the upgrade for
each object it made or found unedited. An object edited by hand before it
still counts from the earlier apply, so Remove and the next upgrade see that
edit; the others stay quiet.

**Stage as planned** records the upgrade as one [planned
change](planning.md#planned-changes) instead. Applying it later upgrades
with the version, settings and ticks that were reviewed, through every
check of Apply for the person applying. It is refused when the deployment
was upgraded in the meantime, and with *Changed since it was planned; plan
again* when what it would change, overwrite or remove differs from the
review it was staged from, such as an overwritten object edited by hand
since. A deployment has one planned upgrade at a
time.

For example, *Branch at Amsterdam* was deployed from v1 with `code: AMS`.
Since then someone set rack AMS-R1's height to 45 by hand. Version 2
renames the rack to `{{ code }}-RACK1`, makes it 48 U, drops the gateway
address, and adds a `floor` setting (default `1`) and a second rack
`{{ code }}-R2-F{{ floor }}`. Settings asks only for *floor*; the review
reads:

| Group | Object | |
|---|---|---|
| New | Rack AMS-R2-F1 | |
| Conflicts | Rack AMS-R1 | Name AMS-R1 → AMS-RACK1; Height edited by hand to 45, was 42, now 48 |
| Gone from the blueprint | IP address 10.9.0.10/24 | Kept unless ticked |
| Same | 2 devices, 1 interface, 1 cable, 1 VLAN, 1 prefix | |

Applied as it is, the rack is renamed but keeps its 45 U, the address
stays, and the second rack is made.

## Permissions

| To | Needs |
|---|---|
| See blueprints | *view* on **Blueprints** |
| Add, edit, delete | *add*, *change*, *delete* on **Blueprints** |
| Import, save a site as a blueprint | *add* on **Blueprints**, and *view* on what is read |
| Restore a version | *change* on **Blueprints** |
| Deploy | *deploy* on **Blueprints**, and *add* on each kind of object the blueprint makes, at the target site; *view* on each blueprint it includes |
| Use an existing device's ports | *change* on that device |
| Adopt | *view* on the object (it is left as it is) |
| See deployments | *view* on **Blueprint deployments** (limited to their sites) |
| Stage as planned | what Deploy needs, and *add* on **Planned changes** at the site |
| Apply a staged deployment | *change* on **Planned changes** at the site, and what Deploy needs, at that moment |
| Remove a deployment | a *deploy* grant on **Blueprints** that fits its blueprint and reaches its site, and *delete* on every object it deletes |
| Upgrade a deployment | what Deploy needs, *change* on every object it changes, and *delete* on every object it deletes |
| Stage an upgrade, apply it | as for staging and applying a deployment |

**Deploy** is its own verb: *change* does not imply it. The built-in
**Administrator** group holds it (an administrator could grant it to
themselves anyway); Operator and Read-only do not. A *deploy* grant limited
to sites deploys only there, whether or not
[site separation](../access/site-separation.md) is on.

Removing needs *deploy* as well as *delete*: it is deploying in reverse,
and *delete* on devices alone should not let someone take a whole site's
worth down in one click. As for deploying, one grant must both fit the
blueprint (its constraints) and reach the site. When the blueprint was
deleted, only a *deploy* grant without constraints reaching the site will
do.

A local blueprint deploys only at its own site. Make it global with
**Promote to global** to use it elsewhere.

To let a site's local IT deploy the head office's blueprints at their own
site, give their group a grant with *deploy* on **Blueprints**, limited to
that site. Their site role already lets them add racks, devices, VLANs,
prefixes and cables there; a cable to a port at another site stays out of
their reach.

Site roles gain *view* on deployments at their sites, and site viewers and
the catalog view of site editors gain *view* on blueprints (0.22).

## API

| Endpoint | |
|---|---|
| `GET/POST /api/blueprints/` | List (`?search=`, `?site=` or `?usable_at=` for the ones usable there, `?global=1` for global ones) and add |
| `GET/PATCH/DELETE /api/blueprints/<id>/` | One blueprint |
| `POST /api/blueprints/check/` | `{body, owning_site_id?}` → parameters, summary and problems, without saving; with `owning_site_id` includes are held to that site's scope, as saving a local blueprint does |
| `GET /api/blueprints/kinds/` | Each kind's fields and each parameter type's keys, from the schema |
| `POST /api/blueprints/parse/` | `{body}` → `{document, error}`: the body as plain values |
| `POST /api/blueprints/dump/` | `{document}` → the body as YAML, with the same check as `check/` |
| `GET /api/blueprints/<id>/versions/` | Saved versions, newest first |
| `GET /api/blueprints/<id>/versions/<n>/` | One version with its `body` |
| `GET /api/blueprints/<id>/versions/diff/?from=&to=` | Unified diff of two versions |
| `POST /api/blueprints/<id>/versions/<n>/restore/` | Save that body as a new version (*change*) |
| `GET /api/blueprints/<id>/export/` | The `.yaml` file |
| `POST /api/blueprints/import/` | `{text, name?, owning_site_id?}` → `201` with the blueprint (*add*) |
| `GET /api/blueprints/capture/?site=` | What a site has to save, per kind |
| `POST /api/blueprints/capture/` | `{site_id, include, as_parameters}` → `{name, body, counts, notes}`; nothing is saved |
| `POST /api/blueprints/<id>/plan/` | `{site_id, location_id, values, overrides, adopt}` → the review and its `token`, with `parts` and `checks` |
| `POST /api/blueprints/<id>/deploy/` | The same plus `token` → `201` with the objects, `parts`, `checks` and `deployment`; `409` with `reason` and the fresh `plan` |
| `POST /api/blueprints/<id>/stage/` | The deploy body plus optional `task`, `title`, `planned_for`, `responsible`, `note` → `201` with the planned `deployment` and `planned_change`; `409` like deploy |
| `GET /api/blueprints/<id>/used-by/` | `{results, truncated}`: the blueprints you may view that include it (`id`, `name`, `slug`, `version`), at most 50 |
| `GET /api/blueprints/<id>/drift/` | `{checked, differ, ids}`: its applied deployments (newest 100) that differ from it now |
| `GET /api/blueprint-deployments/` | List (`?blueprint=`, `?site=`, `?state=`, `?person=`, `?search=`); read only. Each has `state`, `applied_at`, `removed_at`, `removed_by`; one also has `planned_change`, `can_remove`, `parts`, `upgrade`, `can_upgrade`, `planned_upgrade` and `revisions` (`planned_change` and `planned_upgrade` only with *view* on Planned changes at the site) |
| `GET /api/blueprint-deployments/<id>/removal/` | The removal review (`?include=` ticked keys): `delete`, `keep`, `gone`, `ok`, `problem`, `token` |
| `POST /api/blueprint-deployments/<id>/remove/` | `{token, include}` → what was deleted and kept; `409` with a fresh `review` when anything changed |
| `GET /api/blueprint-deployments/<id>/compare/` | Each object `unchanged`, `changed` (with `changes`), `missing` or `hidden`; `not_made`; `counts`; `differs` |
| `POST /api/blueprint-deployments/<id>/upgrade-plan/` | `{version?, values, overrides, adopt, overwrite, remove}` → the upgrade review and its `token` |
| `POST /api/blueprint-deployments/<id>/upgrade/` | The same plus `token` → the result and the `deployment`; `409` with `reason` and the fresh `plan` |
| `POST /api/blueprint-deployments/<id>/stage-upgrade/` | The upgrade body plus optional `task`, `title`, `planned_for`, `responsible`, `note` → `201` with the `planned_change`; `409` like upgrade |
| `GET /api/blueprint-deployments/for-object/?object_type=&object_id=` | The deployments that made or adopted one object |

`overrides` is `{<where>: <value>}`, values typed over the review's picks;
`adopt` is a list of `where`s to adopt. Each review object has `role`
(`created`, `adopted`, `existing`, `changed`), `notes`, and `picked`
(`{value, within, override}`) or `adoptable` when they apply; `counts` says
how many it adopts, changes and uses. With [includes](#includes), each
object has `include` (its include's path, `closet1`, or `""`) and the
review and a deployment have `includes`: `path`, `name`, `slug`, `version`
of each.

`parts` is `{devices, racks, cables}`: devices `{manufacturer, model, count,
u_each, u_total}`, racks `{manufacturer, type, u_height, count}` (`type`
empty without a rack type), cables `{type, length, length_unit, count}`.
It is empty while the review has problems. `checks` is a list of `{rack:
{id, name}, kind, level, text, used, limit}`: `kind` is `space`, `power`,
`cooling` or `weight`, `level` `warning` or `info`; `used` and `limit` are
U, watts or kg, and null on an info line. A rack the review makes has no
`id` (it was undone); one you can't view has neither `id` nor `kind`.

An upgrade review has `from_version`, `to_version`, `parameters` (the
settings to ask for) and `values` (the ones it uses), `rows`, `others`
(existing objects the new rows use or change), `counts`, `summary`,
`parts`, `checks`, `includes` and `problem`. `version` defaults to the
blueprint's current version; an older one than the deployment's is refused.
Each row has `key` (what `overwrite` and `remove` name), `state` (`new`,
`changed`, `conflict`, `gone`, `same`), `match` (`name` or `position`, ""
by ref), `fields` and `conflicts` (`{field, label, from, to, was}`: `from`
is what is there, `to` what the new version says, `was` what the old one
said), and on a gone row `removable`, `remove` and `reasons`. `upgrade` on
a deployment is `{to, behind, includes}` or null; `revisions` lists
`{from_version, to_version, created_at, created_by, changes, cause}`.
