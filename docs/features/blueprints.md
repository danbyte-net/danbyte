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

!!! note "Stage 1"
    This is the first stage of blueprints (#542). A blueprint makes new
    objects at one site. It does not yet look up or change existing
    objects, hand out free addresses, or remove what it made. See
    [What comes later](#what-comes-later).

## Writing a blueprint

**Add blueprint** opens a form with a name, a description and the body,
written in the [Builder](#builder-and-yaml) or as YAML. The body is checked
as you type: a problem is underlined on its line, and
under the editor the form says what the blueprint makes (*Makes 1 rack ·
2 devices · asks 3 settings*). Saving runs the same check.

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
| `text` | any text | `min_length`, `max_length`, `pattern` (the whole value must match) |
| `integer` | a whole number | `min`, `max` |
| `boolean` | yes or no (default no) | |
| `choice` | one of a list | `choices` |
| `prefix` | a prefix, `10.0.0.0/24` | |
| `ip` | an address with its mask, `10.0.0.1/24` | |
| `object` | a catalog row | `object`: `devicetype`, `devicerole`, `platform`, `rackrole`, `racktype`, `vlangroup` or `vrf` |

An `object` parameter is always required, and offers only the rows the
person deploying may view, global or local to the target site.

### Objects

Each entry in `objects` is one kind with its fields. A field a kind does not
know is an error.

| Kind | Fields (required in bold) |
|---|---|
| `rack` | **`name`**, `role`, `rack_type`, `status`, `u_height`, `facility_id`, `description` |
| `device` | **`name`**, **`device_type`**, **`role`**, `platform`, `status`, `rack`, `position`, `face`, `description` |
| `interface` | **`device`**, **`name`**, **`type`**, `description`, `enabled`, `mtu`, `mgmt_only` |
| `cable` | **`a`**, **`b`**, `type`, `status`, `color`, `length`, `length_unit`, `label`, `description` |
| `vlan` | **`vid`**, **`name`**, `group`, `status`, `description` |
| `prefix` | **`prefix`**, `vrf`, `vlan`, `status`, `description` |
| `ip` | **`address`**, `prefix`, `interface`, `status`, `role`, `dns_name`, `description` |

- **`ref`** names an entry so later entries can point at it: a device's
  `rack`, an interface's `device`, a prefix's `vlan`, an address's `prefix`,
  and cable ends. Refs are unique in the blueprint. In stage 1 they point
  only at objects the blueprint makes itself.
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

The YAML is read safely: anchors, aliases and tagged values are refused.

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
- The server's check runs as you edit, and its problems show on the entry or
  setting they belong to.

The fields come from the same key lists as the check, so a field the schema
knows always has a box. An entry the Builder can't show as a form (an
unknown kind or field, a list where a value goes) is kept as it is, marked
**Edit in YAML**, and saved unchanged.

The Builder writes the YAML itself, so comments in the YAML are dropped
once you change something in the Builder. If the YAML doesn't read at all,
the Builder says where and sends you back to fix it.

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
68 KB. Importing needs *add* on blueprints, and the new blueprint's first
version notes *Imported from a file*.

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
4. **Review** - every object that will be made, grouped by kind, with what
   it will be: a device's type, role and rack position, a cable's two ends.
   A problem is shown on the object it belongs to. Nothing has been made
   yet.

**Apply** makes everything. The last screen links to each object made and
to the deployment.

The review is a real dry run: each object goes through the same checks as
adding it by hand - your rights on that kind of object at that site, its
form's rules, unique names, rack space - and then everything is undone.
Apply runs the same steps again and keeps them.

### When something changed

Apply only goes through if nothing the review read has changed since: the
blueprint, the values, the site and location, and every catalog row it uses.
If something did, or an object fails on the way, nothing is made: the wizard
says what changed and shows the fresh review. Apply that one, or go back and
fix what it names. **Check again** reviews anew at any time.

## Deployments

**Blueprint deployments** (from the Blueprints list, or a blueprint's
Deployments tab) lists each deployment: the blueprint and version, the site,
what it made, who and when. A deployment's page shows its settings, links to
every object it made (an object since deleted is marked so; one you may not
view is not named), and the YAML it used.

Every change log entry written by a deployment reads *Deployed from blueprint
Branch v3 (deployment #12)*.

## Permissions

| To | Needs |
|---|---|
| See blueprints | *view* on **Blueprints** |
| Add, edit, delete | *add*, *change*, *delete* on **Blueprints** |
| Import, save a site as a blueprint | *add* on **Blueprints**, and *view* on what is read |
| Restore a version | *change* on **Blueprints** |
| Deploy | *deploy* on **Blueprints**, and *add* on each kind of object the blueprint makes, at the target site |
| See deployments | *view* on **Blueprint deployments** (limited to their sites) |

**Deploy** is its own verb: *change* does not imply it. The built-in
**Administrator** group holds it (an administrator could grant it to
themselves anyway); Operator and Read-only do not. A *deploy* grant limited
to sites deploys only there, whether or not
[site separation](../access/site-separation.md) is on.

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
| `GET/POST /api/blueprints/` | List (`?search=`, `?site=` for the ones usable there) and add |
| `GET/PATCH/DELETE /api/blueprints/<id>/` | One blueprint |
| `POST /api/blueprints/check/` | `{body}` → parameters, summary and problems, without saving |
| `GET /api/blueprints/kinds/` | Each kind's fields and each parameter type's keys, from the schema |
| `POST /api/blueprints/parse/` | `{body}` → `{document, error}`: the body as plain values |
| `POST /api/blueprints/dump/` | `{document}` → the body as YAML, with the same check as `check/` |
| `GET /api/blueprints/<id>/versions/` | Saved versions, newest first |
| `GET /api/blueprints/<id>/versions/<n>/` | One version with its `body` |
| `GET /api/blueprints/<id>/versions/diff/?from=&to=` | Unified diff of two versions |
| `POST /api/blueprints/<id>/versions/<n>/restore/` | Save that body as a new version (*change*) |
| `GET /api/blueprints/<id>/export/` | The `.yaml` file |
| `POST /api/blueprints/import/` | `{text, name?}` → `201` with the blueprint (*add*) |
| `GET /api/blueprints/capture/?site=` | What a site has to save, per kind |
| `POST /api/blueprints/capture/` | `{site_id, include, as_parameters}` → `{name, body, counts, notes}`; nothing is saved |
| `POST /api/blueprints/<id>/plan/` | `{site_id, location_id, values}` → the review and its `token` |
| `POST /api/blueprints/<id>/deploy/` | The same plus `token` → `201` with the objects and `deployment`; `409` with `reason` and the fresh `plan` |
| `GET /api/blueprint-deployments/` | List (`?blueprint=`, `?site=`, `?search=`); read only |

## What comes later

Stage 1 makes new objects at one site. Later stages are planned to add:

- next-free prefixes, addresses and VLAN IDs, and a step to pick them;
- using existing objects (a core switch to cable to, a site's VRF);
- removing what a deployment made, and adopting existing objects;
- staging a deployment as a planned change;
- comparing a site with the blueprint it was built from.
