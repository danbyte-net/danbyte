---
icon: lucide/variable
---

# Variables in templates

What an [export template](../features/export-templates.md) or a [config template](../features/config-templates.md) can use.

## A list of objects {#list}

| Variable | |
|---|---|
| `objects`, `queryset` | The objects you may see |
| `count` | How many |

## One object {#object}

With `?object=<id>`, the object is under the name of its type, such as `cluster`, and as `object`.

A cluster also has `hosts`, `virtual_machines` and `vm_groups`:

```jinja
kolla_internal_vip_address: "{{ cluster.custom_fields.kolla_vip }}"
{% for h in hosts %}
# {{ h.name }} {{ h.primary_ip.ip_address if h.primary_ip else "" }}
{% endfor %}
```

## A device {#device}

| Variable | What it has |
|---|---|
| `device` | The device: `name`, `site`, `platform`, `custom_fields` and so on |
| `config_context` | Its values from [config contexts](../features/config-contexts.md) |
| `interfaces` | Its interfaces, with `vlan`, `tagged_vlans`, `vrf`, `mtu`, `enabled` and [`link_peer`](#link-peer) |
| `ip_addresses` | Its addresses. `assigned_interface_id` says on which interface |
| `routing` | VRFs, routes, BGP, OSPF, IS-IS, VTEP, policies. See [Routing templates](../features/routing-templates.md) |
| `tunnels`, `tunnels_by_interface` | [Its tunnels](#tunnels) |
| `nat_rules` | [Its NAT rules](#nat) |
| `backing_vm` | If it runs as an [intended VM](../features/virtual-machines.md#intended-vms): how the VM is built. Else `None` |

### The other end of a cable {#link-peer}

`link_peer` on an interface has `device`, `interface`, `description`, `mac_address`, `mtu`, `custom_fields` and `lag`. Without a cable it is `None`.

- `lag` has `name` and `mac_address` when the far port is in a LAG. If the MAC of the LAG isn't known, use the port's: `link_peer.lag.mac_address or link_peer.mac_address`.
- If you may not see the far device, `hidden` is true and the rest is empty.

```jinja
{% for i in interfaces %}
interface {{ i.name }}
{% if i.link_peer and not i.link_peer.hidden %}
 description to {{ i.link_peer.device }} {{ i.link_peer.interface }}
{% elif i.description %}
 description {{ i.description }}
{% endif %}
{% endfor %}
```

### Tunnels {#tunnels}

```
tunnels: [{id, name, encapsulation, tunnel_id, role, interface: "wg0",
           outside_ip: "198.51.100.4",
           wireguard: {listen_port, public_key, private_key_ref, allowed_ips,
                       endpoint_port, persistent_keepalive} | null,
           peers: [{id, device, interface, role, outside_ip, endpoint_port,
                    endpoint: "203.0.113.9:51820", public_key, allowed_ips,
                    persistent_keepalive}]}]
tunnels_by_interface: {"wg0": <the same>}
```

`peers` has only the ends that this one talks to: a spoke has the hubs. `allowed_ips` of a peer are the networks behind that peer. WireGuard for `/etc/network/interfaces`:

```jinja
{% set t = tunnels_by_interface["wg0"] %}
auto wg0
iface wg0 inet static
    pre-up ip link add wg0 type wireguard
    pre-up wg set wg0 private-key {{ t.wireguard.private_key_ref }} listen-port {{ t.wireguard.listen_port }}
{% for p in t.peers %}
    pre-up wg set wg0 peer {{ p.public_key }} allowed-ips {{ p.allowed_ips|join(",") }}{% if p.endpoint %} endpoint {{ p.endpoint }}{% endif %}{% if p.persistent_keepalive %} persistent-keepalive {{ p.persistent_keepalive }}{% endif %}
{% endfor %}
```

### NAT rules {#nat}

`id`, `name`, `kind`, `protocol`, `source`, `destination`, `to_address`, `out_interface`, `external_ip`, `external_ports`, `internal_ip`, `internal_ports`, `description`. The kinds are `dnat`, `snat`, `static` and `masquerade`.

```jinja
{% for r in nat_rules if r.kind == "masquerade" %}
ip saddr {{ r.source }} oifname "{{ r.out_interface }}" masquerade
{% endfor %}
```

## A VM {#vm}

`vm`, `config_context`, `interfaces`, `ip_addresses` and `routing` as for a device, and also:

| Variable | What it has |
|---|---|
| `disks` | Its virtual disks |
| `represents_device` | `id` and `name` of the device that it is, or `None` |
| `build` | How it is built, as `backing_vm` |

## Filters for addresses {#address-filters}

They take an address object or text such as `10.0.0.5/24`, also IPv6:

| Filter | `10.0.0.5/24` gives |
|---|---|
| `host` | `10.0.0.5` |
| `cidr` | `10.0.0.5/24` |
| `prefixlen` | `24` |
| `netmask` | `255.255.255.0` |
| `wildcard` | `0.0.0.255` |
| `network` | `10.0.0.0/24` |

The length of an address object is its own, or else that of its prefix. `{% if ip is ipv6 %}` and `is ipv4` test the kind.

## What a template can't do {#limits}

- **Follow links to what you can't see.** Such rows are left out, also those of other tenants.
- **Read passwords.** Fields that hold one can't be read, and types such as webhooks can't have a template.
- **Call methods.** Only `get_…_display()`, and on a list `all`, `count`, `exists`, `first`, `last`, `filter`, `exclude`, `get`, `order_by`, `reverse`, `distinct` and `none`.
- **Search through another table.** `filter(name__startswith="sw")` works, `filter(site__name="AMS")` doesn't.
