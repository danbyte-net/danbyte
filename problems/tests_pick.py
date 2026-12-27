"""What the field that names a part offers."""
from __future__ import annotations

import datetime as dt
import json

from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import (
    VRF,
    Cable,
    CableTermination,
    InstalledSoftware,
    Interface,
    Module,
    ModuleBay,
    ModuleType,
)
from audit.models import ChangeLogEntry
from core.models import Notification
from monitoring.models import Alert

from .models import Problem, ProblemPart
from .parts import HIDDEN
from .tests_base import P
from .tests_parts import PartsBase


class OfferedTests(PartsBase):
    def offered(self, q="", user=None):
        self.login(user or self.admin)
        got = self.get(f"{P}{self.problem.pk}/parts/?search={q}")["groups"]
        return {g["title"]: g["parts"] for g in got}

    def named(self, groups):
        return [p["name"] for parts in groups.values() for p in parts]

    def test_the_parts_of_the_device_in_groups(self):
        Interface.objects.create(device=self.dev, name="Eth1/10")
        Interface.objects.create(device=self.dev, name="Eth1/2", vrf=VRF.objects.create(
            tenant=self.tenant, name="blue"))
        bay = ModuleBay.objects.create(device=self.dev, name="PSU 1")
        Module.objects.create(device=self.dev, module_bay=bay, module_type=ModuleType.objects.create(
            tenant=self.tenant, name="PWR-C1", manufacturer=self.maker))
        got = self.offered()
        self.assertEqual({t: [p["name"] for p in parts] for t, parts in got.items()}, {
            "Device": ["srv1"], "Interfaces": ["Eth1/1", "Eth1/2", "Eth1/10"],
            "Software": ["IOS XE"], "Modules": ["PWR-C1 in PSU 1"], "VLANs and VRFs": ["blue"]})
        self.assertEqual(got["Software"][0]["version"], "17.9.4")

    def test_facts_first(self):
        old = timezone.now() - dt.timedelta(days=30)
        ports = [Interface.objects.create(device=self.dev, name=f"Eth2/{n}") for n in range(1, 9)]
        ChangeLogEntry.objects.update(timestamp=old)
        ports[7].description = "x"
        ports[7].save()
        ip = self.ip("10.0.0.9", assigned_device=self.dev, assigned_interface=ports[6])
        Alert.objects.create(tenant=self.tenant, target_ip=ip, kind="icmp", dedup_key="a",
                             check_status="down")
        got = self.offered()["Interfaces"]
        self.assertEqual([(p["name"], p["fact"] and p["fact"]["kind"]) for p in got[:3]], [
            ("Eth2/7", "alert"), ("Eth2/8", "changed"), ("Eth1/1", None)])

    def test_the_device_first_then_everything_else(self):
        got = self.offered("gi1/0/24")
        self.assertEqual(list(got), ["Elsewhere"])
        self.assertEqual((got["Elsewhere"][0]["name"], got["Elsewhere"][0]["where"]),
                         ("Gi1/0/24", "far-secret"))
        self.assertEqual(self.named(self.offered("far-secret gi1"))[0], "Gi1/0/24")
        self.assertEqual(self.named(self.offered("eth1")), ["Eth1/1"])
        alien = self.device("far-alien", tenant=self.other)
        Interface.objects.create(device=alien, name="Gi1/0/24")
        self.assertNotIn("far-alien", json.dumps(self.offered("far"), default=str))
        self.assertEqual(self.offered("%"), {})

    def queries(self, q=""):
        self.login(self.tess)
        with CaptureQueriesContext(connection) as seen:
            self.get(f"{P}{self.problem.pk}/parts/?search={q}")
        return len(seen)

    def test_a_device_with_500_interfaces_costs_the_same(self):
        self.offered()
        few = self.queries(), self.queries("eth")
        ports = Interface.objects.bulk_create(
            Interface(device=self.dev, name=f"Eth3/{n}") for n in range(500))
        Cable.objects.bulk_create(Cable(tenant=self.tenant) for _ in range(20))
        CableTermination.objects.bulk_create(
            CableTermination(cable=c, end="A", interface=i)
            for c, i in zip(Cable.objects.filter(label=""), ports, strict=False))
        many = self.queries(), self.queries("eth")
        self.assertLessEqual(many[0], few[0] + 12)  # the ends of the cables
        self.assertLessEqual(many[1], few[1])
        got = self.offered()
        self.assertEqual((len(got["Interfaces"]), len(got["Cables and circuits"])), (6, 6))

    def test_nothing_you_may_not_view(self):
        self.cable(self.eth, self.far_eth)
        for q in ("", "far-secret", "far", "Gi1/0", "far-secret Gi1", "gi1"):
            self.leaks(self.offered(q, self.tess))
        self.assertEqual(self.offered("", self.bo_user), {})
        self.assertEqual(self.offered("srv", self.bo_user), {})
        self.login(self.uma)
        self.assertEqual(self.client.get(f"{P}{self.problem.pk}/parts/").status_code, 404)
