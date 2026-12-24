---
icon: lucide/braces
---

# Format of a blueprint

A blueprint has `parameters`, the settings that are asked for, and `objects`, what is made. For examples, see [Write a blueprint](write.md).

## Settings {#parameters}

Each has a `type`, and can have `label`, `help`, `default` and `required`. `help` can use other settings: `"Network 10.{{ base }}.0.0/16"`.

| `type` | Takes | Extra keys |
|---|---|---|
| `text` | Text | `min_length`, `max_length`, `pattern` |
| `integer` | A whole number | `min`, `max` |
| `boolean` | Yes or no | |
| `choice` | One from a list | `choices` |
| `prefix` | `10.0.0.0/24` | |
| `ip` | `10.0.0.1/24` | |
| `object` | Something from the catalog or the site. Always required | `object` |

`object` is `devicetype`, `devicerole`, `platform`, `rackrole`, `racktype`, `vlangroup`, `vrf`, `device`, `vlan` or `prefix`.

## Objects {#objects}

| Kind | Needed | Can also have |
|---|---|---|
| `rack` | `name` | `role`, `rack_type`, `status`, `u_height`, `facility_id`, `description` |
| `device` | `name`, `device_type`, `role` | `platform`, `status`, `rack`, `position`, `face`, `description` |
| `interface` | `device`, `name`, `type` | `description`, `enabled`, `mtu`, `mgmt_only` |
| `cable` | `a`, `b` | `type`, `status`, `color`, `length`, `length_unit`, `label`, `description` |
| `vlan` | `name`, and `vid` or `from` | `group`, `status`, `description` |
| `prefix` | `prefix`, or `from` and `length` | `vrf`, `vlan`, `status`, `role`, `description` |
| `ip` | `address` or `from` | `prefix`, `interface`, `status`, `role`, `dns_name`, `description` |
| `include` | `blueprint`, `as` | `version`, `values` |

| Key on any object | |
|---|---|
| `ref` | A name for it, so that objects below can point at it |
| `count` | How many, 0 to 128 |
| `when` | `"{{ flag }}"` or `"{{ not flag }}"` |
| `adopt: true` | Uses the object when it is there already, and else makes it. Not for cables |

- A type or role is a setting, or its slug. For a device type it is the model, and for a VRF or rack type the name.
- The end of a cable is `{device: <ref>, port: <name>}`. Add `kind` when it isn't an interface: `front_port`, `rear_port`, `console_port`, `console_server_port`, `power_port` or `power_outlet`.
- A device gets the ports of its type. Only add interfaces it doesn't have.
- An address goes in the prefix that it names, or else in the smallest one of the blueprint that holds it.

## Placeholders {#placeholders}

| Placeholder | Gives |
|---|---|
| `{{ name }}` | A setting |
| `{{ name.name }}`, `{{ name.slug }}` | The name or slug of an object that was picked |
| `{{ index }}`, `{{ index:02 }}` | The number of the copy, from 1. With two digits: 01 |
| `{{ site.short_name }}` | The site's short name, or its name when it has none |
| `{{ site.name }}`, `{{ site.code }}` | The name, or only the short name |
| `{{ location.short_name }}`, `.name`, `.code`, `.slug` | The same for the location. Empty when none is picked |

There are no sums, filters or loops.

## Take the next free one {#picking-free-values}

| Object | `from` | Gives |
|---|---|---|
| `prefix` | A `ref`, a prefix such as `10.0.0.0/16`, or a setting | The first free prefix of this `length` in it |
| `prefix` | `{status: container}` or `{tag: <slug>}` | The same, in the first prefix at the site with this status or tag that has room |
| `ip` | A prefix, as above | The next free address |
| `vlan` | `{group: <slug>}`, `{range: "100-199"}` or both | The lowest free VLAN ID |

The gateway of a new prefix is made first. With the first address as gateway, the next free one is `.2`.

## Use what is there {#existing-objects}

In place of a `ref`, write `existing`:

| For | Write |
|---|---|
| A rack, device, VLAN or prefix | `{existing: <name>}`. For a VLAN also its ID, for a prefix the network |
| The end of a cable | `{existing: {device: <name>, port: <name>}}` |
| The interface of an address | `{existing: {device: <name>, name: <interface>}}` |

The name must match exactly one object at the site that you may view.

### When is it the same object? {#adopting-what-is-there}

| Kind | The same |
|---|---|
| Rack, device | Name at the site |
| Interface | Name on the device |
| VLAN | ID in its group, or at the site when it has no group |
| Prefix, address | Network or address in the same VRF |

## Include another blueprint {#includes}

- `as` is a name for it. Its objects are then `as.ref`, such as `closet1.sw1`.
- `values` fills in its settings.
- `version` keeps it at one version. Without it, the newest is used.
- A blueprint for all sites can only include others for all sites.

## Limits

| | |
|---|---|
| Contents | 64 KB |
| Objects, with those of included blueprints | 500 |
| Settings | 50 |
| Copies of one object | 128 |
| Included blueprints | 50 different ones, three deep |

Anchors, aliases and tags in the YAML are refused.
