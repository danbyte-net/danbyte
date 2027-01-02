"""Which types a change set takes, that every endpoint is placed, and that
each type goes in, live, and back out without touching anything outside the
database before it is certain."""
from __future__ import annotations

import contextlib
import socket
import uuid
from unittest import mock

import django_rq
from django.apps import apps
from django.core.files.storage import FileSystemStorage
from django.core.mail import EmailMessage
from django.test import SimpleTestCase
from django.urls import URLResolver, get_resolver
from rq import Queue

from api.models import (
    ASN,
    VRF,
    Cluster,
    ClusterType,
    Contact,
    Device,
    Interface,
    IPAddress,
    Location,
    Manufacturer,
    ModuleType,
    Prefix,
    Rack,
    RackType,
    Site,
    VirtualMachine,
)
from api.object_writes import viewset_for
from core import ssrf
from core.trial import KeptLocal, inside_only, leaving
from integrations import winrm_client
from integrations.models import (
    DhcpReservation,
    DhcpScope,
    DnsRecord,
    DnsZone,
    WindowsServerConnection,
)

from . import change_set_types as types
from . import undo as undoing
from .change_sets import COLLECTABLE
from .models import ChangeSet, MergeCopy, PlannedChange
from .tests_undo import _Undo, snapshot

WRITES = {"post": "create", "patch": "partial_update", "delete": "destroy"}


def endpoints() -> dict[str, set]:
    """``{type or viewset name: the writes it answers}`` of every viewset."""
    found: dict[str, set] = {}

    def walk(patterns):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns)
                continue
            cls = getattr(p.callback, "cls", None)
            if cls is None or cls.__module__.startswith("danbyte_example_plugin"):
                continue
            acts = getattr(p.callback, "actions", None) or {}
            does = {a for m, a in WRITES.items()
                    if acts.get(m) == a and m in cls.http_method_names}
            if does:
                model = getattr(getattr(cls, "queryset", None), "model", None)
                found.setdefault(model._meta.label_lower if model else cls.__name__,
                                 set()).update(does)

    walk(get_resolver().url_patterns)
    return found


class PlacedTests(SimpleTestCase):
    def test_every_endpoint_is_in_one_group(self):
        placed = [*types.TAKEN, *types.NEVER, *types.LATER]
        self.assertEqual(sorted(placed), sorted(set(placed)), "in two groups")
        missing = sorted(endpoints().keys() - set(placed))
        self.assertEqual(missing, [], "New endpoint: put its type in TAKEN, NEVER or LATER "
                                      "(planning/change_set_types.py)")
        self.assertEqual(sorted(set(placed) - endpoints().keys()), [], "no such endpoint")

    def test_what_is_taken_has_its_viewset_and_can_be_undone(self):
        for label in types.TAKEN:
            model = apps.get_model(label)
            self.assertIsNotNone(viewset_for(model), label)
            self.assertEqual(undoing.wants(model), "copy", label)


@contextlib.contextmanager
def nothing_leaves(case):
    """Fails the test on a call, mail, queued job or file from inside. Asking
    our own Redis is no call: a source's page reads there whether it syncs."""
    left = []
    redis = django_rq.get_connection("default").connection_pool.connection_kwargs
    ours = (redis.get("host"), redis.get("port"))

    def trap(what, passes=None):
        def go(*args, **kw):
            if passes is not None and args[:2] == ours:
                return passes(*args, **kw)
            left.append(f"{what}: {args[1:3]}")
            raise AssertionError(left[-1])
        return go

    with (mock.patch.object(socket, "create_connection", trap("connection")),
          mock.patch.object(socket, "getaddrinfo", trap("lookup", socket.getaddrinfo)),
          mock.patch.object(EmailMessage, "send", trap("mail")),
          mock.patch.object(Queue, "enqueue", trap("job")),
          mock.patch.object(FileSystemStorage, "save", trap("file")),
          mock.patch.object(FileSystemStorage, "delete", trap("file"))):
        yield
    case.assertEqual(left, [])


def facts(label, tables):
    """``tables[label]`` without what an undone edit makes anew: the ids of
    rows a form writes with their object, and when something was worked out."""
    rows = tables[label]
    if label == "api.applicationgroupmember":
        return sorted((r["group_id"], r["application_id"], r["version"], r["position"])
                      for r in rows.values())
    return {pk: {k: v for k, v in r.items() if k != "resolved_at"} for pk, r in rows.items()}


class _EveryType(_Undo):
    """Each type added after the first ones: added, edited and deleted through
    a set. Nothing leaves while that is collected, reviewed or merged, and the
    undo leaves the tables as they were."""

    def setUp(self):
        super().setUp()
        t = self.tenant
        self.dev = self._device(name="host")
        self.other = self._device(name="other")
        self.port = Interface.objects.create(device=self.dev, name="Gi9", type="1000base-t")
        self.far = Interface.objects.create(device=self.other, name="Gi9", type="1000base-t")
        maker = Manufacturer.objects.create(tenant=t, name="Maker", slug="maker")
        self.mtype = ModuleType.objects.create(tenant=t, manufacturer=maker, name="MT")
        self.site = self.dev.site
        self.rack = Rack.objects.create(tenant=t, name="RK", site=self.site)
        Device.objects.filter(pk=self.dev.pk).update(rack=self.rack, position=3)
        self.rtype = RackType.objects.create(tenant=t, manufacturer=maker, name="RT")
        self.vrf = VRF.objects.create(tenant=t, name="red")
        self.prefix = Prefix.objects.create(tenant=t, cidr="10.5.0.0/24")
        self.ip = IPAddress.objects.create(tenant=t, ip_address="10.5.0.9", prefix=self.prefix)
        self.asn = ASN.objects.create(tenant=t, asn=65001)
        self.contact = Contact.objects.create(tenant=t, name="Ann")
        cluster = Cluster.objects.create(tenant=t, name="CL", type=ClusterType.objects.create(
            tenant=t, name="KVM", slug="kvm"))
        self.cluster = cluster
        self.vm = VirtualMachine.objects.create(tenant=t, name="vm1", cluster=cluster)
        Location.objects.create(tenant=t, name="L", site=self.site)

    def live(self, path, **body):
        r = self.client.post(f"/api/{path}/", body, format="json")
        self.assertEqual(r.status_code, 201, (path, r.content))
        return r.json()["id"]

    def table(self):
        """``type: (path, body, edit)``. Parents a type needs are made live."""
        d, d2, dt = str(self.dev.pk), str(self.other.pk), str(self.dtype.pk)
        mt, site, vm = str(self.mtype.pk), str(self.site.pk), str(self.vm.pk)
        named = {"name": "n1"}
        port = {"device_id": d, **named}
        tpl = {"device_type_id": dt, **named}
        mtpl = {"module_type_id": mt, **named}
        desc = {"description": "changed"}
        rename = {"name": "n2"}
        app = self.live("applications", name="App")
        app2 = self.live("applications", name="App2")
        group = self.live("application-groups", name="AG")
        l2 = self.live("l2vpns", name="L2", type="vxlan")
        fhrp = self.live("fhrp-groups", protocol="vrrp2", group_id=7)
        contract = self.live("support-contracts", contract_number="C0",
                             manufacturer_id=str(self.mtype.manufacturer_id))
        rear = self.live("rear-port-templates", device_type_id=dt, name="r", type="lc")
        mrear = self.live("module-rear-port-templates", module_type_id=mt, name="r", type="lc")
        plist = self.live("routing/prefix-lists", name="PL")
        comm = self.live("routing/community-lists", name="CL")
        aspath = self.live("routing/as-path-lists", name="AP")
        policy = self.live("routing/policies", name="RP")
        cable = self.live("cables", a=[{"kind": "interface", "id": str(self.port.pk)}],
                          b=[{"kind": "interface", "id": str(self.far.pk)}])
        flat = self.live("device-types", name="0U", manufacturer_id=str(
            self.mtype.manufacturer_id), u_height=0)
        core = str(Device.objects.create(
            tenant=self.tenant, name="plc", site=self.site, device_type=self.dtype,
            role=self.role).pk)
        iosys = self.live("io-systems", name="IO", controller_id=core)
        spare = str(Interface.objects.create(
            device=self.dev, name="Gi8", type="1000base-t").pk)
        scope = self.live("dhcp-scopes", name="S0", prefix=str(self.prefix.pk),
                          start_range="10.5.0.10", end_range="10.5.0.20")
        zone = self.live("dns-zones", name="lab.example")
        ospf = self.live("routing/ospf-instances", device_id=d, process_id=1)
        peers = self.live("routing/bgp-peer-groups", name="PG")
        vtep = self.live("routing/vteps", device_id=d2)
        platform = self.live("platforms", name="OS")
        seg = self.live("routing/ethernet-segments", name="ES0",
                        esi="00:11:22:33:44:55:66:77:88:99")
        return {
            "api.antenna": ("antennas", port, desc),
            "api.cabletype": ("cable-types", {**named, "medium": "cat6a", "parts": [
                {"part_number": "A-1", "length": "1"}]}, rename),
            "api.traytype": ("tray-types", {**named, "width_mm": 300, "lanes": [
                {"name": "Power", "takes": ["power"]}]}, rename),
            "api.antennatemplate": ("antenna-templates", tpl, rename),
            "api.application": ("applications", named, desc),
            "api.applicationflow": ("application-flows", {
                **named, "application_id": app, "source_any": True,
                "destination_ip_id": str(self.ip.pk), "protocol": "tcp",
                "ports": "443"}, desc),
            "api.applicationflowrequirement": ("application-flow-requirements", {
                **named, "application_id": app, "source_kind": "self",
                "destination_kind": "app", "destination_application_id": app2,
                "protocol": "tcp", "ports": "443"}, desc),
            "api.applicationgroup": ("application-groups", {
                **named, "members": [{"application_id": app}]},
                {"members": [{"application_id": app2, "version": "2"}]}),
            "api.applicationgroupassignment": ("application-group-assignments", {
                "group_id": group, "device_id": d}, None),
            "api.areatype": ("area-types", named, desc),
            "api.buildingmaterial": ("building-materials", named, desc),
            "api.auxporttemplate": ("aux-port-templates", tpl, rename),
            "api.cableroute": ("cable-routes", {
                **named, "waypoints": [[52.1, 5.1], [52.2, 5.2]]}, desc),
            "api.cableway": ("cable-ways", {
                "cable_id": cable, "rack_id": str(self.rack.pk), "state": "dismissed"}, None),
            "api.configbundle": ("config-bundles", named, desc),
            "api.configcontext": ("config-contexts", {**named, "data": {"ntp": "a"}}, desc),
            "api.consoleporttemplate": ("console-port-templates", tpl, rename),
            "api.consoleserverporttemplate": ("console-server-port-templates", tpl, rename),
            "api.contactassignment": ("contact-assignments", {
                "object_type": "api.device", "object_id": d,
                "contact_id": str(self.contact.pk)}, None),
            "api.coolingintake": ("cooling-intakes", port, desc),
            "api.coolingintaketemplate": ("cooling-intake-templates", tpl, rename),
            "api.coolingoutflow": ("cooling-outflows", port, desc),
            "api.coolingoutflowtemplate": ("cooling-outflow-templates", tpl, rename),
            "api.dependencymedium": ("dependency-media", named, desc),
            "api.devicebay": ("device-bays", port, desc),
            "api.devicebaytemplate": ("device-bay-templates", tpl, rename),
            "api.devicedependency": ("device-dependencies", {
                "downstream_id": d, "upstream_id": d2}, desc),
            "api.devicetypeservice": ("device-type-services", {**tpl, "ports": [22]}, rename),
            "api.documentcategory": ("document-categories", named, rename),
            "api.exporttemplate": ("export-templates", {
                **named, "object_type": "device", "template_code": "x"}, desc),
            "api.fhrpgroupassignment": ("fhrp-assignments", {
                "fhrp_group_id": fhrp, "interface_id": spare}, {"priority": 120}),
            "api.frontporttemplate": ("front-port-templates", {
                **tpl, "type": "lc", "rear_port_template_id": rear}, rename),
            "api.installedsoftware": ("installed-software", {
                "device_id": d, "application_id": app, "version": "1.0"}, {"version": "1.1"}),
            "api.interfacetemplate": ("interface-templates", tpl, rename),
            "api.inventoryitemtemplate": ("inventory-item-templates", tpl, rename),
            "api.iodevice": ("io-devices", {"io_system_id": iosys, "device_id": d}, None),
            "api.iosystem": ("io-systems", {**named, "controller_id": d}, desc),
            "api.l2vpn": ("l2vpns", {**named, "type": "vxlan"}, desc),
            "api.l2vpntermination": ("l2vpn-terminations", {
                "l2vpn_id": l2, "interface_id": spare}, None),
            "api.labeltemplate": ("label-templates", {
                **named, "object_type": "device"}, desc),
            "api.locationtype": ("location-types", named, desc),
            "api.modulebay": ("module-bays", port, desc),
            "api.modulebaytemplate": ("module-bay-templates", tpl, rename),
            "api.modulefrontporttemplate": ("module-front-port-templates", {
                **mtpl, "type": "lc", "rear_port_template_id": mrear}, rename),
            "api.moduleinterfacetemplate": ("module-interface-templates", mtpl, rename),
            "api.modulepowerporttemplate": ("module-power-port-templates", mtpl, rename),
            "api.modulerearporttemplate": ("module-rear-port-templates", {
                **mtpl, "type": "lc"}, rename),
            "api.natrule": ("nat-rules", named, desc),
            "api.platformtarget": ("platform-targets", {
                "platform_id": platform, "role_id": str(self.role.pk), "version": "1"},
                {"version": "2"}),
            "api.platformversion": ("platform-versions", {
                "platform_id": platform, "version": "1"}, {"version": "2"}),
            "api.portreservation": ("port-reservations", {"kind": "interface", "port_id": spare}, None),
            "api.poweroutlettemplate": ("power-outlet-templates", tpl, rename),
            "api.powerporttemplate": ("power-port-templates", tpl, rename),
            "api.rackpathway": ("rack-pathways", {
                "rack_id": str(self.rack.pk), "name": "P1", "kind": "vertical",
                "side": "left", "face": "front", "hidden": True}, {"name": "P2"}),
            "api.racktypeaccessory": ("rack-type-accessories", {
                "rack_type_id": str(self.rtype.pk), "device_type_id": flat, "label": "PDU",
                "mount": "side_left"}, {"label": "PDU 2"}),
            "api.rearporttemplate": ("rear-port-templates", {**tpl, "type": "lc"}, rename),
            "api.sensitivitylabel": ("sensitivity-labels", named, desc),
            "api.sitemapoutline": ("site-map-outlines", {
                "site_id": site, "points": [[52.1, 5.1], [52.2, 5.2], [52.3, 5.1]]}, None),
            "api.sitemarker": ("site-markers", {
                "latitude": "52.1", "longitude": "5.1", "label": "M",
                "role_type_id": str(self.role.pk)}, desc),
            "api.supportcontract": ("support-contracts", {
                "contract_number": "C1",
                "manufacturer_id": str(self.mtype.manufacturer_id)}, {"contract_number": "C2"}),
            "api.supportcoverage": ("support-coverage", {
                "contract_id": contract, "device_id": d}, None),
            "api.virtualdisk": ("virtual-disks", {"vm_id": vm, "key": "disk0"}, None),
            "api.virtualmachinegroup": ("vm-groups", {
                **named, "cluster_id": str(self.cluster.pk)}, desc),
            "api.virtualswitch": ("virtual-switches", {
                **named, "cluster_id": str(self.cluster.pk)}, None),
            "compliance.compliancerule": ("compliance-rules", {
                **named, "object_type": "device", "check_type": "required",
                "field": "description"}, desc),
            "compliance.eolproduct": ("eol/custom-products", {"label": "OS"},
                                      {"label": "OS 2"}),
            "integrations.dhcpscope": ("dhcp-scopes", {
                "name": "Office", "subnet": "10.6.0.0/24", "start_range": "10.6.0.10",
                "end_range": "10.6.0.99"}, None),
            "integrations.dhcpreservation": ("dhcp-reservations", {
                "scope": scope, "ip": "10.5.0.9", "mac": "aa:bb:cc:00:11:22"},
                {"name": "printer"}),
            "integrations.dnszone": ("dns-zones", {"name": "office.example"}, None),
            "integrations.dnsrecord": ("dns-records", {
                "zone": zone, "name": "www", "record_type": "A", "data": "10.5.0.9"},
                {"data": "10.5.0.10"}),
            "routing.aspathlistrule": ("routing/as-path-list-rules", {
                "as_path_list_id": aspath, "sequence": 10, "regex": "^65000_"},
                {"regex": "^65001_"}),
            "routing.bgpneighboraf": ("routing/bgp-neighbor-afs", {
                "peer_group_id": peers, "afi_safi": "ipv4-unicast"}, {"allowas_in": 2}),
            "routing.communitylistrule": ("routing/community-list-rules", {
                "community_list_id": comm, "sequence": 10, "regex": "^65000:"},
                {"sequence": 20}),
            "routing.ethernetsegment": ("routing/ethernet-segments", {
                **named, "esi": "00:11:22:33:44:55:66:77:88:98"}, rename),
            "routing.ethernetsegmentmember": ("routing/ethernet-segment-members", {
                "segment_id": seg, "interface_id": spare}, None),
            "routing.ldpinstance": ("routing/ldp-instances", {"device_id": d}, None),
            "routing.policyrule": ("routing/ip-rules", {"device_id": d, "priority": 100, "table": 100},
                                   {"priority": 110}),
            "routing.prefixlistrule": ("routing/prefix-list-rules", {
                "prefix_list_id": plist, "sequence": 10, "prefix": "10.0.0.0/8"},
                {"sequence": 20}),
            "routing.redistribution": ("routing/redistributions", {
                "source": "connected", "ospf_instance_id": ospf}, None),
            "routing.roa": ("routing/roas", {
                "prefix": "192.0.2.0/24", "max_length": 24,
                "origin_asn_id": str(self.asn.pk)}, {"max_length": 25}),
            "routing.routingpolicyrule": ("routing/policy-rules", {
                "policy_id": policy, "sequence": 10},
                {"sequence": 20}),
            "routing.rpkicache": ("routing/rpki-caches", {
                **named, "address": "192.0.2.9"}, rename),
            "routing.vtep": ("routing/vteps", {"device_id": d}, None),
            "routing.vtepmembership": ("routing/vtep-memberships", {
                "l2vpn_id": l2, "vtep_id": vtep}, {"rd": "1:1"}),
        }

    def new_set(self, name):
        return ChangeSet.objects.create(tenant=self.tenant, name=name, created_by=self.admin)

    def through(self, cs, label):
        """Review, merge and undo ``cs``; how ``label`` was in between."""
        with nothing_leaves(self):
            self.go(cs)
            merged = snapshot(label)[label]
            self.undone(cs)
        return merged

    def assert_same(self, before):
        now = snapshot(*self.labels)
        for table in self.labels:
            self.assertEqual(facts(table, now), facts(table, before), table)


class EveryTypeTests(_EveryType):
    def test_a_range_of_ports_for_a_type(self):
        """Gi1/0/[1-48]: the form adds one template per port."""
        self.labels = ["api.interfacetemplate", "api.interface", "api.devicetype"]
        before = snapshot(*self.labels)
        cs, dt = self.new_set("Ports"), str(self.dtype.pk)
        names = [f"Te1/1/{n}" for n in range(1, 49)]
        for name in names:
            self.post("/api/interface-templates/", {
                "device_type_id": dt, "name": name, "type": "10gbase-x-sfpp"}, cs=cs)
        # A second one of a name in the set is refused, as it is live.
        self.post("/api/interface-templates/", {
            "device_type_id": dt, "name": names[7]}, cs=cs, status=400)
        # A switch of the type in the same set brings them along.
        dev = self.post("/api/devices/", {
            "name": "new", "device_type_id": dt, "role_id": str(self.role.pk),
            "site_id": str(self.site.pk)}, cs=cs)["id"]
        with nothing_leaves(self):
            self.go(cs)
        self.assertEqual(set(self.dtype.interface_templates.filter(
            name__startswith="Te").values_list("name", flat=True)), set(names))
        self.assertEqual(Interface.objects.filter(
            device_id=dev, name__startswith="Te").count(), 48)
        undo = self.undo(cs)
        self.assertEqual(self.rows(undo)["in_words"],
                         ["Deletes 48 interface templates and 1 device."])
        self.go(undo)
        self.assert_same(before)

    def test_each_goes_in_live_and_back(self):
        from .tests_change_sets import FIRST_TYPES

        table = self.table()
        self.assertEqual(sorted(set(types.TAKEN) - FIRST_TYPES - table.keys()), [])
        self.labels = [m._meta.label_lower for m in apps.get_models(include_auto_created=True)
                       if m._meta.managed and undoing.wants(m) == "copy"]
        empty = snapshot(*self.labels)
        for label, (path, body, edit) in table.items():
            with self.subTest(label):
                cs = self.new_set(f"Add {label}")
                with nothing_leaves(self):
                    got = self.post(f"/api/{path}/", body, cs=cs)
                merged = self.through(cs, label)
                self.assertIn(str(got["id"]), merged)
                self.assert_same(empty)
                # Live, then edited and deleted in one set each, and back.
                pk = self.live(path, **body)
                before = snapshot(*self.labels)
                if edit:
                    cs = self.new_set(f"Edit {label}")
                    with nothing_leaves(self):
                        self.patch(f"/api/{path}/{pk}/", edit, cs=cs)
                    if "members" not in edit:  # rows of their own
                        self.assertNotEqual(self.through(cs, label), before[label])
                    else:
                        self.through(cs, label)
                cs = self.new_set(f"Delete {label}")
                with nothing_leaves(self):
                    self.delete(f"/api/{path}/{pk}/", cs=cs)
                self.assertNotIn(str(pk), self.through(cs, label))
                self.assert_same(before)
                r = self.client.delete(f"/api/{path}/{pk}/")
                self.assertIn(r.status_code, (200, 204), r.content)
                # A scope deleted live leaves the prefix it made.
                empty = snapshot(*self.labels)


class ServerTests(_Undo):
    """A scope, reservation, zone or record of a DHCP or DNS server is refused
    before the server hears of it, wherever it comes up."""

    def setUp(self):
        super().setUp()
        self.conn = WindowsServerConnection.objects.create(
            tenant=self.tenant, name="WIN", host="dhcp.example", username="u")
        there = {"connection": self.conn, "scope_id": "10.8.0.0"}
        self.scope = DhcpScope.objects.create(
            **there, start_range="10.8.0.10", end_range="10.8.0.20", subnet_mask="255.255.255.0")
        self.held = DhcpReservation.objects.create(
            scope=self.scope, ip="10.8.0.11", mac="aa:bb:cc:00:11:22")
        self.zone = DnsZone.objects.create(connection=self.conn, name="corp.example")
        self.record = DnsRecord.objects.create(
            zone=self.zone, name="www", record_type="A", data="10.8.0.11", managed=True)
        self.local = DhcpScope.objects.create(
            tenant=self.tenant, scope_id="10.9.0.0", start_range="10.9.0.10",
            end_range="10.9.0.20", subnet_mask="255.255.255.0", name="Local")

        def called(*_args, **_kw):
            self.called = True
            raise AssertionError("the server was contacted")

        self.called = False
        for name in ("run_ps", "_session"):
            patch = mock.patch.object(winrm_client, name, called)
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.assertFalse(self.called)
        super().tearDown()

    def plan(self, kind, obj=None, payload=None, label="integrations.dhcpscope"):
        """A change as an earlier version, or somebody else, could leave it."""
        return PlannedChange.in_sets.create(
            tenant=self.tenant, change_set=self.set, kind=kind, object_type=label,
            object_id=obj.pk if obj else uuid.uuid4(), payload=payload or {}, before={},
            title="planted", position=1, created_by=self.admin)

    def test_refused_while_collecting(self):
        scope = {"name": "S", "subnet": "10.7.0.0/24", "start_range": "10.7.0.10",
                 "end_range": "10.7.0.20", "connection": str(self.conn.pk)}
        for path, body, key in (
                ("dhcp-scopes", scope, "connection"),
                ("dhcp-reservations", {"scope": str(self.scope.pk), "ip": "10.8.0.12",
                                       "mac": "aa:bb:cc:00:11:33"}, "scope"),
                ("dns-zones", {"name": "x.example", "connection": str(self.conn.pk)},
                 "connection"),
                ("dns-records", {"zone": str(self.zone.pk), "name": "a", "record_type": "A",
                                 "data": "10.8.0.1"}, "zone")):
            self.assertEqual(self.post(f"/api/{path}/", body, status=400),
                             {key: types.ON_A_SERVER[path[:4].rstrip("-")]}, path)
        for path, obj, edit in (
                ("dhcp-scopes", self.scope, {"lease_sync": True}),
                ("dhcp-reservations", self.held, {"name": "x"}),
                ("dns-zones", self.zone, {"sync": True}),
                ("dns-records", self.record, {"data": "10.8.0.9"})):
            said = types.ON_A_SERVER[path[:4].rstrip("-")]
            self.assertIn(said, str(self.patch(f"/api/{path}/{obj.pk}/", edit, status=400)))
            self.assertIn(said, str(self.delete(f"/api/{path}/{obj.pk}/", status=400)))
        self.assertEqual(self.set.changes().count(), 0)

    def test_refused_in_a_review_and_a_merge(self):
        for kind, obj, payload in (
                ("delete", self.scope, None),
                ("update", self.scope, {"lease_sync": True}),
                ("create", None, {"connection": str(self.conn.pk), "subnet": "10.7.0.0/24",
                                  "start_range": "10.7.0.10", "end_range": "10.7.0.20"})):
            pc = self.plan(kind, obj, payload)
            got = self.review()
            self.assertFalse(got["review"]["ok"])
            self.assertIn("The DHCP server is changed at once", str(got["changes"][0]["errors"]))
            self.merge(got["review"]["token"], status=409)
            pc.delete()
        self.assertTrue(DhcpScope.objects.filter(pk=self.scope.pk).exists())

    def test_one_that_moved_to_a_server_since(self):
        self.delete(f"/api/dhcp-scopes/{self.local.pk}/")
        token = self.review()["review"]["token"]
        DhcpScope.objects.filter(pk=self.local.pk).update(connection=self.conn, tenant=None)
        self.merge(token, status=409)
        self.assertTrue(DhcpScope.objects.filter(pk=self.local.pk).exists())

    def test_refused_in_an_undo(self):
        new = self.post("/api/dhcp-scopes/", {
            "name": "New", "subnet": "10.7.0.0/24", "start_range": "10.7.0.10",
            "end_range": "10.7.0.20"})["id"]
        self.go()
        DhcpScope.objects.filter(pk=new).update(connection=self.conn, tenant=None)
        undo = self.undo()
        got = self.rows(undo)
        self.assertFalse(got["review"]["ok"])
        self.assertIn("The DHCP server is changed at once", str(got["changes"]))
        # And one that would come back onto a server.
        cs = ChangeSet.objects.create(tenant=self.tenant, name="Out", created_by=self.admin)
        self.delete(f"/api/dhcp-scopes/{self.local.pk}/", cs=cs)
        self.go(cs)
        kept = MergeCopy.objects.get(change_set=cs)
        kept.data["entries"][0]["rows"][0][1]["connection_id"] = str(self.conn.pk)
        kept.save()
        got = self.rows(self.undo(cs))
        self.assertIn("The DHCP server is changed at once", str(got["changes"][0]["errors"]))

    def test_a_check_before_a_planned_change_stays_inside(self):
        with inside_only(), self.assertRaises(KeptLocal):
            leaving("a Windows server")
        with inside_only(), self.assertRaises(KeptLocal):
            ssrf.resolve_public_ip("127.0.0.1", 80)
        leaving("a Windows server")  # fine outside
