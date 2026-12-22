"""Applying a planned change does everything the object's own page does.

The serializer alone is not a create: a device gets its ports from its type, a
prefix its gateway and a stack member its port names in the viewset. An applied
change goes through the same viewset, so it ends up the same.
"""
from __future__ import annotations

from datetime import date

from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import (
    Device,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Prefix,
    Site,
    VirtualChassis,
)
from audit.models import ChangeLogEntry

from .models import PlannedChange
from .tests_planned_changes import _PlanBase


class SamePathTests(_PlanBase):
    def _planned(self, response):
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def _applied(self, pid, **body):
        r = self._apply(pid, **body)
        self.assertEqual(r.status_code, 200, r.content)
        return PlannedChange.objects.get(pk=pid)

    def test_a_new_device_gets_the_ports_of_its_type(self):
        dev = self._device()
        for n in ("Gi1/0/1", "Gi1/0/2"):
            InterfaceTemplate.objects.create(
                device_type=dev.device_type, name=n, type="1000base-t")
        pid = self._planned(self._plan_create(
            self._task(), "api.device", self._device_payload(dev, name="sw-new")))
        pc = self._applied(pid)
        made = Device.objects.get(pk=pc.object_id)
        self.assertEqual(
            sorted(made.interfaces.values_list("name", flat=True)),
            ["Gi1/0/1", "Gi1/0/2"])

    def test_a_new_prefix_gets_the_gateway_of_its_site(self):
        site = Site.objects.create(
            tenant=self.tenant, name="Utrecht", gateway_policy="first")
        dev = self._device()
        pid = self._planned(self._plan_create(self._task(), "api.prefix", {
            "cidr": "10.9.0.0/24", "site_id": str(site.id),
            "status_id": str(dev.status_id)}))
        pc = self._applied(pid)
        self.assertTrue(IPAddress.objects.filter(
            prefix_id=pc.object_id, ip_address="10.9.0.1").exists())
        self.assertEqual(Prefix.objects.get(pk=pc.object_id).cidr, "10.9.0.0/24")

    def test_a_new_stack_position_renames_the_ports(self):
        dev = self._device()
        InterfaceTemplate.objects.create(
            device_type=dev.device_type, name="{position}/0/1", type="1000base-t")
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="stack")
        Device.objects.filter(pk=dev.pk).update(virtual_chassis=vc, vc_position=1)
        port = Interface.objects.create(device=dev, name="1/0/1", type="1000base-t")
        pid = self._planned(self._plan(
            self._task(), "api.device", dev.id, {"vc_position": 2}))
        self._applied(pid)
        port.refresh_from_db()
        self.assertEqual(port.name, "2/0/1")

    def test_a_refused_apply_leaves_nothing_behind(self):
        """The viewset's own name check answers, as on the device page."""
        dev = self._device()
        pid = self._planned(self._plan_create(
            self._task(), "api.device", self._device_payload(dev, name="sw-new")))
        Device.objects.create(
            tenant=self.tenant, name="sw-new", device_type=dev.device_type,
            site=dev.site, role=dev.role, status=dev.status)
        r = self._apply(pid)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(Device.objects.filter(name="sw-new").count(), 1)
        self.assertEqual(PlannedChange.objects.get(pk=pid).state, "planned")

    def test_the_target_is_locked_before_it_is_checked(self):
        dev = self._device()
        iface = self._iface(dev, enabled=True)
        pid = self._planned(self._plan(
            self._task(), "api.interface", iface.id, {"enabled": False}))
        with CaptureQueriesContext(connection, ) as ctx:
            self._applied(pid)
        locks = [q["sql"] for q in ctx if "FOR UPDATE" in q["sql"]]
        self.assertTrue(any('"api_interface"' in s for s in locks), locks)
        self.assertTrue(any('"planning_plannedchange"' in s for s in locks), locks)

    def test_dates_and_decimals_can_be_planned(self):
        dev = self._device()
        Device.objects.filter(pk=dev.pk).update(warranty_end=date(2026, 1, 2))
        pid = self._planned(self._plan(
            self._task(), "api.device", dev.id, {"warranty_end": "2026-03-04"}))
        self._applied(pid)
        dev.refresh_from_db()
        self.assertEqual(str(dev.warranty_end), "2026-03-04")

    def test_the_change_log_names_who_applied_it(self):
        dev = self._device()
        pid = self._planned(self._plan(
            self._task(), "api.device", dev.id, {"description": "x"}))
        self._applied(pid)
        entry = ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(dev.pk)).latest("timestamp")
        self.assertEqual(entry.user, self.admin)
