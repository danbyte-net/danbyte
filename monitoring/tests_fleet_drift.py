"""The drift of many devices at once is the drift of each, for the same number
of questions (monitoring.drift_facts)."""
from __future__ import annotations

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import Device, Interface, InventoryItem, Prefix, Status, VirtualChassis

from .models import DeviceSnmp, SnmpProfile
from .snmp_drift import compute_device_drift
from .tests_mac_sightings import _Base, fdb_row, iface_row, meta, result

URL = "/api/monitoring/snmp-drift/"


class FleetDriftTests(_Base):
    def setUp(self):
        super().setUp()
        SnmpProfile.objects.create(
            tenant=self.tenant, name="Default", slug="default", is_default=True,
            secret_params={"community": "x"})
        self.up = Status.objects.create(tenant=self.tenant, name="Fine", slug="fine")
        self.arp = []

    def switch(self, n):
        """A switch that differs in every way there is."""
        host = f"3c:00:00:00:01:{n:02x}"
        sw = Device.objects.create(tenant=self.tenant, name=f"sw-{n:02d}")
        for name in ("Gi1", "Gi2", "Gi9"):
            Interface.objects.create(device=sw, name=name, speed="1G")
        InventoryItem.objects.create(device=sw, name="Fan 1", status=self.up)
        self.ip(f"10.10.7.{n}")
        self.poll(sw, result(
            [{**iface_row(1, "Gi1"), "ip_addresses": [f"10.10.7.{n}", f"192.0.2.{n}"]},
             {**iface_row(2, "Gi2"), "speed_mbps": 10000}, iface_row(3, "Gi3")],
            [fdb_row(host, 2)]), self.t0 + timedelta(minutes=1))
        DeviceSnmp.objects.filter(device=sw).update(
            sensors=[{"name": "Fan 1", "status": "failed"}])
        self.ip(f"10.10.8.{n}")
        self.arp.append({"ip": f"10.10.8.{n}", "mac": host, "if_index": "1", "type": "dynamic"})
        self.poll(self.gw, result([iface_row(1, "Vlan10")], arp=self.arp,
                                  fdb_meta=meta(source="none")), self.t0 + timedelta(minutes=n))
        return sw

    def stack(self, n):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name=f"stack-{n}")
        members = [Device.objects.create(tenant=self.tenant, name=f"st-{n}-{p}",
                                         virtual_chassis=vc, vc_position=p) for p in (1, 2)]
        Interface.objects.create(device=members[1], name="Gi2/0/1", enabled=False)
        self.poll(members[0], result([iface_row(1, "Gi1/0/1"), iface_row(2, "Gi2/0/1")]))
        return members

    def ask(self, body=None):
        with CaptureQueriesContext(connection) as asked:
            r = (self.client.get(URL) if body is None
                 else self.client.post(URL, body, content_type="application/json"))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json(), len(asked)

    def test_the_same_as_one_by_one(self):
        devices = [self.switch(1), self.switch(2), *self.stack(1)]
        got = {r["device"]: r for r in self.ask()[0]["results"]}
        for device in devices:
            items = compute_device_drift(device, self.tenant)
            self.assertEqual(got[str(device.pk)]["drift_count"], len(items), device.name)
        kinds = {i["kind"] for i in compute_device_drift(devices[0], self.tenant)}
        self.assertEqual(kinds, {"device_field", "interface_missing", "interface_mismatch", "interface_stale",
                                 "ip_missing", "part_status", "switch_link_suggested"})
        # The second member is described by the first one's poll.
        self.assertEqual(got[str(devices[3].pk)]["by_kind"]["interface_mismatch"], 1)

    def test_as_many_queries_for_one_as_for_ten(self):
        self.switch(1)
        self.stack(1)
        self.ask()
        few, before = self.ask()
        for n in range(2, 10):
            self.switch(n)
            self.stack(n)
        many, after = self.ask()
        self.assertEqual(len(many["results"]), len(few["results"]) + 24)
        self.assertEqual(before, after)

    def test_only_the_devices_of_the_page(self):
        a, b = self.switch(1), self.switch(2)
        owner, member = self.stack(1)
        rows = lambda body: {r["device_name"] for r in self.ask(body)[0]["results"]}  # noqa: E731
        self.assertEqual(rows({"devices": [str(a.pk)]}), {"sw-01"})
        self.assertEqual(rows({"devices": [str(member.pk)]}), {member.name})
        self.assertEqual(rows({"devices": []}), set())
        port = Interface.objects.get(device=b, name="Gi2")
        got, _n = self.ask({"interfaces": [str(port.pk)]})
        self.assertEqual({r["device_name"] for r in got["results"]}, {"sw-02"})
        self.assertIn(str(port.pk), got["interfaces"])
        r = self.client.post(URL, {"devices": ["x"]}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_a_member_that_did_not_answer_keeps_its_own_row(self):
        _owner, member = self.stack(1)
        DeviceSnmp.objects.create(
            tenant=self.tenant, device=member, reachable=False, polled_at=self.t0)
        for body in (None, {"devices": [str(member.pk)]}):
            got = {r["device_name"]: r["status"] for r in self.ask(body)[0]["results"]}
            self.assertEqual(got[member.name], "unreachable")
        r = self.client.get(URL, {"status": "drift"}).json()["results"]
        self.assertNotIn(member.name, {x["device_name"] for x in r})

    def test_a_prefix_is_found_for_a_new_address(self):
        Prefix.objects.create(tenant=self.tenant, cidr="192.0.2.0/25")
        items = [i for i in compute_device_drift(self.switch(1), self.tenant)
                 if i["kind"] == "ip_missing" and i["ip"].startswith("192.")]
        self.assertTrue(items[0]["has_prefix"])
