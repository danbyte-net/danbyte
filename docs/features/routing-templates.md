---
icon: lucide/file-code
---

# Routing templates

This page is a reference for users who write templates. To enter routes and sessions, see [Routing](routing.md).

A template turns the [routing](routing.md) you entered into the configuration of a device. Danbyte gives your template a block called `routing`,
and you decide what it prints. This page has two complete templates to start from, and everything in the block.

1. Open **Customize → Export templates** and add a template for *device*. Paste one of the two below.
2. Pick the platform or role it is for.
3. Open a device and choose **Render config**.

How templates work in general is on [Export templates](../reference/template-variables.md#device).

## Try it with demo data {#the-demo-fabric}

!!! warning
    This adds demo devices to the tenant *Acme Networks*. Don't run it on an installation that you use.

```bash
.venv/bin/python manage.py seed_fabric        # can be run again; --wipe starts from the beginning
```

You get two spines and four leaves at `dc-fra-01`: IS-IS between them, iBGP EVPN with the spines as route reflectors, a VTEP on each leaf with the
VNIs 10100, 10110 and 10120, the L3VNI 5000 of the VRF `TENANT-A`, and a gateway on every leaf.

## Keys {#keys}

A key is never in the configuration. A placeholder is there instead:

| Placeholder | For |
|---|---|
| `<keychain:NAME>` | The key of a [keychain](routing/policies.md#keychains). Also in `routing.keychain_by_name[NAME].placeholder` |
| `<fhrp-key:ID>` | The key of an [FHRP group](../ipam/nat.md#the-authentication-key) |

The tool that sends the configuration to the device replaces them. It finds `<keychain:([^<>\s]+)>` and gets the key from
`POST /api/routing/keychains/<id>/reveal-psk/`. Its token must be one that [may read stored secrets](../access/prove-its-you.md#api-tokens), of
a user with *reveal* on keychains. The form of the placeholder doesn't change between releases.

## NX-OS style {#nx-os-style}

```jinja
{# template: nxos #}
hostname {{ device.name }}
!
{% for vrf in routing.vrfs %}
vrf context {{ vrf.name }}
{% if vrf.rd %}
  rd {{ vrf.rd }}
{% endif %}
{% if vrf.l3vni %}
  vni {{ vrf.l3vni }}
{% endif %}
{% if vrf.import_targets or vrf.export_targets %}
  address-family ipv4 unicast
{% for rt in vrf.import_targets %}
    route-target import {{ rt }}
    route-target import {{ rt }} evpn
{% endfor %}
{% for rt in vrf.export_targets %}
    route-target export {{ rt }}
    route-target export {{ rt }} evpn
{% endfor %}
{% endif %}
!
{% endfor %}
{% for k in routing.keychains %}
key chain {{ k.name }}
  key 1
    key-string {{ "<set on the box>" if not k.key_set else "<from Danbyte>" }}
!
{% endfor %}
{% for name, pl in routing.prefix_lists.items() %}
{% for r in pl.rules %}
ip prefix-list {{ name }} seq {{ r.sequence }} {{ r.action }} {{ r.prefix }}{% if r.ge %} ge {{ r.ge }}{% endif %}{% if r.le %} le {{ r.le }}{% endif %}

{% endfor %}
{% endfor %}
{% for name, pol in routing.policies.items() %}
{% for r in pol.rules %}
route-map {{ name }} {{ r.action }} {{ r.sequence }}
{% for pl in r.match.prefix_lists %}
  match ip address prefix-list {{ pl }}
{% endfor %}
{% if r.set.local_pref %}
  set local-preference {{ r.set.local_pref }}
{% endif %}
{% endfor %}
!
{% endfor %}
{% if routing.vtep %}
{% for v in routing.vtep.vnis if v.vlan %}
vlan {{ v.vlan }}
  name {{ v.vlan_name }}
  vn-segment {{ v.vni }}
{% endfor %}
!
{% for v in routing.vtep.vnis %}
evpn
  vni {{ v.vni }} {{ "l3" if v.kind == "l3" else "l2" }}
    rd {{ v.rd or "auto" }}
{% for rt in v.import_targets %}
    route-target import {{ rt }}
{% endfor %}
{% for rt in v.export_targets %}
    route-target export {{ rt }}
{% endfor %}
{% endfor %}
!
fabric forwarding anycast-gateway-mac {{ routing.vtep.anycast_gateway_mac }}
!
interface nve1
  no shutdown
  host-reachability protocol bgp
  source-interface {{ routing.vtep.source_interface }}
{% for v in routing.vtep.vnis %}
  member vni {{ v.vni }}{% if v.kind == "l3" %} associate-vrf{% endif %}

{% if v.kind == "l2" and v.ingress_replication %}
    ingress-replication protocol bgp
{% elif v.kind == "l2" and v.mcast_group %}
    mcast-group {{ v.mcast_group }}
{% endif %}
{% if v.kind == "l2" and routing.vtep.arp_suppression %}
    suppress-arp
{% endif %}
{% endfor %}
!
{% endif %}
{% for i in interfaces %}
interface {{ i.name }}
{% if i.description %}
  description {{ i.description }}
{% endif %}
{% if i.vrf %}
  vrf member {{ i.vrf.name }}
{% endif %}
{% for ip in ip_addresses if ip.assigned_interface_id == i.id %}
  ip address {{ ip | host }}/{{ ip | prefixlen }}
{% endfor %}
{% set r = routing.by_interface.get(i.name) %}
{% if r and r.gateway %}
  ip address {{ r.gateway }}
  fabric forwarding mode anycast-gateway
{% endif %}
{% if r and r.isis %}
  ip router isis {{ r.isis.process }}
{% if r.isis.network_type == "point-to-point" %}
  isis network point-to-point
{% endif %}
{% if r.isis.passive %}
  isis passive-interface level-1-2
{% endif %}
{% endif %}
{% if r and r.ospf %}
  ip router ospf {{ r.ospf.process_id }} area {{ r.ospf.area }}
{% endif %}
!
{% endfor %}
{% for inst in routing.isis %}
router isis {{ inst.process }}
  net {{ inst.net }}
  is-type level-{{ inst.level }}
  metric-style {{ inst.metric_style }}
{% if inst.overload_on_startup %}
  set-overload-bit on-startup {{ inst.overload_on_startup }}
{% endif %}
{% if inst.keychain %}
  authentication-check
  authentication key-chain {{ inst.keychain }} level-{{ inst.level }}
{% endif %}
{% if inst.bfd %}
  bfd
{% endif %}
!
{% endfor %}
{% for inst in routing.ospf %}
router ospf {{ inst.process_id }}
{% if inst.vrf %}
  vrf {{ inst.vrf }}
{% endif %}
{% if inst.router_id %}
  router-id {{ inst.router_id }}
{% endif %}
!
{% endfor %}
{% for inst in routing.bgp if not inst.vrf %}
router bgp {{ inst.asn }}
  router-id {{ inst.router_id }}
{% if inst.cluster_id %}
  cluster-id {{ inst.cluster_id }}
{% endif %}
{% for af in inst.address_families %}
  address-family {{ af.afi_safi | replace("-", " ") }}
{% for n in af.networks %}
    network {{ n }}
{% endfor %}
{% if af.maximum_paths %}
    maximum-paths {{ af.maximum_paths }}
{% endif %}
{% endfor %}
{% for g in inst.peer_groups %}
  template peer {{ g.name }}
{% if g.remote_asn_mode == "internal" %}
    remote-as {{ g.local_asn }}
{% elif g.remote_asn %}
    remote-as {{ g.remote_asn }}
{% endif %}
{% if g.update_source %}
    update-source {{ g.update_source }}
{% endif %}
{% if g.bfd %}
    bfd
{% endif %}
{% for af in g.address_families %}
    address-family {{ af | replace("-", " ") }}
{% if g.send_community in ("both", "extended") %}
      send-community extended
{% endif %}
{% if g.route_reflector_client %}
      route-reflector-client
{% endif %}
{% endfor %}
{% endfor %}
{% for s in inst.sessions %}
  neighbor {{ s.remote_address or s.interface }}
{% if s.peer_group %}
    inherit peer {{ s.peer_group }}
{% else %}
    remote-as {{ s.remote_asn }}
{% if s.update_source %}
    update-source {{ s.update_source }}
{% endif %}
{% endif %}
{% if s.description %}
    description {{ s.description }}
{% endif %}
{% if s.keychain %}
    password 0 <keychain:{{ s.keychain }}>
{% endif %}
{% for af in s.address_families if not s.peer_group %}
    address-family {{ af | replace("-", " ") }}
{% if s.route_reflector_client %}
      route-reflector-client
{% endif %}
{% if s.send_community in ("both", "extended") %}
      send-community extended
{% endif %}
{% if s.default_originate %}
      default-originate
{% endif %}
{% if s.maximum_prefix %}
      maximum-prefix {{ s.maximum_prefix }}
{% endif %}
{% if s.allowas_in %}
      allowas-in {{ s.allowas_in }}
{% endif %}
{% if s.as_override %}
      as-override
{% endif %}
{% if s.soft_reconfiguration %}
      soft-reconfiguration inbound
{% endif %}
{% endfor %}
{% endfor %}
{% for vinst in routing.bgp if vinst.vrf %}
  vrf {{ vinst.vrf }}
{% for af in vinst.address_families %}
    address-family {{ af.afi_safi | replace("-", " ") }}
{% for rd in af.redistribute %}
      redistribute {{ rd.source }}{% if rd.policy %} route-map {{ rd.policy }}{% endif %}

{% endfor %}
{% if af.afi_safi == "ipv4-unicast" %}
      advertise l2vpn evpn
{% endif %}
{% endfor %}
{% endfor %}
!
{% endfor %}
{% for r in routing.static_routes %}
{% if r.vrf %}
vrf context {{ r.vrf }}
  ip route {{ r.prefix }} {{ r.next_hop or r.next_hop_interface }}{% if r.distance %} {{ r.distance }}{% endif %}

{% else %}
ip route {{ r.prefix }} {{ r.next_hop or r.next_hop_interface }}{% if r.distance %} {{ r.distance }}{% endif %}

{% endif %}
{% endfor %}
```

## FRR {#frr}

One `frr.conf`, as `vtysh -f` reads it. Also for devices built on FRR, such as Cumulus and SONiC.

```jinja
{# template: frr #}
frr defaults datacenter
hostname {{ device.name }}
!
{% for vrf in routing.vrfs %}
vrf {{ vrf.name }}
{% if vrf.l3vni %}
 vni {{ vrf.l3vni }}
{% endif %}
exit-vrf
!
{% endfor %}
{% for i in interfaces %}
interface {{ i.name }}{% if i.vrf %} vrf {{ i.vrf.name }}{% endif %}

{% if i.description %}
 description {{ i.description }}
{% endif %}
{% for ip in ip_addresses if ip.assigned_interface_id == i.id %}
 ip address {{ ip | cidr }}
{% endfor %}
{% set r = routing.by_interface.get(i.name) %}
{% if r and r.gateway %}
 ip address {{ r.gateway }}
{% if r.nd and r.nd.ra %}
 no ipv6 nd suppress-ra
 ipv6 nd prefix {{ r.nd.prefix }}
{% if r.nd.ra_interval %}
 ipv6 nd ra-interval {{ r.nd.ra_interval }}
{% endif %}
{% endif %}
{% endif %}
{% if r and r.isis %}
{% for fam in r.isis.families %}
 {{ "ip" if fam == "ipv4" else "ipv6" }} router isis {{ r.isis.process }}
{% endfor %}
{% if r.isis.network_type == "point-to-point" %}
 isis network point-to-point
{% endif %}
{% if r.isis.passive %}
 isis passive
{% endif %}
{% if r.isis.bfd %}
 isis bfd
{% endif %}
{% endif %}
{% if r and r.ospf %}
 ip ospf area {{ r.ospf.area }}
{% if r.ospf.network_type %}
 ip ospf network {{ r.ospf.network_type }}
{% endif %}
{% endif %}
{% if r and r.es %}
{% if r.es.esi %}
 evpn mh es-id {{ r.es.esi }}
{% else %}
 evpn mh es-id {{ r.es.es_id }}
 evpn mh es-sys-mac {{ r.es.sys_mac }}
{% endif %}
{% if r.es.df_preference %}
 evpn mh es-df-pref {{ r.es.df_preference }}
{% endif %}
{% endif %}
{% if r and r.evpn_mh_uplink %}
 evpn mh uplink
{% endif %}
exit
!
{% endfor %}
{% if routing.ldp %}
mpls ldp
{% if routing.ldp.router_id %}
 router-id {{ routing.ldp.router_id }}
{% endif %}
 address-family ipv4
{% if routing.ldp.transport_address %}
  discovery transport-address {{ routing.ldp.transport_address }}
{% endif %}
{% if routing.ldp.label_allocation == "host-routes" %}
  label local allocate host-routes
{% endif %}
{% for name in routing.ldp.interfaces %}
  interface {{ name }}
{% endfor %}
 exit-address-family
exit
!
{% endif %}
{% for inst in routing.isis %}
router isis {{ inst.process }}
 net {{ inst.net }}
 is-type {{ inst.level_frr }}
 metric-style {{ inst.metric_style }}
{% if inst.lsp_gen_interval %}
 lsp-gen-interval {{ inst.lsp_gen_interval }}
{% endif %}
{% if inst.spf_interval %}
 spf-interval {{ inst.spf_interval }}
{% endif %}
{% if inst.spf_delay_ietf %}
{% set d = inst.spf_delay_ietf %}
 spf-delay-ietf init-delay {{ d.init_delay }} short-delay {{ d.short_delay }} long-delay {{ d.long_delay }} holddown {{ d.holddown }} time-to-learn {{ d.time_to_learn }}
{% endif %}
{% if inst.lsp_mtu %}
 lsp-mtu {{ inst.lsp_mtu }}
{% endif %}
{% if inst.overload_on_startup %}
 set-overload-bit on-startup {{ inst.overload_on_startup }}
{% endif %}
{% if inst.log_adjacency_changes %}
 log-adjacency-changes
{% endif %}
{% for fam, mode in inst.default_originate.items() %}
 default-information originate {{ fam }} {{ inst.level_frr }}{% if mode == "always" %} always{% endif %}

{% endfor %}
{% for rd in inst.redistribute %}
 redistribute {{ rd.family }} {{ rd.source }} {{ rd.level_frr }}{% if rd.policy %} route-map {{ rd.policy }}{% endif %}

{% endfor %}
{% if inst.keychain %}
 area-password md5 <keychain:{{ inst.keychain }}>
{% endif %}
exit
!
{% endfor %}
{% for inst in routing.ospf %}
router ospf{% if inst.vrf %} vrf {{ inst.vrf }}{% endif %}

{% if inst.router_id %}
 ospf router-id {{ inst.router_id }}
{% endif %}
exit
!
{% endfor %}
{% for inst in routing.bgp %}
router bgp {{ inst.asn }}{% if inst.vrf %} vrf {{ inst.vrf }}{% endif %}

{% if inst.router_id %}
 bgp router-id {{ inst.router_id }}
{% endif %}
{% if inst.cluster_id %}
 bgp cluster-id {{ inst.cluster_id }}
{% endif %}
{% if inst.distance %}
 distance bgp {{ inst.distance.ebgp }} {{ inst.distance.ibgp }} {{ inst.distance.local }}
{% endif %}
{% if inst.bestpath_multipath_relax %}
 bgp bestpath as-path multipath-relax
{% endif %}
{% for g in inst.peer_groups %}
 neighbor {{ g.name }} peer-group
{% if g.remote_asn_mode in ("internal", "external") %}
 neighbor {{ g.name }} remote-as {{ g.remote_asn_mode }}
{% elif g.remote_asn %}
 neighbor {{ g.name }} remote-as {{ g.remote_asn }}
{% endif %}
{% if g.update_source %}
 neighbor {{ g.name }} update-source {{ g.update_source }}
{% endif %}
{% if g.bfd %}
 neighbor {{ g.name }} bfd
{% endif %}
{% if g.capability_extended_nexthop %}
 neighbor {{ g.name }} capability extended-nexthop
{% endif %}
{% if g.ttl_security_hops %}
 neighbor {{ g.name }} ttl-security hops {{ g.ttl_security_hops }}
{% endif %}
{% if g.keychain %}
 neighbor {{ g.name }} password <keychain:{{ g.keychain }}>
{% endif %}
{% endfor %}
{% for s in inst.sessions %}
{% set who = s.remote_address or s.interface %}
{% if s.interface %}
 neighbor {{ who }} interface{% if s.peer_group %} peer-group {{ s.peer_group }}{% else %} remote-as {{ s.remote_asn_mode if s.remote_asn_mode in ("internal", "external") else s.remote_asn }}{% endif %}

{% elif s.peer_group %}
 neighbor {{ who }} peer-group {{ s.peer_group }}
{% else %}
 neighbor {{ who }} remote-as {{ s.remote_asn_effective }}
{% if s.update_source %}
 neighbor {{ who }} update-source {{ s.update_source }}
{% endif %}
{% if s.bfd %}
 neighbor {{ who }} bfd
{% endif %}
{% if s.capability_extended_nexthop %}
 neighbor {{ who }} capability extended-nexthop
{% endif %}
{% if s.ttl_security_hops %}
 neighbor {{ who }} ttl-security hops {{ s.ttl_security_hops }}
{% endif %}
{% if s.keychain %}
 neighbor {{ who }} password <keychain:{{ s.keychain }}>
{% endif %}
{% endif %}
{% if s.description %}
 neighbor {{ who }} description {{ s.description }}
{% endif %}
{% endfor %}
{% for af in inst.address_families %}
 address-family {{ af.afi_safi | replace("-", " ") }}
{% if inst.vpn and inst.vrf and af.afi_safi == "ipv4-unicast" %}
{% set vrf = routing.vrfs | selectattr("name", "equalto", inst.vrf) | first %}
  rd vpn export {{ vrf.rd }}
{% for rt in vrf.import_targets %}
  rt vpn import {{ rt }}
{% endfor %}
{% for rt in vrf.export_targets %}
  rt vpn export {{ rt }}
{% endfor %}
{% if inst.vpn.label_export %}
  label vpn export {{ inst.vpn.label_export }}
{% endif %}
{% if inst.vpn.nexthop_export %}
  nexthop vpn export {{ inst.vpn.nexthop_export }}
{% endif %}
{% if inst.vpn.import %}
  import vpn
{% endif %}
{% if inst.vpn.export %}
  export vpn
{% endif %}
{% endif %}
{% for n in af.networks %}
  network {{ n }}
{% endfor %}
{% if af.maximum_paths %}
  maximum-paths {{ af.maximum_paths }}
{% endif %}
{% for rd in af.redistribute %}
  redistribute {{ rd.source }}{% if rd.policy %} route-map {{ rd.policy }}{% endif %}

{% endfor %}
{% for g in inst.peer_groups if af.afi_safi in g.address_families %}
  neighbor {{ g.name }} activate
{% if g.route_reflector_client %}
  neighbor {{ g.name }} route-reflector-client
{% endif %}
{% if g.default_originate %}
  neighbor {{ g.name }} default-originate{% if g.default_originate_policy %} route-map {{ g.default_originate_policy }}{% endif %}

{% endif %}
{% if g.send_community in ("both", "extended") and af.afi_safi != "l2vpn-evpn" %}
  neighbor {{ g.name }} send-community extended
{% endif %}
{% endfor %}
{% for s in inst.sessions if af.afi_safi in s.address_families %}
{% set who = s.remote_address or s.interface %}
  neighbor {{ who }} activate
{% if s.route_reflector_client and not s.route_reflector_client_from_group %}
  neighbor {{ who }} route-reflector-client
{% endif %}
{% if s.default_originate and not s.peer_group %}
  neighbor {{ who }} default-originate{% if s.default_originate_policy %} route-map {{ s.default_originate_policy }}{% endif %}

{% endif %}
{% if s.send_community in ("both", "extended") and not s.peer_group and af.afi_safi != "l2vpn-evpn" %}
  neighbor {{ who }} send-community extended
{% endif %}
{% if af.export_policy %}
  neighbor {{ who }} route-map {{ af.export_policy }} out
{% endif %}
{% if af.import_policy %}
  neighbor {{ who }} route-map {{ af.import_policy }} in
{% endif %}
{% if s.default_originate %}
  neighbor {{ who }} default-originate
{% endif %}
{% if s.maximum_prefix %}
  neighbor {{ who }} maximum-prefix {{ s.maximum_prefix }}{% if s.maximum_prefix_threshold %} {{ s.maximum_prefix_threshold }}{% endif %}{% if s.maximum_prefix_restart %} restart {{ s.maximum_prefix_restart }}{% elif s.maximum_prefix_warning_only %} warning-only{% endif %}

{% endif %}
{% if s.allowas_in %}
  neighbor {{ who }} allowas-in {{ s.allowas_in }}
{% endif %}
{% if s.as_override %}
  neighbor {{ who }} as-override
{% endif %}
{% if s.remove_private_as %}
  neighbor {{ who }} remove-private-AS
{% endif %}
{% if s.soft_reconfiguration %}
  neighbor {{ who }} soft-reconfiguration inbound
{% endif %}
{% endfor %}
{% if af.afi_safi == "l2vpn-evpn" and routing.vtep and not inst.vrf %}
  advertise-all-vni
{% for v in routing.vtep.vnis if v.kind == "l2" %}
  vni {{ v.vni }}
{% if v.rd %}
   rd {{ v.rd }}
{% endif %}
{% for rt in v.import_targets %}
   route-target import {{ rt }}
{% endfor %}
{% for rt in v.export_targets %}
   route-target export {{ rt }}
{% endfor %}
  exit-vni
{% endfor %}
{% endif %}
{% for a in af.advertise %}
  advertise {{ a }}
{% endfor %}
 exit-address-family
{% endfor %}
exit
!
{% endfor %}
{% for name, pl in routing.prefix_lists.items() %}
{% for r in pl.rules %}
ip prefix-list {{ name }} seq {{ r.sequence }} {{ r.action }} {{ r.prefix }}{% if r.ge %} ge {{ r.ge }}{% endif %}{% if r.le %} le {{ r.le }}{% endif %}

{% endfor %}
{% endfor %}
{% for name, pol in routing.policies.items() %}
{% for r in pol.rules %}
route-map {{ name }} {{ r.action }} {{ r.sequence }}
{% for pl in r.match.prefix_lists %}
 match ip address prefix-list {{ pl }}
{% endfor %}
{% if r.set.local_pref %}
 set local-preference {{ r.set.local_pref }}
{% endif %}
exit
{% endfor %}
!
{% endfor %}
{% for r in routing.static_routes %}
ip route {{ r.prefix }} {{ r.next_hop or r.next_hop_interface }}{% if r.vrf %} vrf {{ r.vrf }}{% endif %}{% if r.distance %} {{ r.distance }}{% endif %}

{% endfor %}
```

FRR sends extended communities for EVPN by itself, so `send-community` is only printed for the other families. The L3VNI is on the VRF, and each
VRF has its own `router bgp`.

## The two side by side {#reading-the-two-side-by-side}

| | NX-OS style | FRR |
|---|---|---|
| VRFs | `vrf context`, L3VNI as `vni` | `vrf`, `vni`, `exit-vrf` |
| VLAN and VNI | `vlan N`, `vn-segment` | The `vxlan` interfaces of the bridge, not in `frr.conf` |
| VTEP | `interface nve1`, `member vni` | `advertise-all-vni` under `l2vpn evpn` |
| Peer groups | `template peer`, `inherit peer` | `neighbor X peer-group` |
| BGP in a VRF | `vrf` inside `router bgp` | `router bgp … vrf` for each VRF |

## The routing block {#rendering-a-config}

```
routing:
  vrfs:          [{name, rd, import_targets, export_targets, l3vni, description}]
  static_routes: [{vrf, prefix, kind, next_hop, next_hop_interface, next_hop_vrf,
                   table, distance, metric, tag, bfd, description}]
  policy_rules:  [{family, priority, action, table, vrf, from, to, iif, oif,
                   fwmark, invert, description}]     # sorted by family, then priority
  bgp:           [{vrf, asn, router_id, cluster_id, graceful_restart, bfd, rpki_caches,
                   address_families: [{afi_safi, networks, maximum_paths, maximum_paths_ibgp,
                                       import_policy, export_policy, redistribute: [{source, policy, metric}]}],
                   sessions: [{name, peer_group, remote_asn, remote_asn_mode, kind, local_asn,
                               local_address: {address, cidr, interface}, remote_address, interface,
                               peer_device, address_families, import_policy, export_policy, bfd,
                               ebgp_multihop, update_source, next_hop_self, route_reflector_client,
                               send_community, keepalive, hold_time, keychain, default_originate,
                               maximum_prefix, maximum_prefix_threshold,
                               maximum_prefix_restart, maximum_prefix_warning_only,
                               allowas_in, as_override, remove_private_as,
                               soft_reconfiguration, extra,
                               afs: [{afi_safi, activate, import_policy, export_policy,
                                      prefix_list_in, prefix_list_out, default_originate,
                                      default_originate_policy, next_hop_self,
                                      route_reflector_client, soft_reconfiguration,
                                      as_override, remove_private_as, send_community,
                                      allowas_in, maximum_prefix, maximum_prefix_threshold,
                                      maximum_prefix_restart,
                                      maximum_prefix_warning_only, extra}],
                               af_by_name: {AFI_SAFI: <the active afs row>}}],
                   peer_groups: [{name, ..., afs, af_by_name}]}]  # only the groups this instance's sessions use
  ospf:          [{vrf, process_id, version, router_id, reference_bandwidth, passive_by_default,
                   default_originate, bfd, redistribute: [...],
                   areas: [{area_id, name, kind}],
                   interfaces: [{interface, area, cost, network_type, passive, priority, hello, dead,
                                 bfd, mtu_ignore, authentication, keychain}]}]
  isis:          [{vrf, process, net, router_id, level, metric_style, bfd, authentication, keychain,
                   redistribute: [...],
                   interfaces: [{interface, families, level, metric, metric_l2, network_type, passive,
                                 hello_interval, hello_multiplier, bfd, authentication, keychain}]}]
  eigrp:         [{vrf, asn, name, router_id, k_values, variance, maximum_paths, passive_by_default,
                   stub, bfd, redistribute: [...],
                   interfaces: [{interface, passive, hello_interval, hold_time, bandwidth_percent,
                                 split_horizon, summary_addresses, bfd, authentication, keychain}]}]
  by_interface:  {NAME: {vrf, ospf: {process_id, version, area, cost, ...} | null,
                         isis: {process, families, level, metric, ...} | null,
                         eigrp: {asn, name, passive, summary_addresses, ...} | null,
                         fhrp: [{protocol, group_id, name, virtual_ip, cidr, priority,
                                 auth_type, key_set, key_placeholder}],
                         gateway: "10.100.0.1/24" | null}}
  vtep:          {source_interface, source_ip, anycast_ip, anycast_gateway_mac, arp_suppression,
                  vnis: [{vni, name, kind: l2|l3, vlan, vlan_name, vrf, interface, rd,
                          import_targets, export_targets, ingress_replication,
                          mcast_group, extra}]} | null
  policies:      {NAME: {rules: [{sequence, action, match: {...}, set: {...}, continue}]}}
  prefix_lists:  {NAME: {family, rules: [{sequence, action, prefix, ge, le}]}}
  community_lists: {NAME: {kind, rules: [...]}}
  as_path_lists: {NAME: {rules: [{sequence, action, regex}]}}
  communities:   [{value, kind, name}]
  keychains:     [{name, algorithm, key_set}]
  bfd_profiles:  [{name, min_tx, min_rx, multiplier, echo}]
  rpki_caches:   [{name, address, port, transport, preference, ssh_username,
                   ssh_host_key, key_set}]   # the caches this box's BGP instances name, by preference
  keychain_by_name, bfd_profile_by_name: the same two, keyed by name
```

### What to know {#one-shape-everywhere}

- `vrf` is a name, and `null` for the Global table. Each row also has its `id`.
- `vrfs` has every VRF the device needs, also those of its VNIs.
- `policies` and the lists have only what this device uses.
- Values of sessions are the ones in use, after the [peer group](routing/bgp.md#peer-groups) and the instance. `remote_asn_mode` is `asn`,
  `external` or `internal`.
- `s.af_by_name[family]` has the settings of a session in one family. `af.afi_safi in s.af_by_name` means that it is turned on there.
- A `keychain` or `bfd_profile` on a row is a name. The details are in `keychain_by_name` and `bfd_profile_by_name`. No profile means the timers of
  the device.
- `af.advertise` is the list of `advertise … unicast` lines for `l2vpn-evpn`.
- `by_interface[port]` has all about one port. `gateway` is the anycast address with its mask, and `nd` its router advertisements (`ra`,
  `ra_interval`, `prefix`).
- `by_interface[port].es` is the Ethernet segment. `df_preference` is the one in use on this port, `segment_df_preference` the default.
  `ethernet_segments` and `es_count` are for the device, and `by_interface[port].evpn_mh_uplink` marks the ports to the spines.
- `inst.level_frr` of IS-IS is written as FRR does, such as `level-2-only`.
- `ldp` is the LDP instance, or `null`.
- `extra` on instances, sessions and interfaces has what you stored through the API.
- For a VM, `vtep`, `ldp`, FHRP groups and Ethernet segments are empty.

A different route map in each family:

```jinja
{% for af in b.address_families %}
 address-family {{ af.afi_safi|replace("-", " ") }}
{% for s in b.sessions if af.afi_safi in s.af_by_name %}{% set a = s.af_by_name[af.afi_safi] %}
  neighbor {{ s.remote_address }} activate
{% if a.import_policy %}  neighbor {{ s.remote_address }} route-map {{ a.import_policy }} in
{% endif %}{% if a.export_policy %}  neighbor {{ s.remote_address }} route-map {{ a.export_policy }} out
{% endif %}{% if a.prefix_list_out %}  neighbor {{ s.remote_address }} prefix-list {{ a.prefix_list_out }} out
{% endif %}{% endfor %}
 exit-address-family
{% endfor %}
```

### Static routes and source routing {#static-route-fragments}

IOS style:

```jinja
{% for r in routing.static_routes %}
ip route {% if r.vrf %}vrf {{ r.vrf }} {% endif %}{{ r.prefix | host }} {{ r.prefix | netmask }} {{ r.next_hop or r.next_hop_interface }}{% if r.distance %} {{ r.distance }}{% endif %}

{% endfor %}
```

A management interface with its own table on Linux:

```jinja
{% for r in routing.static_routes if r.table %}
    post-up ip route replace {{ r.prefix|replace("0.0.0.0/0", "default") }} via {{ r.next_hop }} dev {{ r.next_hop_interface }} table {{ r.table }}
{% endfor %}
{% for p in routing.policy_rules %}
    post-up ip rule add{% if p.invert %} not{% endif %}{% if p.from %} from {{ p.from }}{% endif %}{% if p.to %} to {{ p.to }}{% endif %} lookup {{ p.table or p.vrf }} priority {{ p.priority }}
{% endfor %}
```

### EIGRP on IOS

```jinja
{% for inst in routing.eigrp %}
router eigrp {{ inst.name or inst.asn }}
{% if inst.name %}
 address-family ipv4 unicast autonomous-system {{ inst.asn }}
{% endif %}
{% if inst.router_id %}
 eigrp router-id {{ inst.router_id }}
{% endif %}
{% if inst.k_values %}
 metric weights 0 {{ inst.k_values }}
{% endif %}
{% if inst.stub %}
 eigrp stub connected summary
{% endif %}
{% for r in inst.redistribute %}
 redistribute {{ r.source }}{% if r.policy %} route-map {{ r.policy }}{% endif %}

{% endfor %}
{% for i in inst.interfaces if i.passive %}
 passive-interface {{ i.interface }}
{% endfor %}
{% endfor %}
```

## In Ansible

The block is in the inventory as `danbyte.routing`: always for one device (`GET /api/devices/<id>/inventory/`), and for all with
`GET /api/inventory/ansible/?routing=1`.
