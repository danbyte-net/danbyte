"""Programs, packages and Windows updates in the global search, and the page a hit
opens (#451)."""
from __future__ import annotations

import json
from datetime import timedelta
from importlib import import_module
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from api.models import Device
from core.tenant_delete import force_delete_tenant
from danbyte_checks import inventory as inv

from . import package_names, packages
from .models import HostPackage, PackageName
from .tests_discovery import result as linux
from .tests_updates import UpdatesBase
from .tests_windows import standard_account


def windows(*programs, kbs=()):
    return inv.windows_result(json.dumps(standard_account(
        programs=[{"name": n, "version": v, "publisher": "Test"} for n, v in programs],
        packages=[], hotfixes=[{"id": k, "description": "Update"} for k in kbs])))


SOFTWARE = {"device": ["view"], "installedsoftware": ["view"]}


class SearchBase(UpdatesBase):
    def search(self, q, **params):
        r = self.client.get("/api/search/", {"q": q, **params})
        self.assertEqual(r.status_code, 200, r.content[:400])
        return r.json()

    def found(self, q, **params):
        return [(h["type"], h["title"], h["subtitle"]) for h in self.search(q, **params)["hits"]
                if h["type"] in ("program", "package", "windowsupdate")]


class ProgramTests(SearchBase):
    def setUp(self):
        super().setUp()
        self.a = self.host("scada-1", "10.0.0.1", site=self.site)
        self.b = self.host("scada-2", "10.0.0.2", site=self.branch)
        self.vm = self.host("scada-3", "10.0.0.3", vm=True)
        self.read(self.a, windows(("IGSS 14", "14.0.1"), ("100% C++/CLI", "1")))
        self.read(self.b, windows(("IGSS 14", "14.0.2"), ("Only Here", "2")))
        self.read(self.vm, windows(("IGSS 14", "14.0.2")))
        self.login(self.su)

    def test_one_hit_with_the_number_of_hosts(self):
        for q in ("IGSS 14", "igss 14", "IGSS", "gss", "14 igss", "type:program igss"):
            self.assertEqual(self.found(q), [("program", "IGSS 14", "3 hosts")], q)
        got = self.search("igss")
        self.assertIn({"type": "program", "label": "Program", "count": 1}, got["facets"]["types"])
        self.assertEqual(got["total"], 1)
        for q in ("igss 15", "%", "i", "type:device igss", "site:Main igss", "10.0.0."):
            self.assertEqual(self.found(q), [], q)

    def test_the_hit_opens_its_hosts(self):
        base = "/api/program-hosts/?name=IGSS%2014"
        got = self.get(f"{base}&view=table&ordering=-name")["results"]
        self.assertEqual([(r["host"]["name"], r["host"]["kind"], r["version"]) for r in got], [
            ("scada-3", "virtual_machine", "14.0.2"), ("scada-2", "device", "14.0.2"),
            ("scada-1", "device", "14.0.1")])
        self.assertEqual(self.get(f"{base}&view=table&f_version=14.0.2")["count"], 2)
        self.assertEqual(self.get(f"{base}&search=scada-1")["count"], 1)
        facets = self.get("/api/program-hosts/facets/?name=IGSS%2014")
        self.assertEqual({b["value"]: b["count"] for b in facets["facets"]["version"]},
                         {"14.0.1": 1, "14.0.2": 2})
        for column in facets["sortable"]:
            self.get(f"{base}&view=table&ordering={column}")
        self.get("/api/program-hosts/", 400)
        # A name that has to be written differently in an address.
        hit = self.search("c++")["hits"][0]
        self.assertEqual(hit["url"], "/programs/100%25%20C%2B%2B%2FCLI")
        r = self.client.get("/api/program-hosts/", {"name": hit["title"]})
        self.assertEqual(r.json()["count"], 1)

    def test_only_what_the_reader_may_see(self):
        theirs = self.host("t", "10.0.0.9", tenant=self.other)
        self.read(theirs, windows(("Their Secret", "1")))
        self.assertEqual(self.found("secret"), [])
        self.member("site", SOFTWARE, sites=[self.site])
        self.assertEqual(self.found("igss"), [("program", "IGSS 14", "1 host")])
        self.assertEqual(self.get("/api/program-hosts/?name=IGSS%2014")["count"], 1)
        # A name that is only on a host of another site is no hit, not even with none.
        got = self.search("only here")
        self.assertEqual((got["total"], got["hits"], got["facets"]["types"]), (0, [], []))
        self.assertEqual(self.get("/api/program-hosts/?name=Only%20Here")["count"], 0)
        self.member("nosoft", {"device": ["view"], "virtualmachine": ["view"]})
        self.assertEqual(self.found("igss"), [])
        self.get("/api/program-hosts/?name=IGSS%2014", 403)

    def test_off_with_discovery(self):
        with self.settings(DISCOVERY_ENABLED=False):
            self.assertEqual(self.found("igss"), [])
            self.get("/api/program-hosts/?name=IGSS%2014", 404)

    def test_an_object_comes_first(self):
        self.host("igss 14", "10.0.0.20")
        self.assertEqual([h["type"] for h in self.search("igss 14")["hits"][:2]],
                         ["device", "program"])

    def test_a_package_of_linux(self):
        h = self.host("web", "10.0.0.30")
        self.read(h, linux())
        name = HostPackage.objects.filter(device=h).values_list("name", flat=True)[0]
        self.assertIn(("package", name, "1 host"), self.found(name))
        self.assertEqual(self.found(name, type="program"), [])


class NameListTests(SearchBase):
    def names(self, tenant=None):
        return set(PackageName.objects.filter(tenant=tenant or self.tenant).values_list(
            "name", flat=True))

    def setUp(self):
        super().setUp()
        self.a, self.b = self.host("a", "10.0.0.1"), self.host("b", "10.0.0.2")
        self.read(self.a, windows(("One", "1"), ("Both", "1")))
        self.read(self.b, windows(("Both", "1")))
        self.login(self.su)

    def test_a_leftover_name_is_no_hit(self):
        self.read(self.a, windows(("Both", "1")))
        self.assertIn("One", self.names())
        self.assertEqual((self.found("one"), self.found("both")),
                         ([], [("program", "Both", "2 hosts")]))
        # The 30 days are over.
        packages.purge_removed(timezone.now() + timedelta(days=31))
        self.assertEqual(self.found("one"), [])
        # Deleted hosts.
        Device.objects.filter(pk__in=[self.a.pk, self.b.pk]).delete()
        self.assertIn("Both", self.names())
        self.assertEqual(self.search("both")["total"], 0)
        self.assertEqual(package_names.rebuild(), (0, 2))
        self.assertEqual(self.names(), set())

    def test_it_comes_back(self):
        self.read(self.a, windows(("Both", "1")))
        package_names.rebuild()
        self.assertEqual(self.names(), {"Both"})
        self.read(self.a, windows(("One", "1"), ("Both", "1")))
        self.assertEqual(self.found("one"), [("program", "One", "1 host")])

    def test_the_nightly_rebuild_adds_what_is_missing(self):
        # Rows that came without a read: another tenant's now, or restored.
        HostPackage.objects.filter(device=self.a).update(tenant=self.other)
        call_command("rebuild_search_index", stdout=StringIO())
        self.assertEqual(self.names(), {"Both"})
        self.assertEqual(self.names(self.other), {"One", "Both"})
        PackageName.objects.all().delete()
        self.assertEqual(package_names.rebuild(), (3, 0))
        self.assertTrue(PackageName.objects.get(name="One").windows)

    def test_a_deleted_tenant(self):
        t = self.host("t", "10.0.0.9", tenant=self.other)
        self.read(t, windows(("Theirs", "1")))
        self.assertEqual(self.names(self.other), {"Theirs"})
        force_delete_tenant(self.other)
        self.assertFalse(PackageName.objects.filter(name="Theirs").exists())

    def test_what_is_there_already_is_filled_in(self):
        PackageName.objects.all().delete()
        with connection.cursor() as cur:
            cur.execute(import_module("discovery.migrations.0023_package_names").FILL)
        self.assertEqual(self.names(), {"One", "Both"})
        self.assertEqual(self.found("one"), [("program", "One", "1 host")])


class UpdateTests(SearchBase):
    def setUp(self):
        super().setUp()
        self.a = self.host("a", "10.0.0.1", site=self.site)
        self.b = self.host("b", "10.0.0.2", site=self.branch)
        self.read(self.a, windows(kbs=["KB5128942"]))
        self.read(self.b, windows(kbs=["KB5128942", "KB5128999"]))
        self.login(self.su)

    def test_a_kb(self):
        for q in ("KB5128942", "kb5128942", "5128942", "type:kb 5128942"):
            got = self.search(q)["hits"]
            self.assertEqual([(h["title"], h["subtitle"], h["url"]) for h in got],
                             [("KB5128942", "2 hosts", "/windows-updates/KB5128942?verdict=installed")], q)
        self.assertEqual({t for _k, t, _s in self.found("KB5128")}, {"KB5128942", "KB5128999"})
        self.assertEqual(self.found("5128"), [])
        self.assertEqual(self.found("KB5555555"),
                         [("windowsupdate", "KB5555555", "Not in the list of any host")])
        self.assertEqual(self.search("KB5555555")["hits"][0]["url"], "/windows-updates/KB5555555")

    def test_only_what_the_reader_may_see(self):
        self.member("site", SOFTWARE, sites=[self.site])
        self.assertEqual(self.found("KB5128"), [("windowsupdate", "KB5128942", "1 host")])
        # The same answer as for one that is on no host at all.
        self.assertEqual(self.found("KB5128999")[0][2], self.found("KB5555555")[0][2])
        self.member("none", {"installedsoftware": ["view"]})
        self.assertEqual(self.found("KB5128942"), [])
