"""The link of each interface, as the polls keep it for the rules (#616)."""
from __future__ import annotations

from datetime import timedelta

from django.db import connection
from django.db.models import F
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import (
    Cluster,
    ClusterType,
    Device,
    Interface,
    Site,
    VirtualChassis,
    VirtualMachine,
    VMInterface,
)
from core.models import Organization, Tenant

from .links import fresh_since, link_state, record_links
from .models import DeviceSnmp, InterfaceLink, MonitoringSettings
from .snmp_poll import persist_snmp_result


def port(name, oper="up", admin="up", descr=""):
    return {"name": name, "descr": descr or name, "oper_status": oper, "admin_status": admin,
            "in_octets": 1, "out_octets": 1, "index": name}


class LinkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o-links")
        cls.tenant = Tenant.objects.create(name="T", slug="t-links", org=org)
        cls.site = Site.objects.create(tenant=cls.tenant, name="S")
        cls.sw = cls.device("sw1")
        cls.ports = [Interface.objects.create(device=cls.sw, name=f"Gi1/0/{i}")
                     for i in range(1, 4)]

    @classmethod
    def device(cls, name, **kw):
        return Device.objects.create(tenant=cls.tenant, site=cls.site, name=name, **kw)

    def poll(self, *ports, device=None, vm=None, **result):
        return persist_snmp_result(
            self.tenant, None, {"reachable": True, "interfaces": list(ports), **result},
            device=None if vm else device or self.sw, vm=vm)

    def states(self, model=Interface, host="device_id"):
        rows = model.objects.annotate(at=link_state(host, fresh_since(self.tenant)))
        return dict(rows.order_by("name").values_list("name", "at"))

    def test_up_down_and_not_known(self):
        self.poll(port("Gi1/0/1"), port("Gi1/0/2", "down"), port("Gi1/0/3", "unknown"))
        self.assertEqual(self.states(), {"Gi1/0/1": "up", "Gi1/0/2": "down", "Gi1/0/3": ""})
        self.poll(port("Gi1/0/1", admin="down"), port("Gi1/0/2", "lowerLayerDown"))
        self.assertEqual(self.states(), {"Gi1/0/1": "down", "Gi1/0/2": "down", "Gi1/0/3": ""})

    def test_since_is_the_moment_it_turned(self):
        self.poll(port("Gi1/0/1"))
        first = InterfaceLink.objects.get().since
        self.poll(port("Gi1/0/1"))
        self.assertEqual(InterfaceLink.objects.get().since, first)
        self.poll(port("Gi1/0/1", "down"))
        self.assertGreater(InterfaceLink.objects.get().since, first)

    def test_a_failed_or_old_poll_says_nothing(self):
        self.poll(port("Gi1/0/1", "down"))
        self.poll(reachable=False, error="timeout")
        self.assertEqual(self.states()["Gi1/0/1"], "")
        self.poll(port("Gi1/0/1"))
        self.assertEqual(self.states()["Gi1/0/1"], "up")
        DeviceSnmp.objects.update(polled_at=timezone.now() - timedelta(minutes=61))
        self.assertEqual(self.states()["Gi1/0/1"], "")
        # Three turns of the polling, once it is on.
        MonitoringSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"snmp_poll_interval_minutes": 30})
        self.assertEqual(self.states()["Gi1/0/1"], "up")

    def test_a_port_that_is_gone_from_the_poll_loses_its_row(self):
        self.poll(port("Gi1/0/1"), port("Gi1/0/2"))
        self.poll(port("Gi1/0/1"))
        self.assertEqual(InterfaceLink.objects.count(), 1)
        self.assertEqual(self.states()["Gi1/0/2"], "")

    def test_a_renamed_or_moved_interface_does_not_keep_the_old_link(self):
        self.poll(port("Gi1/0/1"), port("Gi1/0/2", "down"))
        a, b, _c = self.ports
        Interface.objects.filter(pk=a.pk).update(name="Gi1/0/9")
        other = self.device("sw2")
        Interface.objects.filter(pk=b.pk).update(device=other)
        self.assertEqual(self.states(), {"Gi1/0/2": "", "Gi1/0/3": "", "Gi1/0/9": ""})
        # The next poll: the name is another interface's now, the moved one has no row.
        new = Interface.objects.create(device=self.sw, name="Gi1/0/1")
        self.poll(port("Gi1/0/1"), port("Gi1/0/2", "down"))
        self.assertEqual([r.interface_id for r in InterfaceLink.objects.all()], [new.pk])

    def test_names_swapped_between_two_ports(self):
        self.poll(port("Gi1/0/1"), port("Gi1/0/2", "down"))
        a, b, _c = self.ports
        for pk, name in ((a.pk, "x"), (b.pk, "Gi1/0/1"), (a.pk, "Gi1/0/2")):
            Interface.objects.filter(pk=pk).update(name=name)
        self.poll(port("Gi1/0/1"), port("Gi1/0/2", "down"))
        self.assertEqual(self.states(), {"Gi1/0/1": "up", "Gi1/0/2": "down", "Gi1/0/3": ""})

    def test_nothing_changed_is_one_query_and_no_write(self):
        state = self.poll(port("Gi1/0/1"), port("Gi1/0/2", "down"))
        state = DeviceSnmp.objects.select_related("device").get(pk=state.pk)
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(record_links(state), 0)
        self.assertEqual(len(ctx), 1, [q["sql"][:90] for q in ctx])
        self.assertTrue(ctx[0]["sql"].lstrip("( ").startswith("SELECT"))

    def test_an_older_poll_does_not_undo_a_newer_one(self):
        old = self.poll(port("Gi1/0/1", "down"))
        self.poll(port("Gi1/0/1"))
        old.polled_at -= timedelta(seconds=5)
        self.assertEqual(record_links(old), 0)
        self.assertEqual(self.states()["Gi1/0/1"], "up")

    def stack(self):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="stack")
        b = self.device("sw1-2", virtual_chassis=vc, vc_position=2)
        Device.objects.filter(pk=self.sw.pk).update(virtual_chassis=vc, vc_position=1)
        VirtualChassis.objects.filter(pk=vc.pk).update(master=self.sw)
        self.sw.refresh_from_db()
        Interface.objects.create(device=b, name="Gi2/0/1")
        return b

    def test_the_owner_of_a_stack_speaks_for_its_members(self):
        b = self.stack()
        self.poll(port("Gi1/0/1"), port("Gi2/0/1", "down"))
        self.assertEqual(self.states()["Gi2/0/1"], "down")
        # A member that is polled itself speaks for itself, whichever comes first.
        self.poll(port("Gi2/0/1"), device=b)
        self.assertEqual(self.states()["Gi2/0/1"], "up")
        self.poll(port("Gi1/0/1"), port("Gi2/0/1", "down"))
        self.assertEqual(self.states(), {
            "Gi1/0/1": "up", "Gi1/0/2": "", "Gi1/0/3": "", "Gi2/0/1": "up"})
        self.assertEqual(InterfaceLink.objects.count(), 2)

    def test_a_member_does_not_speak_for_the_owner(self):
        b = self.stack()
        self.poll(port("Gi1/0/1", "down"), port("Gi2/0/1"), device=b)
        self.assertEqual(self.states()["Gi1/0/1"], "")

    def test_a_virtual_machine(self):
        kind = ClusterType.objects.create(tenant=self.tenant, name="K", slug="k")
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="vm", site=self.site,
            cluster=Cluster.objects.create(tenant=self.tenant, name="C", type=kind))
        VMInterface.objects.create(vm=vm, name="eth0")
        self.poll(port("eth0"), vm=vm)
        self.assertEqual(self.states(VMInterface, "vm_id"), {"eth0": "up"})

    def test_it_goes_with_the_interface_and_the_tenant(self):
        self.poll(port("Gi1/0/1"), port("Gi1/0/2"))
        self.ports[0].delete()
        self.assertEqual(InterfaceLink.objects.count(), 1)
        from core.tenant_delete import force_delete_tenant

        force_delete_tenant(self.tenant)
        self.assertEqual(InterfaceLink.objects.count(), 0)

    def test_every_row_is_of_its_own_tenant(self):
        self.poll(port("Gi1/0/1"))
        self.assertFalse(InterfaceLink.objects.exclude(
            tenant=F("interface__device__tenant")).exists())
