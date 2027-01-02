"""BGP: an instance per device and table, its address families, sessions
whose unset fields come from the peer group, a far end that is an address
or an interface, and the mirror session on the peer device.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from api.models import (
    ASN,
    VRF,
    Device,
    DeviceType,
    Interface,
    IPAddress,
    Manufacturer,
    Prefix,
    Site,
)
from api.status_registry import seed_builtin_statuses
from core.models import Organization, Tenant

from .models import BGPInstance, BGPPeerGroup, BGPSession, RoutingPolicy
from .render import routing_context

User = get_user_model()


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        seed_builtin_statuses(self.tenant)
        site = Site.objects.create(tenant=self.tenant, name="DC1")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="C", slug="c")
        dt = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr, model="X")
        self.leaf = Device.objects.create(tenant=self.tenant, name="leaf1", device_type=dt, site=site)
        self.spine = Device.objects.create(tenant=self.tenant, name="spine1", device_type=dt, site=site)
        self.as65001 = ASN.objects.create(tenant=self.tenant, asn=65001)
        self.lo_leaf = Interface.objects.create(device=self.leaf, name="lo0")
        self.lo_spine = Interface.objects.create(device=self.spine, name="lo0")
        self.swp1 = Interface.objects.create(device=self.leaf, name="swp1")
        net = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        self.ip_leaf = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.11", prefix=net,
            assigned_device=self.leaf, assigned_interface=self.lo_leaf,
        )
        self.ip_spine = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.1", prefix=net,
            assigned_device=self.spine, assigned_interface=self.lo_spine,
        )
        self.vrf = VRF.objects.create(tenant=self.tenant, name="CUST")
        self.policy = RoutingPolicy.objects.create(tenant=self.tenant, name="SPINES-IN")
        admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _post(self, url, body):
        return self.client.post(url, body, format="json")

    def _instance(self, device=None, vrf=None):
        return BGPInstance.objects.create(
            tenant=self.tenant, device=device or self.leaf, vrf=vrf, asn=self.as65001,
            router_id="10.0.0.11",
        )


class InstanceTests(_Base):
    def test_one_per_device_and_table(self):
        r = self._post("/api/routing/bgp-instances/", {
            "device_id": str(self.leaf.id), "asn_id": str(self.as65001.id),
            "router_id": " 10.0.0.11 ",
        })
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["router_id"], "10.0.0.11")
        r = self._post("/api/routing/bgp-instances/", {
            "device_id": str(self.leaf.id), "asn_id": str(self.as65001.id),
        })
        self.assertEqual(r.status_code, 409)
        r = self._post("/api/routing/bgp-instances/", {
            "device_id": str(self.leaf.id), "asn_id": str(self.as65001.id),
            "vrf_id": str(self.vrf.id),
        })
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(
            self.client.get(f"/api/routing/bgp-instances/?device={self.leaf.id}&vrf=global").json()["count"], 1
        )

    def test_address_family_rows_with_redistribution(self):
        inst = self._instance()
        r = self._post("/api/routing/bgp-address-families/", {
            "instance_id": str(inst.id), "afi_safi": "ipv4-unicast",
            "networks": ["10.10.0.0/16"], "maximum_paths": 4,
            "export_policy_id": str(self.policy.id),
            "redistributions": [{"source": "connected", "policy_id": str(self.policy.id)}],
        })
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["export_policy"]["name"], "SPINES-IN")
        self.assertEqual(body["redistributions"][0]["source"], "connected")
        r = self._post("/api/routing/bgp-address-families/", {
            "instance_id": str(inst.id), "afi_safi": "ipv4-unicast",
        })
        self.assertEqual(r.status_code, 409)
        r = self._post("/api/routing/bgp-address-families/", {
            "instance_id": str(inst.id), "afi_safi": "ipv6-unicast", "networks": ["10.10.0.1/16"],
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("networks", r.json())
        inst_body = self.client.get(f"/api/routing/bgp-instances/{inst.id}/").json()
        self.assertEqual(inst_body["address_families"][0]["afi_safi"], "ipv4-unicast")
        self.assertEqual(inst_body["session_count"], 0)
        # EVPN: the type-5 leak flags, on the row and as ready-made lines in
        # the render; the collection names the instance the row is under.
        r = self._post("/api/routing/bgp-address-families/", {
            "instance_id": str(inst.id), "afi_safi": "l2vpn-evpn",
            "advertise_ipv4_unicast": True,
        })
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.json()["advertise_ipv4_unicast"])
        self.assertEqual(r.json()["instance"]["id"], str(inst.id))
        rows = self.client.get("/api/routing/bgp-address-families/").json()["results"]
        self.assertEqual({x["instance"]["id"] for x in rows}, {str(inst.id)})
        afs = {a["afi_safi"]: a for a in routing_context(inst.device)["bgp"][0]["address_families"]}
        self.assertEqual(afs["l2vpn-evpn"]["advertise"], ["ipv4 unicast"])
        self.assertEqual(afs["ipv4-unicast"]["advertise"], [])


class SessionTests(_Base):
    def setUp(self):
        super().setUp()
        self.inst = self._instance()
        self.group = BGPPeerGroup.objects.create(
            tenant=self.tenant, name="SPINES", remote_asn=65000,
            address_families=["ipv4-unicast", "l2vpn-evpn"], bfd=True,
            keepalive=3, hold_time=9, import_policy=self.policy,
            update_source="lo0",
        )

    def test_without_address_families_there_is_an_empty_list(self):
        """(#663)"""
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "10.0.0.1",
            "remote_asn": 65009})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["effective"]["address_families"], [])

    def test_inherits_from_the_group_and_overrides(self):
        self.group.maximum_prefix = 1000
        self.group.allowas_in = 1
        self.group.soft_reconfiguration = True
        self.group.save()
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "peer_group_id": str(self.group.id),
            "remote_address": "10.0.0.1", "local_address_id": str(self.ip_leaf.id),
            "hold_time": 30, "as_override": True,
        })
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        eff = body["effective"]
        self.assertEqual(eff["remote_asn"], 65000)
        self.assertEqual(eff["address_families"], ["ipv4-unicast", "l2vpn-evpn"])
        self.assertTrue(eff["bfd"])
        self.assertEqual(eff["keepalive"], 3)
        self.assertEqual(eff["hold_time"], 30)  # own value wins
        self.assertEqual((eff["maximum_prefix"], eff["allowas_in"]), (1000, 1))
        self.assertTrue(eff["soft_reconfiguration"])
        self.assertTrue(eff["as_override"])  # own
        self.assertIsNone(eff["default_originate"])
        self.assertEqual(eff["import_policy"]["name"], "SPINES-IN")
        self.assertEqual(eff["local_asn"], 65001)  # from the instance
        self.assertEqual(eff["kind"], "ebgp")  # 65001 → 65000
        self.assertEqual(eff["update_source"], "lo0")  # from the local address
        # The stored row keeps the nulls, so the group still governs later.
        self.assertIsNone(body["remote_asn"])
        self.assertIsNone(body["keepalive"])
        # The far address was in IPAM on spine1: linked, and the peer device set.
        self.assertEqual(body["remote_address_obj"]["ip_address"], "10.0.0.1")
        self.assertEqual(body["peer_device"]["name"], "spine1")

    def test_remote_asn_must_come_from_somewhere(self):
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "192.0.2.1",
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("remote_asn", r.json())
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "192.0.2.1",
            "remote_asn": 64512,
        })
        self.assertEqual(r.status_code, 201, r.content)
        self.assertIsNone(r.json()["remote_address_obj"])

    def test_unnumbered_peering_on_an_interface(self):
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "interface_id": str(self.swp1.id),
            "remote_asn_mode": "external",
        })
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["interface"]["name"], "swp1")
        # Both, or neither, is refused; another device's port is refused.
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "interface_id": str(self.swp1.id),
            "remote_address": "10.0.0.1", "remote_asn": 1,
        })
        self.assertEqual(r.status_code, 400)
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_asn": 1,
        })
        self.assertEqual(r.status_code, 400)
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "interface_id": str(self.lo_spine.id),
            "remote_asn_mode": "external",
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("interface", r.json())
        # The same port twice on one instance is one session.
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "interface_id": str(self.swp1.id),
            "remote_asn_mode": "external",
        })
        self.assertEqual(r.status_code, 409)

    def test_local_address_must_be_on_the_device_and_in_the_table(self):
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "10.0.0.1",
            "remote_asn": 65000, "local_address_id": str(self.ip_spine.id),
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("local_address", r.json())

    def test_address_family_validation(self):
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "10.0.0.1",
            "remote_asn": 65000, "address_families": ["ipv4-multicast"],
        })
        self.assertEqual(r.status_code, 400)
        self.assertIn("address_families", r.json())

    def test_create_peer_writes_the_mirror(self):
        far = BGPInstance.objects.create(
            tenant=self.tenant, device=self.spine, asn=self.as65001, router_id="10.0.0.1",
        )
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "peer_group_id": str(self.group.id),
            "remote_address": "10.0.0.1", "local_address_id": str(self.ip_leaf.id),
        })
        sid = r.json()["id"]
        r = self.client.post(f"/api/routing/bgp-sessions/{sid}/create-peer/")
        self.assertEqual(r.status_code, 201, r.content)
        mirror = r.json()
        self.assertEqual(mirror["instance"]["device"]["name"], "spine1")
        self.assertEqual(mirror["remote_address"], "10.0.0.11")
        self.assertEqual(mirror["local_address"]["ip_address"], "10.0.0.1")
        self.assertEqual(mirror["remote_asn"], 65001)
        self.assertEqual(mirror["effective"]["kind"], "ibgp")  # same AS both ends
        self.assertEqual(mirror["effective"]["address_families"], ["ipv4-unicast", "l2vpn-evpn"])
        self.assertEqual(mirror["peer_session"]["device"]["name"], "leaf1")
        near = self.client.get(f"/api/routing/bgp-sessions/{sid}/").json()
        self.assertEqual(near["peer_session"]["id"], mirror["id"])
        # A second time: already paired.
        r = self.client.post(f"/api/routing/bgp-sessions/{sid}/create-peer/")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(BGPSession.objects.filter(instance=far).count(), 1)

    def test_sessions_draw_on_the_topology_map(self):
        # The far end runs its own AS, so the mirror lands in an instance there.
        BGPInstance.objects.create(
            tenant=self.tenant, device=self.spine,
            asn=ASN.objects.create(tenant=self.tenant, asn=65000),
        )
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "peer_group_id": str(self.group.id),
            "remote_address": "10.0.0.1", "local_address_id": str(self.ip_leaf.id),
        })
        self.assertEqual(r.status_code, 201, r.content)
        sid = r.json()["id"]
        r = self.client.post(f"/api/routing/bgp-sessions/{sid}/create-peer/")
        self.assertEqual(r.status_code, 201, r.content)
        edges = self.client.get("/api/routing/topology/bgp/").json()["edges"]
        self.assertEqual(len(edges), 1)  # both directions, one line
        e = edges[0]
        self.assertEqual({e["source"], e["target"]}, {f"dev:{self.leaf.id}", f"dev:{self.spine.id}"})
        self.assertEqual(e["type"], "bgp")
        self.assertEqual(len(e["data"]["sessions"]), 2)
        self.assertEqual(e["data"]["kind"], "ebgp")
        self.assertEqual(sorted(p for pair in e["data"]["pairs"] for p in pair.values()),
                         ["AS65000", "AS65001"])
        self.assertIn("ipv4-unicast", e["data"]["address_families"])
        other = Site.objects.create(tenant=self.tenant, name="Elsewhere")
        self.assertEqual(
            self.client.get(f"/api/routing/topology/bgp/?site={other.id}").json()["edges"], []
        )

    def test_filters_and_tenant_isolation(self):
        BGPSession.objects.create(
            tenant=self.tenant, instance=self.inst, peer_group=self.group,
            remote_address="10.0.0.1",
        )
        BGPSession.objects.create(
            tenant=self.tenant, instance=self.inst, remote_address="192.0.2.9",
            remote_asn=64512, address_families=["ipv6-unicast"],
        )
        get = lambda q: self.client.get(f"/api/routing/bgp-sessions/?{q}").json()["count"]  # noqa: E731
        self.assertEqual(get(f"device={self.leaf.id}"), 2)
        self.assertEqual(get(f"peer_group={self.group.id}"), 1)
        self.assertEqual(get("af=l2vpn-evpn"), 1)
        self.assertEqual(get("af=ipv6-unicast"), 1)
        self.assertEqual(get("search=64512"), 1)
        self.assertEqual(get("remote_asn=65000"), 0)  # stored on the group, not the row
        foreign = BGPPeerGroup.objects.create(tenant=self.other, name="X", remote_asn=1)
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "10.9.9.9",
            "peer_group_id": str(foreign.id),
        })
        self.assertEqual(r.status_code, 400)


class FabricKnobTests(_Base):
    """The session capabilities an EVPN fabric turns on everywhere, and the
    instance-level distance and multipath settings a provider PE runs."""

    def test_capabilities_resolve_session_to_group_and_reach_the_context(self):
        inst = self._instance()
        inst.distance_ebgp, inst.distance_ibgp, inst.distance_local = 120, 200, 200
        inst.bestpath_multipath_relax = True
        inst.save()
        have_default = RoutingPolicy.objects.create(
            tenant=self.tenant, name="HAVE-DEFAULT"
        )
        group = BGPPeerGroup.objects.create(
            tenant=self.tenant, name="FABRIC", remote_asn_mode="internal",
            capability_extended_nexthop=True, ttl_security_hops=1,
            route_reflector_client=True,
        )
        BGPSession.objects.create(
            tenant=self.tenant, instance=inst, peer_group=group,
            remote_address="10.0.0.1", local_address=self.ip_leaf,
            default_originate=True, default_originate_policy=have_default,
        )
        BGPSession.objects.create(
            tenant=self.tenant, instance=inst, remote_address="10.0.0.2",
            remote_asn=65000, ttl_security_hops=2, route_reflector_client=False,
        )

        b = routing_context(self.leaf)["bgp"][0]

        self.assertEqual(b["distance"], {"ebgp": 120, "ibgp": 200, "local": 200})
        self.assertTrue(b["bestpath_multipath_relax"])
        by_addr = {s["remote_address"]: s for s in b["sessions"]}
        grouped, own = by_addr["10.0.0.1"], by_addr["10.0.0.2"]
        self.assertTrue(grouped["capability_extended_nexthop"])
        self.assertEqual(grouped["ttl_security_hops"], 1)
        # "internal" prints as the local AS number, the way a running config has it.
        self.assertEqual(grouped["remote_asn_effective"], self.as65001.asn)
        self.assertEqual(own["remote_asn_effective"], 65000)
        self.assertEqual(grouped["default_originate_policy"], "HAVE-DEFAULT")
        # The group says it; the session did not - a template prints it once.
        self.assertTrue(grouped["route_reflector_client_from_group"])
        self.assertFalse(own["route_reflector_client_from_group"])
        self.assertFalse(own["capability_extended_nexthop"])
        self.assertEqual(own["ttl_security_hops"], 2)
        self.assertEqual(b["peer_groups"][0]["ttl_security_hops"], 1)
        # A policy named only by default-originate still lands in the closure.
        self.assertIn("HAVE-DEFAULT", routing_context(self.leaf)["policies"])

    def test_distance_takes_all_three_or_none(self):
        res = self._post("/api/routing/bgp-instances/", {
            "device_id": str(self.spine.id), "asn_id": str(self.as65001.id),
            "distance_ebgp": 120,
        })
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("together", str(res.json()))


class RenderTests(_Base):
    def test_bgp_block_and_policy_closure(self):
        inst = self._instance()
        group = BGPPeerGroup.objects.create(
            tenant=self.tenant, name="SPINES", remote_asn=65000,
            address_families=["ipv4-unicast", "l2vpn-evpn"], import_policy=self.policy,
        )
        BGPSession.objects.create(
            tenant=self.tenant, instance=inst, peer_group=group,
            remote_address="10.0.0.1", local_address=self.ip_leaf,
        )
        BGPSession.objects.create(
            tenant=self.tenant, instance=inst, interface=self.swp1, remote_asn_mode="external",
        )
        ctx = routing_context(self.leaf)
        bgp = ctx["bgp"][0]
        self.assertEqual(bgp["asn"], 65001)
        self.assertEqual(bgp["router_id"], "10.0.0.11")
        self.assertEqual([s["remote_address"] or s["interface"] for s in bgp["sessions"]],
                         ["10.0.0.1", "swp1"])
        s0 = bgp["sessions"][0]
        self.assertEqual(s0["peer_group"], "SPINES")
        self.assertEqual(s0["import_policy"], "SPINES-IN")
        self.assertEqual(s0["local_address"], {"address": "10.0.0.11", "cidr": "10.0.0.11/24", "interface": "lo0"})
        self.assertEqual(s0["update_source"], "lo0")
        self.assertEqual(bgp["peer_groups"][0]["name"], "SPINES")
        self.assertEqual(bgp["sessions"][1]["remote_asn_mode"], "external")
        self.assertEqual(bgp["sessions"][1]["kind"], "ebgp")
        self.assertEqual(bgp["sessions"][0]["kind"], "ebgp")
        # The policy the group references is in the closure; nothing else.
        self.assertEqual(list(ctx["policies"]), ["SPINES-IN"])
        RoutingPolicy.objects.create(tenant=self.tenant, name="UNUSED")
        self.assertEqual(list(routing_context(self.leaf)["policies"]), ["SPINES-IN"])

    def test_frr_fragment(self):
        from api.models import ExportTemplate

        inst = self._instance()
        BGPSession.objects.create(
            tenant=self.tenant, instance=inst, remote_address="10.0.0.1", remote_asn=65000,
            local_address=self.ip_leaf, address_families=["ipv4-unicast"], bfd=True,
        )
        t = ExportTemplate.objects.create(
            tenant=self.tenant, name="frr", object_type="device", template_code=(
                "{% for b in routing.bgp %}router bgp {{ b.asn }}{% if b.vrf %} vrf {{ b.vrf }}{% endif %}\n"
                "{% if b.router_id %} bgp router-id {{ b.router_id }}\n{% endif %}"
                "{% for s in b.sessions %} neighbor {{ s.remote_address or s.interface }} remote-as "
                "{{ s.remote_asn if s.remote_asn_mode == 'asn' else s.remote_asn_mode }}\n"
                "{% if s.update_source %} neighbor {{ s.remote_address or s.interface }} update-source {{ s.update_source }}\n{% endif %}"
                "{% if s.bfd %} neighbor {{ s.remote_address or s.interface }} bfd\n{% endif %}"
                "{% endfor %}{% endfor %}"
            ),
        )
        r = self.client.get(f"/api/devices/{self.leaf.id}/render/?template={t.id}")
        self.assertEqual(r.status_code, 200, r.content)
        out = r.json()["output"]
        # trim_blocks eats the newline after an {% endif %}, as in every template.
        self.assertIn("router bgp 65001 bgp router-id 10.0.0.11", out)
        self.assertIn(" neighbor 10.0.0.1 remote-as 65000", out)
        self.assertIn(" neighbor 10.0.0.1 update-source lo0", out)
        self.assertIn(" neighbor 10.0.0.1 bfd", out)


class VrfLiteHandoffTests(_Base):
    """A CE <-> SD-WAN handoff: the /31 is filed under the customer VRF (the
    CE's side), while on the SD-WAN router the same net sits on an interface
    in the global table. The SD-WAN session sources from it."""

    def setUp(self):
        super().setUp()
        dt = self.leaf.device_type
        self.ce = Device.objects.create(
            tenant=self.tenant, name="ce1", device_type=dt, site=self.leaf.site
        )
        self.wan0 = Interface.objects.create(device=self.leaf, name="wan0")
        self.ge0 = Interface.objects.create(device=self.ce, name="ge0", vrf=self.vrf)
        net = Prefix.objects.create(tenant=self.tenant, cidr="192.0.2.0/31", vrf=self.vrf)
        self.sdwan_ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="192.0.2.0", prefix=net,
            assigned_device=self.leaf, assigned_interface=self.wan0,
        )
        self.ce_ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="192.0.2.1", prefix=net,
            assigned_device=self.ce, assigned_interface=self.ge0,
        )
        self.assertEqual(self.sdwan_ip.vrf_id, self.vrf.id)
        self.inst = self._instance()  # global table

    def session(self, ip, **extra):
        return self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "192.0.2.1",
            "remote_asn": 65010, "local_address_id": str(ip.id), **extra,
        })

    def test_the_handoff_sources_from_its_global_interface(self):
        r = self.session(self.sdwan_ip)
        self.assertEqual(r.status_code, 201, r.content)
        s = BGPSession.objects.get(pk=r.json()["id"])
        # The far end is found in the transfer net, though not in this table.
        self.assertEqual(s.remote_address_obj_id, self.ce_ip.id)
        self.assertEqual(s.peer_device_id, self.ce.id)
        session = routing_context(self.leaf)["bgp"][0]["sessions"][0]
        self.assertEqual(session["update_source"], "wan0")
        self.assertEqual(session["local_address"]["interface"], "wan0")
        # And a PATCH of an existing session is accepted the same way.
        r = self.client.patch(
            f"/api/routing/bgp-sessions/{s.id}/",
            {"local_address_id": str(self.sdwan_ip.id), "ebgp_multihop": 2}, format="json",
        )
        self.assertEqual(r.status_code, 200, r.content)

    def test_the_ce_side_keeps_the_old_rule(self):
        ce_inst = BGPInstance.objects.create(
            tenant=self.tenant, device=self.ce, vrf=self.vrf, asn=self.as65001,
        )
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(ce_inst.id), "remote_address": "192.0.2.0",
            "remote_asn": 65001, "local_address_id": str(self.ce_ip.id),
        })
        self.assertEqual(r.status_code, 201, r.content)

    def test_an_address_on_another_device_is_refused(self):
        r = self.session(self.ce_ip)
        self.assertEqual(r.status_code, 400)
        self.assertIn("not on this device", str(r.json()["local_address"]))

    def test_an_interface_in_another_vrf_is_refused(self):
        other = VRF.objects.create(tenant=self.tenant, name="OTHER")
        wan1 = Interface.objects.create(device=self.leaf, name="wan1", vrf=other)
        net = Prefix.objects.create(tenant=self.tenant, cidr="198.51.100.0/31", vrf=self.vrf)
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="198.51.100.0", prefix=net,
            assigned_device=self.leaf, assigned_interface=wan1,
        )
        r = self.session(ip)
        self.assertEqual(r.status_code, 400)
        msg = str(r.json()["local_address"])
        self.assertIn("another table", msg)
        self.assertIn("routes in the global table", msg)

    def test_an_address_on_no_interface_follows_its_prefix(self):
        net = Prefix.objects.create(tenant=self.tenant, cidr="198.51.100.8/31", vrf=self.vrf)
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="198.51.100.8", prefix=net,
            assigned_device=self.leaf,
        )
        r = self.session(ip)
        self.assertEqual(r.status_code, 400)
        self.assertIn("another table", str(r.json()["local_address"]))
        # In the instance's table it is fine, interface or not; and no
        # interface means no update-source.
        ip_global = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.20", prefix=self.ip_leaf.prefix,
            assigned_device=self.leaf,
        )
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(self.inst.id), "remote_address": "10.0.0.21",
            "remote_asn": 65010, "local_address_id": str(ip_global.id),
        })
        self.assertEqual(r.status_code, 201, r.content)
        s = BGPSession.objects.get(pk=r.json()["id"])
        self.assertEqual(s.effective()["update_source"], "")

    def test_a_vrf_instance_takes_an_interface_in_that_vrf(self):
        # The mirror image: a global prefix configured on a VRF interface.
        lan = Interface.objects.create(device=self.leaf, name="lan0", vrf=self.vrf)
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.30", prefix=self.ip_leaf.prefix,
            assigned_device=self.leaf, assigned_interface=lan,
        )
        vrf_inst = self._instance(vrf=self.vrf)
        r = self._post("/api/routing/bgp-sessions/", {
            "instance_id": str(vrf_inst.id), "remote_address": "10.0.0.31",
            "remote_asn": 65010, "local_address_id": str(ip.id),
        })
        self.assertEqual(r.status_code, 201, r.content)

    def test_create_peer_lands_in_the_ce_vrf(self):
        ce_inst = BGPInstance.objects.create(
            tenant=self.tenant, device=self.ce, vrf=self.vrf,
            asn=ASN.objects.create(tenant=self.tenant, asn=65010),
        )
        r = self.session(self.sdwan_ip)
        self.assertEqual(r.status_code, 201, r.content)
        r = self.client.post(f"/api/routing/bgp-sessions/{r.json()['id']}/create-peer/")
        self.assertEqual(r.status_code, 201, r.content)
        mirror = BGPSession.objects.get(pk=r.json()["id"])
        self.assertEqual(mirror.instance_id, ce_inst.id)
        self.assertEqual(mirror.local_address_id, self.ce_ip.id)
        self.assertEqual(mirror.effective()["update_source"], "ge0")
