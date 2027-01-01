---
icon: lucide/pencil-ruler
---

# Write a blueprint {#writing-a-blueprint}

There are three ways to start: from a site you have, from an example, or from nothing.

## From a site you have {#save-as-blueprint}

1. On the site's page, choose **More → Save as blueprint**.
2. Tick what to take along.
3. Tick **Ask for device types and roles when deploying** if other sites use other models.
4. Press **Open in editor**. Check it, give it a name, and save.

Names that begin with the site's short name get a placeholder: `KBH-SW01` becomes `{{ site.short_name }}-SW01`. Give each site a **Short name** first. What can't be taken, such as a cable to another site, is listed.

## From nothing {#builder-and-yaml}

1. Press **Add blueprint** and give it a **Name**.
2. Under **Settings**, add the questions for the one who deploys, such as the number of switches.
3. Under **Objects**, add what is made, in order. An object can only point at one above it.
4. Save.

**Builder** has a form for each object, and **YAML** shows the same as text. A problem is shown at its line while you type.

!!! note
    Comments in the YAML are lost when you change something in the **Builder**.

The [assistant](../assistant.md#what-it-can-and-cannot-do) can write one for you too. It never deploys.

## Example: a small office {#small-branch-office}

Paste this under **YAML**. Change the roles to those in your own catalog.
{ #examples }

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

The ports `Gi0/1` and `Gi1/0/48` must be on the device types you pick.

## Example: several switches {#a-wiring-closet}

`count` makes an object more than once, and `{{ index }}` is its number.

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

On a cable, `type` is the medium. `cable_type: Cat6A patch` names a [cable type](../../dcim/cable-types.md), which gives the medium.
{ #cable-type }

## Example: connect to what is there {#access-closet-on-an-existing-core}

This one uses a core switch at the site, and takes the next free VLAN, prefix and address.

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

## Example: an optional part {#office-vlans-guest-network-optional}

`when` leaves an object out when a box isn't ticked:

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

## Example: a blueprint in a blueprint {#two-wiring-closets-on-one-floor}

This deploys the blueprint `wiring-closet` twice and connects the two cores:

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

## Example: a room with racks and a tray {#racks-and-a-tray-on-a-floor-plan}

This draws a [floor plan](../floor-plans.md) with a row of racks and a [cable tray](../../dcim/tray-types.md) over them:

```yaml
parameters:
  room:  {type: text, label: Room name, default: Server room}
  racks: {type: integer, label: Racks, default: 4, min: 1, max: 8}
  tray:  {type: object, object: traytype, label: Tray type}

objects:
  - floor_plan: {ref: room, name: "{{ room }}", grid_width: 20, grid_height: 10}
  - rack:
      ref: "r{{ index }}"
      count: "{{ racks }}"
      name: "{{ site.short_name }}-R{{ index:02 }}"
      u_height: 42
  - tile:
      count: "{{ racks }}"
      floor_plan: room
      rack: "r{{ index }}"
      x: 2
      step_x: 1.5
      y: 4
      faces: down
  - tray: {floor_plan: room, name: Main tray, tray_type: "{{ tray }}", points: "2,4; 18,4"}
```

Places are in cells from the top left corner. Each rack stands `step_x` cells further than the one before, at its real size. To draw on a floor plan that is there already, leave out the line with `floor_plan:` and use a setting:

```yaml
parameters:
  plan: {type: object, object: floorplan, label: Floor plan}

objects:
  - tray: {floor_plan: "{{ plan }}", name: New tray, points: "2,4; 18,4; 18,8"}
```

More on [floor plans, racks and trays](format.md#floor-plans).

## Versions {#versions}

Each change of the contents makes a new version. The **Versions** tab shows them, compares two, and brings an old one back with **Restore**. Deployments keep the version they were made with.

## Share a blueprint {#import-and-export}

**Export → YAML file** saves it. **Import** on the list adds one from a file of at most 68 KB. If it has a mistake, **Fix in editor** opens it.
