"""Worked blueprint examples, shared by the docs and the assistant's guide.

Each body is also in docs/features/blueprints/write.md, word for word;
``blueprints.tests`` holds the two together, and every one passes the
check (the include example once ``wiring-closet`` is saved).
"""
from __future__ import annotations

#: ``(title, slug, what it shows, body)``.
EXAMPLES: tuple[tuple[str, str, str, str], ...] = (
    (
        "A wiring closet",
        "wiring-closet",
        "Labelled parameters with defaults, count with {{ index }}, refs for the rack "
        "and the cables, names from {{ site.short_name }}.",
        """\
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
""",
    ),
    (
        "Access closet on an existing core",
        "access-closet-on-core",
        "existing for the site's core switch; from picks the next free VLAN ID, prefix "
        "and address, so a second deployment never clashes.",
        """\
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
""",
    ),
    (
        "Two wiring closets on one floor",
        "two-closets",
        "include repeats a saved blueprint (the first example, slug wiring-closet); "
        "its refs read as <as>.<ref>.",
        """\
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
""",
    ),
    (
        "Racks and a cable tray on a floor plan",
        "server-room",
        "A new floor plan, a row of racks with step_x and a tray of a type; sizes and "
        "places in cells.",
        """\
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
""",
    ),
)
