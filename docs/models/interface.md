---
icon: lucide/workflow
---

# Interface: its fields

The fields of an interface in the API, imports and templates, with the rules that one can't guess. How to use interfaces is on [Interfaces](../dcim/interfaces.md) and [Virtual interfaces and LAGs](../dcim/virtual-interfaces.md).

## General {#fields}

| Field | |
|---|---|
| `name` | Once on a device. `Gi1/0/[1-24]` makes 24 of them |
| `type` | Such as `1000base-t`. All are in `GET /api/dcim/choices/` |
| `enabled` | Turned on in the device |
| `status_id` | Where it is in its life. Empty is active. *Not present* and *Decommissioning* aren't counted as [ports](../dcim/devices.md#what-counts-as-a-port) {: #status } |
| `speed` | Text such as `10G`. A number alone is kbps {: #speed } |
| `mtu`, `mac_address`, `duplex`, `wwn`, `poe_mode`, `poe_type` | As on the device {: #hardware } |
| `mgmt_only` | A port for management. It is still counted {: #management-only } |
| `mark_connected` | Has a cable that isn't recorded. Goes away when you add the cable {: #mark-connected } |
| `is_uplink`, `never_uplink` | Always or never an [uplink](../features/snmp-discovery/macs.md#uplinks). Both off is automatic, and both on is refused {: #uplink } |
| `combo_group` | Two connectors of one port. Turning one on turns the others off {: #combo-group } |
| `snmp_name` | What SNMP calls it. Empty it to unlink {: #snmp-name } |

## VLANs and routing {#switching-routing}

| Field | |
|---|---|
| `mode` | `access`, `tagged` or `tagged-all`. Empty for a routed port {: #8021q-mode } |
| `untagged_vlan_id`, `tagged_vlan_ids` | Tagged VLANs only with `tagged` |
| `vrf_id` | Empty is the global table |

## Virtual interfaces, LAG and bridge {#nesting}

| Field | |
|---|---|
| `virtual` | Always on for the types `virtual`, `bridge`, `lag` and `vxlan`. It can't have a cable {: #virtual-interface } |
| `parent_id` | The interface below which it is |
| `bridge_id` | The bridge it is in |
| `lag_id` | The LAG it is in. That must have the type `lag`, and be on the same device or stack {: #lag-aggregate } |

These are only for the type `lag`.

| Field | |
|---|---|
| `lag_protocol` | Empty (static), `lacp` or `pagp` {: #protocol } |
| `lacp_mode`, `lacp_rate` | `active` or `passive`, `slow` or `fast`. Only with LACP |
| `lag_min_links` | How many members must be up |
| `lag_mode`, `lag_hash_policy`, `lag_miimon` | For Linux bonds. `802.3ad` always means LACP {: #mode-hash-policy-mii-monitor } |

`GET /api/interfaces/<id>/lag/` has the members, `capacity`, `degraded`, and the LAGs at the other end in `peers`. A bond in `/etc/network/interfaces`:

```jinja
{% for i in interfaces if i.type == "lag" %}
auto {{ i.name }}
iface {{ i.name }} inet manual
    bond-slaves {{ i.lag_members.all()|map(attribute="name")|join(" ") }}
{% if i.lag_mode %}    bond-mode {{ i.lag_mode }}
{% endif %}{% if i.lag_hash_policy %}    bond-xmit-hash-policy {{ i.lag_hash_policy }}
{% endif %}{% if i.lag_miimon %}    bond-miimon {{ i.lag_miimon }}
{% endif %}{% endfor %}
```

## MACsec {#macsec}

| Field | |
|---|---|
| `macsec_enabled` | Off empties the others. Setting one of them while it is off is refused |
| `macsec_cipher` | `gcm-aes-128`, `gcm-aes-256`, `gcm-aes-xpn-128`, `gcm-aes-xpn-256`, or empty for the default of the device |
| `macsec_keychain_id` | A [keychain](../features/routing/policies.md#keychains) with the CAK. The key is never in the answer |
| `macsec_replay_window` | In packets. `0` is strict, empty is the default of the device |

Both ends need the same cipher and key. This makes the settings for Linux from the two interfaces `a` and `b`. The CKN isn't secret and is given as `ckn`, here:

```jinja
{% for i in [a, b] if i.macsec_enabled %}
# {{ i.device.name }}: /etc/wpa_supplicant/macsec-{{ i.name }}.conf
eapol_version=3
ap_scan=0
network={
    key_mgmt=NONE
    eapol_flags=0
    macsec_policy=1
{%- if i.macsec_cipher in ("gcm-aes-256", "gcm-aes-xpn-256") %}
    macsec_csindex=1
{%- endif %}
{%- if i.macsec_replay_window is not none %}
    macsec_replay_protect=1
    macsec_replay_window={{ i.macsec_replay_window }}
{%- endif %}
    mka_cak=<keychain:{{ i.macsec_keychain.name }}>
    mka_ckn={{ ckn }}
}
{% endfor %}
```

Start it with `wpa_supplicant -D macsec_linux -i <interface>`. Your runner puts in the key for [`<keychain:…>`](../features/config-templates.md#secrets-in-a-render).

## Only to read {#read-only}

| Field | |
|---|---|
| `link_peer` | What the cable reaches: `device`, `port`, `port_label`. `null` without a cable. With `hidden: true` you may not see it {: #link-peer } |
| `cable`, `ip_addresses`, `tunnel_terminations`, `reservation` | What is on it. Only addresses you may see |
| `module_id` | The [module](../dcim/device-catalog/modules.md) that made it. It goes when the module is removed {: #module } |
| `child_count`, `lag_member_count` | |
