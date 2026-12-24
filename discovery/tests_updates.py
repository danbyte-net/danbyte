"""The updates of a host as rows: what a read writes, what one without an answer
leaves alone, the pages, and who has a KB (#451)."""
from __future__ import annotations

import json
from datetime import date, timedelta
from importlib import import_module

from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone

from danbyte_checks import inventory as inv
from vulnerabilities.models import Cve, MsrcMonth

from . import host_updates, packages, windows_updates
from .models import HostOsFact, HostUpdate
from .tests_discovery import ApiBase
from .tests_discovery import result as linux
from .tests_windows import DENIED, standard_account


def answer(kbs=(), *, build="20348", ubr=2700, refused=False, old=False, **over):
    """A Windows Server's answer with the updates ``{kb: day}``."""
    doc = standard_account(
        current_build=build, ubr=ubr, installation_type="Server",
        product_name="Windows Server 2022 Standard", display_version="21H2",
        packages=[], hotfixes=[{"id": k, "description": "Update", "installed_on": d}
                               for k, d in dict(kbs).items()], **over)
    state = DENIED if refused else "ok"
    doc["parts"] = {**doc["parts"], "hotfixes": state, "packages": state, "features": "ok"}
    if old:
        doc["schema"] = 1
        doc.pop("parts")
    return inv.windows_result(json.dumps(doc))


def microsoft(records, month="2026-Nov"):
    """``{cve: {product key: (fixed builds, kbs)}}`` in the store."""
    for cve, products in records.items():
        Cve.objects.create(vuln_id=cve, source="msrc", msrc={month: {
            "revised": "2026-11-10", "products": {
                k: {"fixed": list(f), "kbs": list(kbs)} for k, (f, kbs) in products.items()}}})
    MsrcMonth.objects.create(month=month, starts_on=date(2026, 11, 1), read_at=timezone.now(),
                             via="server")


class DayTests(SimpleTestCase):
    def test_what_windows_writes(self):
        for text, day in (("2026-12-13", date(2026, 12, 13)),
                          ("10/9/2024 12:00:00 AM", date(2024, 10, 9)),
                          ("12/09/2026 00:00:00", date(2026, 12, 9)),
                          ("01cc6b1a2b3c4d5e", date(2011, 9, 4)),
                          ("", None), ("23/10/2024", None), ("1/1/1601", None),
                          ("2026-13-40", None), ("ffffffffffffffff", None), (None, None)):
            self.assertEqual(host_updates.parse_day(text), day, text)
        ahead = (date.today() + timedelta(days=30)).isoformat()
        self.assertIsNone(host_updates.parse_day(ahead))


class UpdatesBase(ApiBase):
    def setUp(self):
        cache.clear()

    def read(self, host, found, now=None):
        packages.store(host.tenant, host, None, found, now=now)
        kind = "virtual_machine" if hasattr(host, "vcpus") else "device"
        return HostOsFact.objects.get(**{kind: host})

    def get(self, url, status=200):
        r = self.client.get(url)
        self.assertEqual(r.status_code, status, f"{url}: {r.content[:400]}")
        return r.json()

    def kbs(self, host):
        return sorted(HostUpdate.objects.filter(device=host).values_list("kb", flat=True))


class StoreTests(UpdatesBase):
    def test_a_read_replaces_the_updates(self):
        h = self.host("a", "10.0.0.1")
        f = self.read(h, answer({"KB5000001": "2026-10-01", "KB5000002": "11/18/2026"}))
        self.assertEqual(f.last_updated_on, date(2026, 11, 18))
        self.assertEqual(f.updates_read_at, f.collected_at)
        kept = HostUpdate.objects.get(device=h, kb="KB5000002").pk
        f = self.read(h, answer({"KB5000002": "2026-11-18", "KB5000003": ""}))
        self.assertEqual(self.kbs(h), ["KB5000002", "KB5000003"])
        self.assertEqual(HostUpdate.objects.get(device=h, kb="KB5000002").pk, kept)
        # An empty answer is an answer: none.
        f = self.read(h, answer())
        self.assertEqual((self.kbs(h), f.last_updated_on), ([], None))
        self.assertIsNotNone(f.updates_read_at)

    def test_no_answer_keeps_what_was_known(self):
        h = self.host("a", "10.0.0.1")
        first = timezone.now() - timedelta(days=9)
        self.read(h, answer({"KB5000001": "2026-10-01"}), now=first)
        for found, said in ((answer(refused=True), "refused"), (answer(old=True), "unknown")):
            f = self.read(h, found)
            self.assertEqual(self.kbs(h), ["KB5000001"])
            self.assertEqual((f.updates_read_at, f.last_updated_on), (first, date(2026, 10, 1)))
            self.assertEqual(host_updates.state(f)["state"], said)
        # An Outpost from before 0.22 that names some has read them.
        f = self.read(h, answer({"KB5000004": "10/9/2024 12:00:00 AM"}, old=True))
        self.assertEqual(self.kbs(h), ["KB5000004"])
        self.assertEqual(host_updates.state(f)["state"], "read")

    def test_never_read_is_not_none(self):
        f = self.read(self.host("a", "10.0.0.1"), answer(refused=True))
        self.assertIsNone(f.updates_read_at)
        self.assertEqual(host_updates.state(f)["state"], "refused")

    def test_a_host_that_became_linux(self):
        h = self.host("a", "10.0.0.1")
        self.read(h, answer({"KB5000001": "2026-10-01"}))
        f = self.read(h, linux())
        self.assertEqual((self.kbs(h), f.last_updated_on, f.updates_read_at), ([], None, None))
        self.assertIsNone(host_updates.state(f))

    def test_what_is_stored_gets_its_rows(self):
        from django.apps import apps

        fill = import_module("discovery.migrations.0021_fill_host_updates").fill
        a, b = self.host("a", "10.0.0.1"), self.host("b", "10.0.0.2")
        self.read(a, inv.windows_result(json.dumps(standard_account())))
        self.read(b, answer(refused=True))
        HostUpdate.objects.all().delete()
        HostOsFact.objects.update(updates_read_at=None, last_updated_on=None)
        for _ in range(2):
            fill(apps, None)
            self.assertEqual(sorted(HostUpdate.objects.filter(device=a).values_list(
                "kb", "build")), [("", "26300.10251"), ("KB5072653", "")])
        f = HostOsFact.objects.get(device=a)
        self.assertEqual(f.updates_read_at, f.collected_at)
        self.assertIsNotNone(f.last_updated_on)
        self.assertIsNone(HostOsFact.objects.get(device=b).updates_read_at)


class HostPageTests(UpdatesBase):
    def test_the_updates_of_a_host(self):
        microsoft({"CVE-2026-1": {"windows_11_26h2_x64": (["10.0.26300.10251"], ["5130001"])}})
        self.login(self.su)
        for vm in (False, True):
            h = self.host(f"pc{vm}", f"10.0.0.{10 + vm}", vm=vm)
            self.read(h, inv.windows_result(json.dumps(standard_account())))
            got = self.get(f"/api/{'virtual-machines' if vm else 'devices'}/{h.pk}/updates/")
            self.assertEqual(got["count"], 2)
            rollup, kb = got["results"]
            self.assertEqual((rollup["kb"], rollup["build"], rollup["kind"]),
                             ("KB5130001", "26300.10251", "Cumulative update"))
            self.assertEqual(kb["url"], "https://support.microsoft.com/help/5072653")
            self.assertEqual((got["updates"]["state"], got["updates"]["source"]),
                             ("read", "registry"))
        h = self.host("no", "10.0.0.20")
        self.read(h, answer(refused=True))
        got = self.get(f"/api/devices/{h.pk}/updates/")
        self.assertEqual((got["count"], got["updates"]["state"], got["updates"]["error"]),
                         (0, "refused", "0x80041003"))
        head = self.get(f"/api/devices/{h.pk}/packages/?page_size=1")["os"]["updates"]
        self.assertEqual((head["count"], head["state"]), (0, "refused"))

    def test_who_may_read_them(self):
        h = self.host("a", "10.0.0.1", site=self.site)
        far = self.host("b", "10.0.0.2", site=self.branch)
        theirs = self.host("t", "10.0.0.3", tenant=self.other)
        for x in (h, far, theirs):
            self.read(x, answer({"KB5000001": "2026-10-01"}))
        both = {"device": ["view"], "installedsoftware": ["view"]}
        self.member("site", both, sites=[self.site])
        self.assertEqual(self.get(f"/api/devices/{h.pk}/updates/")["count"], 1)
        for x in (far, theirs):
            self.get(f"/api/devices/{x.pk}/updates/", 404)
        self.assertEqual(self.get("/api/windows-updates/")["results"][0]["hosts"], 1)
        hosts = self.get("/api/windows-updates/KB5000001/hosts/")["results"]
        self.assertEqual([r["host"]["name"] for r in hosts], ["a"])
        counts = self.get("/api/windows-updates/KB5000001/")["hosts"]
        self.assertEqual(counts["installed"], 1)
        self.assertEqual(self.get("/api/windows-updates/KB5000001/hosts/table-ids/")["count"], 1)
        self.member("nosoft", {"device": ["view"]})
        for url in (f"/api/devices/{h.pk}/updates/", "/api/windows-updates/",
                    "/api/windows-updates/KB5000001/", "/api/windows-updates/KB5000001/hosts/",
                    "/api/windows-updates/KB5000001/hosts/facets/"):
            self.get(url, 403)
        with self.settings(DISCOVERY_ENABLED=False):
            self.get("/api/windows-updates/", 404)


class ListTests(UpdatesBase):
    def test_column_filter_and_sort(self):
        self.login(self.su)
        today = timezone.localdate()
        for vm, path in ((False, "devices"), (True, "virtual-machines")):
            for n, days in enumerate((5, 45, 200)):
                h = self.host(f"h{days}", f"10.{1 + vm}.0.{n + 1}", vm=vm)
                self.read(h, answer({"KB5000001": (today - timedelta(days=days)).isoformat()}))
            self.host("never", f"10.{1 + vm}.0.9", vm=vm)

            def names(query, path=path):
                return [r["name"] for r in self.get(f"/api/{path}/?{query}")["results"]]

            self.assertEqual(names("os_updated_older_than=30&ordering=name"), ["h45", "h200"])
            self.assertEqual(names("view=table&f_os_updated=older"), ["h200"])
            self.assertEqual(names("view=table&f_os_updated=__none__"), ["never"])
            self.assertEqual(names("view=table&ordering=os_updated"),
                             ["h200", "h45", "h5", "never"])
            self.get(f"/api/{path}/?os_updated_older_than=soon", 400)
            facet = self.get(f"/api/{path}/facets/")["facets"]["os_updated"]
            self.assertEqual({b["value"]: b["count"] for b in facet},
                             {"30": 1, "60": 1, "older": 1, "__none__": 1})
            row = self.get(f"/api/{path}/?view=table&f_os_updated=30")["results"][0]
            self.assertEqual(row["os_updated_on"], (today - timedelta(days=5)).isoformat())
            self.assertEqual(self.get(f"/api/{path}/{row['id']}/")["os_updated_on"],
                             row["os_updated_on"])


class AcrossHostsTests(UpdatesBase):
    def setUp(self):
        super().setUp()
        self.login(self.su)
        microsoft({
            "CVE-2026-1": {"windows_server_2022": (["10.0.20348.2762"], ["5044281"])},
            "CVE-2026-2": {"windows_server_2025": (["10.0.26100.2033"], ["5044284"]),
                           "windows_11_24h2_x64": (["10.0.26100.2033"], ["5044284"])},
            # A month with two of each: nobody says which is whose.
            "CVE-2026-3": {"windows_server_2022": (["10.0.20348.2800", "10.0.20348.2805"],
                                                   ["5050001", "5050002"])}})
        kb = {"KB5044281": "2026-10-09"}
        self.read(self.host("has", "10.0.0.1"), answer(kb, ubr=2762))
        self.read(self.host("newer", "10.0.0.2"), answer({"KB5060000": "2026-12-09"}, ubr=3100))
        self.read(self.host("behind", "10.0.0.3"), answer({"KB5000001": "2026-01-09"}, ubr=2500))
        # Refused, but its build answers.
        self.read(self.host("shut-new", "10.0.0.4"), answer(refused=True, ubr=2900))
        self.read(self.host("shut-old", "10.0.0.5"), answer(refused=True, ubr=2500))
        self.read(self.host("shut", "10.0.0.6"), answer(refused=True, ubr=None))
        self.read(self.host("pc", "10.0.0.7", vm=True), answer(
            {"KB5000001": "2026-01-09"}, build="26100", ubr=2033))
        self.host("nobody read it", "10.0.0.8")
        self.read(self.host("theirs", "10.0.0.9", tenant=self.other), answer(kb))

    def verdicts(self, key):
        return {r["host"]["name"]: r["verdict"]
                for r in self.get(f"/api/windows-updates/{key}/hosts/")["results"]}

    def test_a_kb_microsoft_names(self):
        self.assertEqual(self.verdicts("KB5044281"), {
            "has": "installed", "newer": "newer", "shut-new": "newer", "behind": "missing",
            "shut-old": "missing", "shut": "unknown", "pc": "other_release"})
        self.assertEqual(self.verdicts("5044281"), self.verdicts("kb5044281"))
        got = self.get("/api/windows-updates/KB5044281/")
        self.assertEqual(got["builds"], ["20348.2762"])
        self.assertEqual(got["hosts"], {"installed": 1, "newer": 2, "missing": 2, "unknown": 1,
                                        "not_listed": 0, "other_release": 1})

    def test_a_kb_nobody_names(self):
        """Without a build only the list of the host answers."""
        for kb in ("KB5000001", "KB5050001"):
            self.assertEqual(self.get(f"/api/windows-updates/{kb}/")["builds"], [])
        self.assertEqual(self.verdicts("KB5000001"), {
            "behind": "installed", "pc": "installed", "has": "not_listed",
            "newer": "not_listed", "shut-new": "unknown", "shut-old": "unknown", "shut": "unknown"})

    def test_a_cumulative_update_by_its_build(self):
        pc = self.host("win11", "10.0.0.11")
        doc = standard_account(ubr=2033, packages=[
            {"name": "Package_for_RollupFix~31bf3856ad364e35~amd64~~26100.2033.1.8",
             "high": 31220000, "low": 1}])
        self.read(pc, inv.windows_result(json.dumps(doc)))
        # It counts under the KB that Microsoft's data gives the build.
        rows = {r["id"]: r for r in self.get("/api/windows-updates/")["results"]}
        self.assertEqual((rows["KB5044284"]["hosts"], rows["KB5044284"]["build"]),
                         (1, "26100.2033"))
        self.assertEqual(rows["KB5000001"]["hosts"], 2)
        got = self.verdicts("26100.2033")
        self.assertEqual((got["win11"], got["pc"]), ("installed", "newer"))
        # A build nobody has a KB for: the build itself, on every release that shares it.
        got = self.verdicts("26100.1500")
        self.assertEqual((got["win11"], got["pc"], got["has"]),
                         ("newer", "newer", "other_release"))

    def test_rail_sort_and_nonsense(self):
        base = "/api/windows-updates/KB5044281/hosts/"
        got = self.get(f"{base}?view=table&f_verdict=missing,unknown&ordering=-name")
        self.assertEqual([r["host"]["name"] for r in got["results"]],
                         ["shut-old", "shut", "behind"])
        facets = self.get(f"{base}facets/")
        self.assertEqual({b["value"]: b["count"] for b in facets["facets"]["verdict"]},
                         {"installed": 1, "newer": 2, "missing": 2, "unknown": 1,
                          "other_release": 1})
        for column in facets["sortable"]:
            self.get(f"{base}?ordering={column}")
        self.assertEqual(self.get(f"{base}?search=shut-")["count"], 2)
        self.get("/api/windows-updates/KB1/", 404)
        self.get("/api/windows-updates/hello/hosts/", 404)

    def test_new_documents_are_read(self):
        self.assertEqual(windows_updates.known().builds["KB5044281"], {"20348": 2762})
        with self.assertNumQueries(1):
            windows_updates.known()
        microsoft({"CVE-2026-9": {"windows_server_2022": (["10.0.20348.3200"], ["5070009"])}},
                  "2026-Dec")
        self.assertIn("KB5070009", windows_updates.known().builds)
