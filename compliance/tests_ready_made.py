"""The ready-made rules (#616): right names, and adding them."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from django.utils import timezone

from api.models import Device, DeviceRole, IPAddress, Prefix
from auth_api.models import ObjectPermission, UserProfile
from core.models import Tag
from discovery.models import (
    HostAntivirus,
    HostOsFact,
    HostPackage,
    InventoryHostResult,
    InventoryProfile,
    InventoryRun,
    ObservedService,
)
from monitoring.models import SharedCredential

from . import auto_tags, ready_made, ready_made_api
from .installed import found
from .models import (
    CompliancePlace,
    ComplianceRule,
    EolProduct,
    EolSettings,
    TagRule,
)
from .tests_auto_tags import Base
from .windows_roles import numbers

#: ``{program: {"it": names of the program, "other": names that begin alike}}``, from the
#: winget index and the package lists of Debian and Ubuntu. Made by
#: ``scripts/ready_made_names.py``.
NAMES = json.loads((Path(__file__).parent / "testdata/ready_made_names.json").read_text())


def fits(pattern: str, name: str) -> bool:
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), name, re.I) is not None


PROGRAMS = [q for u in ready_made.USES for p in u.programs for q in p.all()]
#: What the installer writes, where winget only knows the name of the package.
INSTALLED = {"tigervnc": "TigerVNC 1.16.2 (20260114)", "frostwire": "FrostWire 7.0.3",
             "soulseek": "SoulseekQt version 2024.6.30",
             "softperfect-scanner": "SoftPerfect Network Scanner version 26.12"}


class ListTests(SimpleTestCase):
    def test_no_program_is_taken_for_another(self):
        for p in PROGRAMS:
            names = (*p.windows, *p.linux, *(n for _y, n in p.years))
            if not names:
                continue
            there = NAMES[p.key]
            self.assertEqual([n for n in there["other"] if any(fits(x, n) for x in names)], [],
                             p.key)
            self.assertTrue(all(any(fits(x, n) for x in names) for n in [
                *there["it"], *([INSTALLED[p.key]] if p.key in INSTALLED else ())]), p.key)

    def test_everything_has_a_proof(self):
        self.assertEqual(len(ready_made.BY_KEY), len(ready_made.USES))
        for u in ready_made.USES:
            self.assertRegex(u.key, r"^use-[a-z-]{2,28}$")
            self.assertEqual(len({p.key for p in u.programs}), len(u.programs), u.key)
        for p in PROGRAMS:
            self.assertRegex(
                p.proof, r"^((winget|file):\S+|(source|docs):https://\S+|read|repo|iana)$", p.key)
            self.assertTrue(p.ports or p.roles or p.windows or p.linux or p.years or p.dotnet, p.key)
            for name in (*p.windows, *p.linux):
                # A * only behind a name and what begins its version.
                self.assertRegex(name, r"^[^*]{3,}\*?( SSL \(64 bit\))?$", p.key)
            for name in p.linux:
                self.assertEqual(name, name.lower(), p.key)

    def test_a_rule_says_what_was_chosen(self):
        """What a rule was made with is read back from its conditions."""
        for u in ready_made.USES:
            if u.kind == "eol":
                continue
            some = tuple(p.key for p in u.programs[:3])
            chosen = ready_made.Options(
                some, tuple((k, "2017") for k in some) if u.kind == "versions" else (),
                ("r",) if u.place else (), ("Agent",) if u.kind == "missing" else (),
                90 if u.days else None)
            if u.kind in ("missing", "days", "fixed"):
                chosen = ready_made.Options(names=chosen.names, days=chosen.days)
            condition = u.condition(chosen)
            if u.kind == "fixed":
                self.assertEqual(u.condition(u.chosen_in(condition)), condition)
                continue
            back = u.chosen_in(condition)
            self.assertEqual((back, u.condition(back)), (chosen, condition), u.key)
            self.assertEqual(u.chosen_in({**condition, "x": 1}) and u.condition(
                u.chosen_in({"kind": "has", "field": "package", "negated": False,
                             "match": {"names": ["Other"]}})) == condition, False, u.key)

    def test_the_years_of_sql_server(self):
        use = ready_made.BY_KEY["use-old-programs"]
        node = use.condition(ready_made.Options(("sql-server",), (("sql-server", "2014"),)))
        self.assertEqual(node["match"], {"names": [
            "Microsoft SQL Server 2008 (64-bit)", "Microsoft SQL Server 2008 R2 (64-bit)",
            "Microsoft SQL Server 2012 (64-bit)"]})


class UseTests(Base):
    """Each use on a host it must hit, one it must not, and one nobody read."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.hit, cls.miss = (Device.objects.create(tenant=cls.tenant, name=n, site=cls.hq)
                             for n in ("hit", "miss"))
        cls.role, cls.other_role = (DeviceRole.objects.create(
            tenant=cls.tenant, name=n, slug=n.lower()) for n in ("Server", "Plant"))
        profile = InventoryProfile.objects.create(
            tenant=cls.tenant, name="all", kind="service_scan",
            ports=[*{n for p in PROGRAMS for n in (*p.ports, *p.else_ports)}, 80])
        run = InventoryRun.objects.create(tenant=cls.tenant, profile=profile,
                                          kind="service_scan")
        for h in (cls.hit, cls.miss):
            cls.read(h, ("Notepad++", "8"), parts={"features": {"state": "read"}})
            InventoryHostResult.objects.create(tenant=cls.tenant, run=run, device=h,
                                               status="ok", finished_at=cls.now)
        HostOsFact.objects.filter(device__in=(cls.hit, cls.miss)).update(
            features=["File and Storage Services"], feature_ids=[481], updates_read_at=cls.now,
            last_updated_on=timezone.localdate())

    def outcome(self, use, chosen):
        got = auto_tags.judge(
            TagRule(tenant=self.tenant, name="x", object_types=["device"],
                    condition=use.condition(chosen)), "device", [(None, ())],
            among={self.hit.pk, self.miss.pk, self.never.pk})
        self.assertEqual(got.error, "")
        names = {self.hit.pk: "hit", self.miss.pk: "miss", self.never.pk: "never"}
        return ({names[h] for h in got.wanted}, {names[h] for h in got.without},
                {names[h] for h in got.unknown})

    def give(self, program):
        """The hit has it."""
        if program.ports or program.else_ports:
            self.open(program.ports[0])
        elif program.roles:
            HostOsFact.objects.filter(device=self.hit).update(
                features=["Fil- og lagertjenester", "x"],
                feature_ids=[481, *numbers(program.roles[0])])
        else:
            name = (*program.windows, *program.linux)[0].replace("*", "7")
            self.read(self.hit, (name, "1"), parts={"features": {"state": "read"}},
                      publisher=f"{program.publisher} Ltd")
            HostOsFact.objects.filter(device=self.hit).update(
                features=["File and Storage Services"], feature_ids=[481])

    def open(self, port, host=None):
        prefix, _ = Prefix.objects.get_or_create(tenant=self.tenant, cidr="10.0.0.0/24")
        ip, _ = IPAddress.objects.get_or_create(
            tenant=self.tenant, prefix=prefix, ip_address="10.0.0.1")
        ObservedService.objects.create(
            tenant=self.tenant, ip_address=ip, device=host or self.hit, address="10.0.0.1",
            port=port, first_seen=self.now, last_seen=self.now)

    def test_one_of_them_is_there(self):
        for u in ready_made.USES:
            if u.kind != "programs":
                continue
            Device.objects.update(role=self.role)
            everything = ready_made.Options(
                tuple(p.key for p in u.programs), roles=(str(self.role.pk),) if u.place else ())
            with self.subTest(u.key):
                self.assertEqual(self.outcome(u, everything), (set(), {"hit", "miss"}, {"never"}))
                for p in u.programs:
                    from django.db import transaction
                    with transaction.atomic():
                        first = next(p.all())
                        if first.else_ports:
                            HostOsFact.objects.filter(device=self.hit).update(
                                features=["Fil- og lagertjenester", "x"],
                                feature_ids=[481, *numbers(first.roles[0])])
                        else:
                            self.give(first)
                        self.assertEqual(self.outcome(u, everything), (
                            {"hit"}, {"miss"}, {"never"}), p.key)
                        if u.place:
                            # Another role: not even a host nobody read.
                            Device.objects.update(role=self.other_role)
                            self.assertEqual(self.outcome(u, everything)[0], set())
                            self.assertEqual(self.outcome(u, everything)[2], set())
                        transaction.set_rollback(True)

    def test_a_domain_controller_nobody_read(self):
        for port in (88, 389, 445):
            self.open(port, self.never)
        InventoryHostResult.objects.create(
            tenant=self.tenant, run=InventoryRun.objects.get(), device=self.never, status="ok",
            finished_at=self.now)
        use = ready_made.BY_KEY["use-domain-controller"]
        self.assertEqual(self.outcome(use, ready_made.Options(("ad-ds",))),
                         ({"never"}, {"hit", "miss"}, set()))

    def test_older_than_a_version(self):
        use = ready_made.BY_KEY["use-old-programs"]
        for key, name, old, new, version in (
                ("chrome", "Google Chrome", "151.0.7922.40", "159.0.1", "159"),
                ("firefox", "Mozilla Firefox (x64 en-US)", "115.9", "153.0", "153"),
                ("java", "Java 8 Update 401 (64-bit)", "8.0.4010.10", "8.0.5130.9", "8.0.4500"),
                ("python", "Python 3.9.13 (64-bit)", "3.9.13150.0", "3.11.2150.0", "3.11"),
                ("openssl", "OpenSSL 1.1.1w (64-bit)", "1.1.1", "3.5.1", "3.5"),
                ("putty", "PuTTY release 0.79 (64-bit)", "0.79.0.0", "0.85.0.0", "0.85"),
                ("7zip", "7-Zip 24.08 (x64)", "24.08", "26.06", "26.06"),
                ("sql-server", "Microsoft SQL Server 2016 (64-bit)", "13", None, "2017")):
            chosen = ready_made.Options((key,), ((key, version),))
            self.read(self.hit, (name, old), parts={"features": {"state": "read"}})
            self.read(self.miss, (name, new) if new else (
                "Microsoft SQL Server 2017 (64-bit)", "14"),
                parts={"features": {"state": "read"}})
            self.assertEqual(self.outcome(use, chosen), ({"hit"}, {"miss"}, {"never"}), key)

    def test_old_dotnet(self):
        use, parts = ready_made.BY_KEY["use-old-dotnet"], {
            "dotnet": {"state": "read"}, "framework": {"state": "read"}}
        chosen = ready_made.Options(("runtime", "framework"), (
            ("runtime", "10"), ("framework", "4.6.2")))
        new = ((".NET Runtime 10.0.1", "10.0.1"), (".NET Framework 4.8.1", "4.8.1"),
               (".NET Framework 3.5", "3.5"))
        for old, says in (
                (((".NET Runtime 8.0.11", "8.0.11"), *new), ".NET Runtime 8.0.11"),
                (((".NET Framework 4.5.2", "4.5.2"),), "No .NET Framework 4.6.2 or newer")):
            HostPackage.objects.filter(device__in=(self.hit, self.miss)).delete()
            self.read(self.hit, *old, parts=parts)
            self.read(self.miss, *new, parts=parts)
            self.assertEqual(self.outcome(use, chosen), ({"hit"}, {"miss"}, {"never"}), says)
            text = found(self.tenant, "device", use.condition(chosen)["terms"], [self.hit.pk],
                         self.now, hits=True)[self.hit.pk]
            self.assertTrue(text.startswith(says), text)
            self.assertNotIn("4.8.1", text)

    def test_antivirus(self):
        parts = {"antivirus": {"state": "read"}, "defender": {"state": "read"}}
        off, old = ready_made.BY_KEY["use-no-antivirus"], ready_made.BY_KEY["use-old-signatures"]
        for h in (self.hit, self.miss):
            self.read(h, parts=parts)
        defender = HostAntivirus.objects.create(
            tenant=self.tenant, device=self.hit, name="Microsoft Defender Antivirus", state="off",
            builtin=True, seen_at=self.now, signatures_at=self.now - timedelta(days=9))
        HostAntivirus.objects.create(
            tenant=self.tenant, device=self.miss, name="ESET", state="on", seen_at=self.now,
            signatures_at=self.now)
        want, chosen = ({"hit"}, {"miss"}, {"never"}), ready_made.Options()
        text = lambda: found(self.tenant, "device", [off.condition(chosen)], [  # noqa: E731
            self.hit.pk], self.now, hits=True)[self.hit.pk]
        self.assertEqual(self.outcome(off, chosen), want)
        self.assertIn("Microsoft Defender Antivirus, part of Windows, off", text())
        self.assertEqual(self.outcome(old, chosen)[0], set())
        defender.state = "on"
        defender.save()
        self.assertEqual(self.outcome(off, chosen)[0], set())
        self.assertEqual(self.outcome(old, chosen), want)
        defender.delete()
        self.assertEqual(self.outcome(off, chosen), want)
        self.assertEqual(text(), "No antivirus that is on")

    def test_no_update_and_a_missing_program(self):
        HostOsFact.objects.filter(device=self.hit).update(
            last_updated_on=timezone.localdate() - timedelta(days=61))
        self.assertEqual(self.outcome(ready_made.BY_KEY["use-no-updates"],
                                      ready_made.Options(days=60)), ({"hit"}, {"miss"}, {"never"}))
        self.read(self.miss, ("Our Backup Agent", "1"))
        self.assertEqual(
            self.outcome(ready_made.BY_KEY["use-missing"], ready_made.Options(
                names=("Our Backup Agent",))), ({"hit"}, {"miss"}, {"never"}))


class PageTests(Base):
    READY = "/api/tag-rules/ready-made/"

    def post(self, *items):
        return self.client.post(self.READY, {"items": [
            {"key": k, "enabled": on, **more} for k, on, more in items]}, format="json")

    def listed(self):
        got = self.client.get(self.READY)
        self.assertEqual(got.status_code, 200, got.content)
        return {u["key"]: u for u in got.json()["uses"]}

    def one(self, key, **options):
        r = self.client.post(f"{self.READY}{key}/", {"options": options}, format="json") \
            if options else self.client.get(f"{self.READY}{key}/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_what_is_on_your_hosts(self):
        self.login(self.su)
        got = self.listed()
        self.assertEqual({k: got["use-remote-control"][k] for k in ("hosts", "rule", "waits")},
                         {"hosts": 1, "rule": None, "waits": ""})
        self.assertEqual(got["use-games"]["hosts"], 0)
        # Nobody scanned, and no update was read, so nobody knows.
        self.assertEqual((got["use-no-updates"]["hosts"], got["use-no-updates"]["waits"]),
                         (None, "read"))
        self.assertEqual((got["use-plain-login"]["hosts"], got["use-plain-login"]["waits"]),
                         (None, "scan"))
        self.assertEqual({k: got[k]["needs"] for k in (
            "use-os-eol", "use-pc-on-server", "use-missing", "use-old-programs")}, {
            "use-os-eol": "eol", "use-pc-on-server": "roles", "use-missing": "names",
            "use-old-programs": ""})
        self.assertEqual(TagRule.objects.count() + Tag.objects.filter(name="gaming").count(), 0)
        HostOsFact.objects.all().delete()
        self.assertEqual({u["waits"] for u in self.listed().values() if not u["needs"]},
                         {"read", "scan"})

    def test_an_opened_row(self):
        self.login(self.su)
        got = self.one("use-remote-control")
        self.assertEqual((got["total"], got["not_checked"], [
            (h["name"], h["found"]) for h in got["hosts"]]), (1, 2, [
                ("pc", "TeamViewer 15.62.4")]))
        self.assertEqual({p["key"]: p["hosts"] for p in got["programs"][:2]},
                         {"teamviewer": 1, "chrome-remote-desktop": 0})
        self.assertEqual(self.one("use-remote-control", programs=["rustdesk"])["total"], 0)
        self.assertEqual(self.one("use-remote-control", programs=[])["needs"], "programs")
        self.assertEqual(TagRule.objects.count(), 0)
        for bad in ({"programs": ["x"]}, {"programs": "x"}, {"versions": []}):
            r = self.client.post(f"{self.READY}use-games/", {"options": bad}, format="json")
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(self.client.get(f"{self.READY}use-nothing/").status_code, 404)

    def test_the_versions_that_are_proposed(self):
        self.login(self.su)
        EolSettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        today = timezone.localdate()
        soon, gone = (today + timedelta(days=90)).isoformat(), "2020-01-01"
        for name, releases in (
                ("firefox", (("162", soon, False), ("153", None, False), ("152", gone, True),
                             ("115", soon, False))),
                ("mssqlserver", (("14.0", soon, False), ("13.0", gone, True)))):
            EolProduct.objects.create(source="endoflife_date", name=name, releases=[
                {"name": n, "label": {"14.0": "2017 'Helsinki'", "13.0": "2016"}.get(n, n),
                 "eol_date": end, "eol": over} for n, end, over in releases])
        lines = {p["key"]: (p["proposed"], p["why"])
                 for p in self.one("use-old-programs")["programs"]}
        self.assertEqual({k: lines[k] for k in ("firefox", "sql-server", "chrome", "edge")}, {
            "firefox": ("153", "supported"), "sql-server": ("2017", "supported"),
            "chrome": ("", ""), "edge": ("", "")})
        putty = next(p for p in ready_made.OLDER if p.key == "putty")
        for days, want in ((10, "0.85"), (190, "")):
            with mock.patch.object(ready_made_api.timezone, "localdate",
                                   return_value=putty.looked_up + timedelta(days=days)):
                self.assertEqual(ready_made_api.Page.proposed(
                    mock.Mock(eol=mock.Mock(enabled=False)), putty)[0], want)

    def test_on_off_and_changed(self):
        self.login(self.su)
        TagRule.objects.create(tenant=self.tenant, name="Remote control programs",
                               object_types=["device"], condition=self.has(names=["x"]))
        r = self.post(("use-remote-control", True, {"not_allowed": "critical"}),
                      ("use-games", True, {"tag_id": self.blue.pk,
                                           "options": {"programs": ["steam"]}}))
        self.assertEqual((r.status_code, r.json()), (200, {"on": 2, "off": 0}))
        rule = TagRule.objects.get(ready_made="use-remote-control")
        self.assertEqual((rule.name, rule.not_allowed.severity, rule.runs_as),
                         ("Remote control programs 2", "critical", self.su))
        auto_tags.run_rule("tagrule", str(rule.pk))
        got = self.listed()
        mine = got["use-remote-control"]["rule"]
        self.assertEqual({k: mine[k] for k in (
            "enabled", "changed", "tagged", "not_allowed", "kind")}, {
            "enabled": True, "changed": False, "tagged": 1, "not_allowed": "critical",
            "kind": "tag"})
        self.assertEqual([t["name"] for t in mine["tags"]], ["remote-control"])
        self.assertEqual([t["name"] for t in got["use-games"]["rule"]["tags"]], ["Blue"])
        self.assertEqual(self.one("use-games")["options"]["programs"], ["steam"])
        # Off: the rule stays, its tag goes.
        r = self.post(("use-remote-control", False, {}))
        self.assertEqual(r.json(), {"on": 0, "off": 1})
        rule.refresh_from_db()
        self.assertFalse(rule.enabled or rule.not_allowed.enabled)
        self.assertEqual(self.tagged(), {})
        self.assertEqual(self.post(("use-remote-control", True, {})).json(), {"on": 1, "off": 0})
        # What somebody changed stays theirs.
        games = TagRule.objects.get(ready_made="use-games")
        TagRule.objects.filter(pk=games.pk).update(condition=self.has(names=["Steam", "Half-*"]))
        TagRule.objects.filter(pk=rule.pk).update(name="No remote control")
        got = self.listed()
        self.assertEqual({got[k]["rule"]["changed"] for k in ("use-games", "use-remote-control")},
                         {True})
        self.post(("use-games", False, {}), ("use-remote-control", False, {}))
        self.post(("use-games", True, {"options": {"programs": ["lutris"]}}))
        games.refresh_from_db()
        self.assertEqual(games.condition["match"], {"names": ["Steam", "Half-*"]})

    def test_the_end_of_life_check(self):
        self.login(self.su)
        self.assertEqual(self.post(("use-os-eol", True, {})).status_code, 400)
        EolSettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        r = self.post(("use-os-eol", True, {"not_allowed": "critical"}))
        self.assertEqual((r.status_code, r.json()), (200, {"on": 1, "off": 0}), r.content)
        rule = ComplianceRule.objects.get(ready_made="use-os-eol")
        self.assertEqual((rule.check_type, rule.severity, [t.name for t in rule.fail_tags.all()]),
                         ("eol_status", "critical", ["out-of-support"]))
        got = self.listed()["use-os-eol"]
        self.assertEqual((got["hosts"], got["waits"]), (None, "platform"))
        got = got["rule"]
        self.assertEqual((got["kind"], got["changed"]), ("compliance", False))
        self.post(("use-os-eol", False, {}))
        rule.refresh_from_db()
        self.assertFalse(rule.enabled)

    def test_the_roles_are_asked_once(self):
        self.login(self.su)
        role = DeviceRole.objects.create(tenant=self.tenant, name="Rack things", slug="rt")
        foreign = DeviceRole.objects.create(tenant=self.other, name="B", slug="b")
        self.assertEqual(self.post(("use-pc-on-server", True, {
            "options": {"roles": [str(foreign.pk)]}})).status_code, 400)
        r = self.post(("use-pc-on-server", True, {"options": {"roles": [str(role.pk)]}}))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(CompliancePlace.objects.get(place="servers").chosen, [str(role.pk)])
        self.assertFalse(self.listed()["use-pc-on-server"]["rule"]["changed"])
        TagRule.objects.all().delete()
        self.assertEqual(self.listed()["use-pc-on-server"]["needs"], "")

    def test_every_one_can_be_switched_on(self):
        self.login(self.su)
        EolSettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        role = DeviceRole.objects.create(tenant=self.tenant, name="R", slug="r")
        r = self.post(*((u.key, True, {"not_allowed": "info", "options": {
            **({"roles": [str(role.pk)]} if u.place else {}),
            **({"names": ["Agent"]} if u.kind == "missing" else {}),
            **({"programs": [p.key for p in u.programs],
                "versions": {p.key: "2019" for p in u.programs}} if u.kind == "versions" else {}),
        }}) for u in ready_made.USES))
        self.assertEqual((r.status_code, r.json()), (
            200, {"on": len(ready_made.USES), "off": 0}), r.content)
        got = self.listed()
        self.assertEqual([k for k, u in got.items() if u["rule"]["changed"] or u["error"]], [])
        self.assertEqual({u["rule"]["not_allowed"] for u in got.values()}, {"info"})

    def test_all_or_none(self):
        self.login(self.su)
        tag = Tag.objects.create(tenant=self.tenant, name="gaming", slug="gaming")
        SharedCredential.objects.create(
            tenant=self.tenant, name="W", kind="ssh_password").tags.add(tag)
        r = self.post(("use-remote-control", True, {}), ("use-games", True, {}))
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("gaming can't be set by a rule", str(r.json()))
        self.assertEqual(TagRule.objects.count(), 0)
        theirs = Tag.objects.create(tenant=self.other, name="T", slug="t")
        for items in ([], [("nothing", True, {})], [("use-ai", True, {"not_allowed": "awful"})],
                      [("use-ai", True, {"tag_id": theirs.pk})], [("use-missing", True, {})]):
            self.assertEqual(self.post(*items).status_code, 400, items)

    def test_a_tag_of_all_tenants(self):
        self.login(self.su)
        shared = Tag.objects.create(name="shared", slug="shared")
        self.assertEqual(self.post(("use-ai", True, {"tag_id": shared.pk})).status_code, 200)
        rule = TagRule.objects.get(tenant=self.tenant, ready_made="use-ai")
        self.assertEqual(list(rule.steps.get().tags.all()), [shared])

    def test_who_may(self):
        rule = self.make()
        TagRule.objects.filter(pk=rule.pk).update(ready_made="use-remote-control")
        user = User.objects.create_user("v")
        UserProfile.objects.create(user=user, role="custom")
        perm = ObjectPermission.objects.create(
            name="v", actions=["view"], object_types=["tag", "device"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        got = self.listed()
        self.assertEqual({got[k]["hosts"] for k in ("use-remote-control", "use-games")}, {None})
        self.assertEqual({u["may"] for u in got.values()}, {False})
        opened = self.one("use-remote-control")
        self.assertEqual((opened["hosts"], opened["programs"][0]["hosts"]), ([], None))
        for key, on in (("use-games", True), ("use-remote-control", False)):
            self.assertEqual(self.post((key, on, {})).status_code, 403, key)
        self.assertTrue(TagRule.objects.get(pk=rule.pk).enabled)
