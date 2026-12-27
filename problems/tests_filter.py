"""The Problem filter of the lists of devices, virtual machines and circuits."""
from __future__ import annotations

from .models import ProblemSettings
from .tests_base import Base


class FilterTests(Base):
    def setUp(self):
        super().setUp()
        self.other = self.device("srv2")
        self.report(self.uma)

    def facet(self, query=""):
        got = self.get(f"/api/devices/facets/?{query}")["facets"]["problem"]
        return {o["value"]: o["count"] for o in got}

    def names(self, value):
        rows = self.get(f"/api/devices/?view=table&f_problem={value}")["results"]
        return [r["name"] for r in rows]

    def test_reported_then_taken(self):
        self.assertEqual(self.facet(), {"reported": 1})
        self.assertEqual(self.names("reported"), ["srv1"])
        self.assertEqual(self.names("taken"), [])
        p = self.the_problem()
        p.status, p.taken_at = p.TAKEN, self.now
        p.save()
        self.assertEqual(self.facet(), {"taken": 1})
        self.assertEqual(self.names("reported,taken"), ["srv1"])

    def test_a_ticked_value_stays_and_the_search_counts(self):
        self.assertEqual(self.facet("search=srv2&f_problem=reported"), {"reported": 0})

    def test_nothing_of_a_hidden_problem(self):
        ProblemSettings.objects.create(tenant=self.tenant, visible="some")
        self.assertEqual(self.facet(), {"reported": 1})  # it is their own report
        self.login(self.user("vic"))
        self.assertEqual(self.facet(), {})
        self.assertEqual(self.names("reported"), [])

    def test_the_other_lists_have_it(self):
        self.login(self.user("wim", types=("virtualmachine", "circuit")))
        for path in ("virtual-machines", "circuits"):
            got = self.get(f"/api/{path}/facets/")["facets"]
            self.assertEqual(got["problem"], [])
            self.assertEqual(self.get(f"/api/{path}/?view=table&f_problem=taken")["count"], 0)
