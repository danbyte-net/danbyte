"""The problems an object had before."""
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


class BeforeTests(PartsBase):
    def before(self, obj, user=None, want=200, version=""):
        self.login(user or self.admin)
        return self.get(f"{P}before/?object_type={obj._meta.model_name}&object_id={obj.pk}"
                        f"&version={version}", want)

    def how(self, obj, **kw):
        return [r["named_as"] for r in self.before(obj, **kw)["results"]]

    def test_the_three_are_told_apart(self):
        soft = InstalledSoftware.objects.create(tenant=self.tenant, application=self.app("nginx"),
                                                device=self.dev, version="1.24")
        self.assertEqual(self.how(self.eth), [])
        self.assertEqual(self.how(self.dev), ["reported"])
        self.note("Not", self.eth, soft)
        self.assertEqual(self.how(self.eth), ["mentioned"])
        self.suspect(self.eth)
        self.assertEqual(self.how(self.eth), ["suspected"])
        part = ProblemPart.objects.get(suspected=True)
        self.act("solve", text="Optic", at_fault=[str(part.pk)])
        self.assertEqual(self.how(self.eth), ["at_fault"])
        self.assertEqual(self.how(self.dev), ["at_fault"])
        self.assertEqual(self.how(self.model), ["reported"])
        self.assertEqual(self.how(soft.application), ["mentioned"])
        [row] = self.before(soft.application)["results"]
        self.assertEqual((row["solved_text"], [p["name"] for p in row["at_fault"]]),
                         ("Optic", ["Eth1/1"]))

    def test_ruled_out_is_no_history(self):
        got = self.suspect(self.eth)
        self.act("not-suspected", part=got["suspected"]["parts"][0]["id"])
        self.assertEqual(self.how(self.eth), [])

    def test_not_a_problem_is_no_history(self):
        self.suspect(self.eth)
        self.act("solve", **{"as": "not_a_problem"})
        self.assertEqual((self.how(self.eth), self.how(self.dev)), ([], []))

    def test_the_type_of_a_module_that_is_gone(self):
        psu = ModuleType.objects.create(tenant=self.tenant, name="PWR", manufacturer=self.maker)
        bay = ModuleBay.objects.create(device=self.dev, name="PSU 1")
        module = Module.objects.create(device=self.dev, module_bay=bay, module_type=psu)
        self.suspect(module)
        module.delete()
        self.assertEqual(self.how(psu), ["suspected"])

    def test_versions(self):
        self.suspect(self.os)
        self.dev.software_version = "17.12.1"
        self.dev.save()
        self.note("Now", self.os)
        got = self.before(self.os)
        self.assertEqual(got["versions"], [
            {"version": "17.12.1", "count": 1}, {"version": "17.9.4", "count": 1}])
        self.assertEqual(self.before(self.os, version="17.9.4")["count"], 1)
        self.assertEqual(self.before(self.os, version="15")["count"], 0)

    def test_who_reads_it(self):
        self.suspect(self.eth)
        self.suspect(self.far_eth)
        self.act("solve", at_fault=[str(p.pk) for p in ProblemPart.objects.all()])
        self.before(self.eth, self.uma, 404)
        self.assertEqual(self.how(self.dev, user=self.uma), [])  # may not open the problem
        self.before(self.far_eth, self.tess, 404)
        self.before(self.eth, self.bo_user, 404)
        [row] = self.before(self.eth, self.tess)["results"]
        self.assertEqual(([p["name"] for p in row["at_fault"]], row["at_fault_hidden"]),
                         (["Eth1/1"], 1))

    def test_a_part_you_cant_view_isnt_said_to_be_there(self):
        only = self.on_team("devonly", self.boss, ["device"])
        self.suspect(self.far_eth)
        self.assertEqual(self.how(self.far), ["suspected"])
        self.assertEqual(self.how(self.far, user=only), [])

    def test_queries(self):
        self.suspect(self.eth)
        self.act("solve", at_fault=[str(ProblemPart.objects.get().pk)])

        def cost():
            with CaptureQueriesContext(connection) as seen:
                self.before(self.eth, self.tess)
            return len(seen)
        cost()
        few = cost()
        for n in range(6):
            p = Problem.objects.create(tenant=self.tenant, number=100 + n, object_type="device",
                                       object_id=self.dev.pk, team=self.net)
            ProblemPart.objects.create(problem=p, object_type="interface", object_id=self.eth.pk,
                                       name="Eth1/1", suspected=True, at_fault=True)
        self.assertEqual(cost(), few)
