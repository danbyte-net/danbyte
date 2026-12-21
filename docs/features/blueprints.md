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
    objects or hand out free addresses. What a deployment made can be
    [removed](#removing-a-deployment), a deployment can be
    [staged as a planned change](#staging-a-deployment), and
    [compared](#compare) with its blueprint. See
    [What comes later](#what-comes-later).

## Writing a blueprint

**Add blueprint** opens a form with a name, a description and the YAML body.
The body is checked as you type: a problem is underlined on its line, and
under the editor the form says what the blueprint makes (*Makes 1 rack ·
2 devices · asks 3 settings*). Saving runs the same check.

Every save that changes the body raises the version (*v1*, *v2*, …). Each
deployment keeps a copy of the body it used, so changing or deleting a
blueprint never changes what a deployment says it did.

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
to the deployment. **Stage as planned**, beside it, makes nothing yet: see
[Staging a deployment](#staging-a-deployment).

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
runs the blueprint then, with the YAML and settings that were reviewed - a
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
      VLAN.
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

- **Unchanged**;
- **Changed** - which fields differ, what is there and what the blueprint
  says. Only the fields the blueprint sets are compared;
- **Missing** - deleted since;
- **Not there** - an object the blueprint would make that the deployment
  has no record of.

It reads only. A blueprint's **Deployments** tab says how many of its applied
deployments differ, worked out when the tab opens.

## Permissions

| To | Needs |
|---|---|
| See blueprints | *view* on **Blueprints** |
| Add, edit, delete | *add*, *change*, *delete* on **Blueprints** |
| Deploy | *deploy* on **Blueprints**, and *add* on each kind of object the blueprint makes, at the target site |
| See deployments | *view* on **Blueprint deployments** (limited to their sites) |
| Stage as planned | what Deploy needs, and *add* on **Planned changes** at the site |
| Apply a staged deployment | *change* on **Planned changes** at the site, and what Deploy needs, at that moment |
| Remove a deployment | *deploy* on **Blueprints** reaching its site, and *delete* on every object it deletes |

**Deploy** is its own verb: *change* does not imply it. The built-in
**Administrator** group holds it (an administrator could grant it to
themselves anyway); Operator and Read-only do not. A *deploy* grant limited
to sites deploys only there, whether or not
[site separation](../access/site-separation.md) is on.

Removing needs *deploy* as well as *delete*: it is deploying in reverse,
and *delete* on devices alone should not let someone take a whole site's
worth down in one click.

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
| `POST /api/blueprints/<id>/plan/` | `{site_id, location_id, values}` → the review and its `token` |
| `POST /api/blueprints/<id>/deploy/` | The same plus `token` → `201` with the objects and `deployment`; `409` with `reason` and the fresh `plan` |
| `POST /api/blueprints/<id>/stage/` | The deploy body plus optional `task`, `title`, `planned_for`, `responsible`, `note` → `201` with the planned `deployment` and `planned_change`; `409` like deploy |
| `GET /api/blueprints/<id>/drift/` | `{checked, differ, ids}`: its applied deployments (newest 100) that differ from it now |
| `GET /api/blueprint-deployments/` | List (`?blueprint=`, `?site=`, `?state=`, `?search=`); read only. Each has `state`, `applied_at`, `removed_at`, `removed_by`; one also has `planned_change` and `can_remove` |
| `GET /api/blueprint-deployments/<id>/removal/` | The removal review (`?include=` ticked keys): `delete`, `keep`, `gone`, `ok`, `problem`, `token` |
| `POST /api/blueprint-deployments/<id>/remove/` | `{token, include}` → what was deleted and kept; `409` with a fresh `review` when anything changed |
| `GET /api/blueprint-deployments/<id>/compare/` | Each object `unchanged`, `changed` (with `changes`), `missing` or `hidden`; `not_made`; `counts`; `differs` |
| `GET /api/blueprint-deployments/for-object/?object_type=&object_id=` | The deployments that made or adopted one object |

## What comes later

Later stages are planned to add:

- next-free prefixes, addresses and VLAN IDs, and a step to pick them;
- using existing objects (a core switch to cable to, a site's VRF), and
  adopting them;
- a visual builder, saving a site as a blueprint, version history.
