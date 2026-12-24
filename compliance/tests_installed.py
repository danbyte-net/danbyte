"""Rules on what a host has: programs, software, services, open ports (#616)."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Application,
    ApplicationGroup,
    ApplicationGroupMember,
    Cluster,
    ClusterType,
    Device,
    InstalledSoftware,
    IPAddress,
    Prefix,
    Service,
    Site,
    VirtualMachine,
)
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from discovery.models import (
    HostOsFact,
    HostPackage,
    InventoryHostResult,
    InventoryProfile,
    InventoryRun,
    ObservedService,
)

from . import installed, ready_made, windows_roles
from .engine import evaluate, evaluate_for_object, not_read_for
from .models import ComplianceRule
from .version_match import check, fits, numbers, words


class VersionTests(SimpleTestCase):
    def ask(self, version, cmp, value=None, to=None, kind=""):
        cond, problem = check({"cmp": cmp, "value": value, "to": to})
        self.assertIsNone(problem)
        return fits(version, cond, kind)

    def test_only_as_much_as_the_rule_names(self):
        for version, want in (("11", True), ("11.4", True), ("11.0.2", True), ("9", True),
                              ("12", False), ("12.0", False), ("110", False)):
            self.assertIs(self.ask(version, "lte", "11"), want, version)
        self.assertIs(self.ask("11.2.5", "lt", "11.2"), False)
        self.assertIs(self.ask("11.1.9", "lt", "11.2"), True)
        self.assertIs(self.ask("11", "is", "11.0"), True)
        self.assertIs(self.ask("11.4", "gt", "11"), False)
        self.assertIs(self.ask("12.1", "gt", "11"), True)

    def test_between_has_both_ends(self):
        for version, want in (("11.9", False), ("12", True), ("14.7", True), ("15", False)):
            self.assertIs(self.ask(version, "between", "12", "14"), want, version)
        self.assertIsNotNone(check({"cmp": "between", "value": "14", "to": "12"})[1])

    def test_linux_packages(self):
        self.assertIs(self.ask("1:17.0.2+8-1~deb12u1", "lt", "17", kind="deb"), False)
        self.assertIs(self.ask("1:11.0.20+8-1", "lt", "17", kind="deb"), True)
        self.assertIs(self.ask("3.0.2-0ubuntu1.9", "lt", "3.0.2-0ubuntu1.15", kind="deb"), True)
        self.assertIs(self.ask("8.7p1-38.el9", "gte", "8.7", kind="rpm"), True)

    def test_what_is_no_version_is_never_guessed(self):
        for version in ("2019 SP1", "R2", "", "latest", "v", "1,2"):
            for cmp in ("lte", "gte", "is", "is_not", "lt"):
                self.assertIsNone(self.ask(version, cmp, "11"), (version, cmp))
            self.assertIs(self.ask(version, "unknown"), True)
        self.assertIs(self.ask("11", "unknown"), False)
        self.assertEqual(numbers("v1.1.1w"), (1, 1, 1))

    def test_what_a_rule_may_ask(self):
        for bad in (None, {}, {"cmp": "x"}, {"cmp": "lt"}, {"cmp": "lt", "value": "new"},
                    {"cmp": "lt", "value": "1" * 80}, {"cmp": "lt", "value": True}):
            self.assertIsNotNone(check(bad)[1], bad)
        self.assertEqual([words(check(c)[0]) for c in (
            {"cmp": "lte", "value": 11}, {"cmp": "lt", "value": "8"},
            {"cmp": "between", "value": "12", "to": "14"})],
            ["11 or older", "older than 8", "between 12 and 14"])

#: Every Windows Server has it.
ENGLISH = (481, "File and Storage Services")


class Base(APITestCase):
    URL = "/api/compliance-rules/"

    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="A", slug="a")
        cls.other = Tenant.objects.create(org=org, name="B", slug="b")
        cls.hq = Site.objects.create(tenant=cls.tenant, name="HQ")
        cls.far = Site.objects.create(tenant=cls.tenant, name="Far")
        cls.su = User.objects.create_superuser("root", password="x")
        cls.now = timezone.now()
        cls.pc, cls.srv, cls.never, cls.old = (
            Device.objects.create(tenant=cls.tenant, name=n, site=cls.hq)
            for n in ("pc", "srv", "never", "old"))
        cls.read(cls.pc, ("TeamViewer", "15.62.4"), ("IGSS", "11.4"), ("Chrome", "144"))
        cls.read(cls.srv, ("Microsoft Defender", "4.18"), ("IGSS", "R2"))
        cls.read(cls.old, ("TeamViewer Host", "9"), days=60)

    @classmethod
    def read(cls, host, *programs, days=0, parts=None, tenant=None, publisher="ACME GmbH"):
        at = cls.now - timedelta(days=days)
        where = {"device" if isinstance(host, Device) else "virtual_machine": host}
        tenant = tenant or cls.tenant
        HostOsFact.objects.update_or_create(**where, defaults={
            "tenant": tenant, "os_id": "windows", "collected_at": at,
            "windows_parts": parts or {}})
        for name, version in programs:
            HostPackage.objects.create(
                tenant=tenant, **where, purl_type="generic", namespace="windows", name=name,
                version=version, publisher=publisher, match_name=name, match_version=version,
                first_seen=at, last_seen=at)

    def server(self, host, *roles, state="read", days=0):
        """``roles``: ``(number, name)``, or a name alone for a read from before."""
        self.read(host, days=days, parts={"features": {"state": state}} if state else {})
        ids = [r[0] for r in roles if isinstance(r, tuple)]
        HostOsFact.objects.filter(device=host).update(
            features=[r[1] if isinstance(r, tuple) else r for r in roles],
            feature_ids=ids if state == "read" and len(ids) == len(roles) else None)

    @staticmethod
    def has(field="package", negated=False, **match):
        return {"kind": "has", "field": field, "negated": negated, "match": match}

    def rule(self, *terms, op="and", **kw):
        condition = terms[0] if len(terms) == 1 else {
            "kind": "group", "op": op, "terms": list(terms)}
        kw.setdefault("object_types", ["device"])
        return ComplianceRule(tenant=self.tenant, name="r", check_type="expression",
                              object_type=kw["object_types"][0], condition=condition, **kw)

    def judge(self, rule):
        """``(failing names with why, how many are not checked)``."""
        got = evaluate(self.tenant, rules=[rule], triage={})
        self.assertIsNone(got["rules"][0]["error"])
        return ({v["object_repr"]: v["detail"] for v in got["violations"]},
                got["rules"][0]["unknown"])

    def login(self, user):
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()


class PackageTests(Base):
    def test_a_program_that_is_not_allowed(self):
        failing, unknown = self.judge(self.rule(self.has(negated=True, names=["teamviewer*"])))
        day = timezone.localtime(self.now).date().isoformat()
        self.assertEqual(failing, {"pc": f"TeamViewer 15.62.4, first seen {day}"})
        # Never read, and read two months ago: nobody knows.
        self.assertEqual(unknown, 2)

    def test_one_that_must_be_there(self):
        rule = self.rule(self.has(names=["*Defender*", "Sophos*"]))
        failing, unknown = self.judge(rule)
        self.assertEqual((failing, unknown), ({"pc": "No *Defender* or Sophos*"}, 2))

    def test_name_and_version_are_of_one_program(self):
        """Chrome is 144; that does not make IGSS new."""
        self.assertEqual(self.judge(self.rule(self.has(
            names=["IGSS"], version={"cmp": "gt", "value": "100"}, negated=True)))[0], {})
        failing, unknown = self.judge(self.rule(self.has(
            names=["IGSS"], version={"cmp": "lte", "value": "11"}, negated=True)))
        self.assertEqual(list(failing), ["pc"])
        # "R2" can't be compared, so srv is not judged; neither are the two others.
        self.assertEqual(unknown, 3)

    def test_unknown_goes_through_the_groups(self):
        no_tv = self.has(negated=True, names=["TeamViewer*"])
        named = {"kind": "cmp", "field": "name", "cmp": "=", "value": "never"}
        failing, unknown = self.judge(self.rule(no_tv, named))
        # The name alone fails srv and old; never may or may not have it.
        self.assertEqual((sorted(failing), unknown), (["old", "pc", "srv"], 1))
        failing, unknown = self.judge(self.rule(no_tv, named, op="or"))
        self.assertEqual((sorted(failing), unknown), (["pc"], 1))

    def test_the_scope_may_ask_too(self):
        rule = self.rule({"kind": "empty", "field": "serial_number", "negated": True},
                         scope=self.has(names=["IGSS"]))
        failing, unknown = self.judge(rule)
        self.assertEqual((sorted(failing), unknown), (["pc", "srv"], 2))

    def test_an_account_that_may_not_read_everything(self):
        refused = {"programs": {"state": "refused", "source": "registry", "error": ""}}
        self.read(self.srv, parts=refused)
        self.read(self.pc, parts=refused)
        failing, unknown = self.judge(self.rule(self.has(negated=True, names=["TeamViewer"])))
        # What was found is there; what was not may be.
        self.assertEqual((list(failing), unknown), (["pc"], 3))

    def test_a_profile_that_runs_seldom(self):
        """Every 90 days: its reads count until the second turn is missed."""
        rule = self.rule(self.has(negated=True, names=["TeamViewer*"]))
        profile = InventoryProfile.objects.create(
            tenant=self.tenant, name="quarter", interval_hours=90 * 24)
        run = InventoryRun.objects.create(tenant=self.tenant, profile=profile)
        HostOsFact.objects.filter(device=self.old).update(run=run)
        failing, unknown = self.judge(rule)
        self.assertEqual((sorted(failing), unknown), (["old", "pc"], 1))
        HostOsFact.objects.filter(device=self.old).update(
            collected_at=self.now - timedelta(days=181))
        self.assertEqual((sorted(self.judge(rule)[0]), self.judge(rule)[1]), (["pc"], 2))

    def test_why_a_host_is_not_checked(self):
        self.read(self.srv, parts={"programs": {"state": "refused"}})
        version = [self.has(names=["IGSS"], version={"cmp": "lt", "value": "11"})]
        hosts = [self.pc.pk, self.srv.pk, self.never.pk, self.old.pk]
        self.assertEqual(installed.why_not(self.tenant, "device", version, hosts), {
            self.srv.pk: "The version can't be compared: IGSS R2",
            self.never.pk: "Never read", self.old.pk: "Last read 60 days ago"})
        self.assertEqual(installed.why_not(
            self.tenant, "device", [self.has(names=["Nothing"])], [self.srv.pk]),
            {self.srv.pk: "The login can't read all programs"})

    def test_publisher_and_new_ones(self):
        self.assertEqual(sorted(self.judge(self.rule(self.has(
            negated=True, publisher="acme")))[0]), ["pc", "srv"])
        HostPackage.objects.filter(name="IGSS").update(
            first_seen=self.now - timedelta(days=20))
        self.assertEqual(self.judge(self.rule(self.has(
            negated=True, names=["IGSS"], seen_within=7)))[0], {})

    def test_removed_and_other_tenants(self):
        HostPackage.objects.filter(name="TeamViewer").update(removed_at=self.now)
        theirs = Device.objects.create(tenant=self.other, name="theirs")
        self.read(theirs, ("TeamViewer", "1"), tenant=self.other)
        self.assertEqual(self.judge(self.rule(self.has(
            negated=True, names=["TeamViewer*"])))[0], {})

    def test_patterns(self):
        def names(*patterns):
            return sorted(HostPackage.objects.filter(
                installed.name_q("name", patterns)).values_list("name", flat=True))

        self.assertEqual(names("team*"), ["TeamViewer", "TeamViewer Host"])
        self.assertEqual(names("*HOST"), ["TeamViewer Host"])
        self.assertEqual(names("*view*"), ["TeamViewer", "TeamViewer Host"])
        self.assertEqual(names("t*r h*t"), ["TeamViewer Host"])
        self.assertEqual(names("igss", "chrom_"), ["IGSS", "IGSS"])
        self.assertEqual(names("Team.iewer", "100%"), [])

    def test_vms_and_one_object(self):
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="c",
            type=ClusterType.objects.create(tenant=self.tenant, name="t", slug="t"))
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="vm", cluster=cluster)
        self.read(vm, ("TeamViewer", "1"))
        rule = self.rule(self.has(negated=True, names=["TeamViewer*"]),
                         object_types=["device", "virtualmachine"])
        self.assertEqual(sorted(self.judge(rule)[0]), ["pc", "vm"])
        rule.save()
        self.assertEqual(evaluate_for_object(self.tenant, "virtualmachine", vm), [rule])
        self.assertEqual(evaluate_for_object(self.tenant, "device", self.srv), [])
        self.assertEqual(not_read_for(self.tenant, "device", self.never), [rule])
        self.assertEqual(not_read_for(self.tenant, "device", self.srv), [])


class OtherSubjectTests(Base):
    def test_software(self):
        scada = Application.objects.create(tenant=self.tenant, name="IGSS", slug="igss")
        group = ApplicationGroup.objects.create(tenant=self.tenant, name="SCADA", slug="scada")
        ApplicationGroupMember.objects.create(tenant=self.tenant, group=group, application=scada)
        InstalledSoftware.objects.create(tenant=self.tenant, application=scada, device=self.never,
                                         version="12", observed_version="10.2")
        for match in ({"names": ["igss"]}, {"applications": [str(scada.pk)]},
                      {"groups": [str(group.pk)]},
                      {"names": ["IGSS"], "version": {"cmp": "lt", "value": "11"}}):
            failing, unknown = self.judge(self.rule(self.has("software", True, **match)))
            self.assertEqual((failing, unknown), ({"never": "IGSS 10.2"}, 1), match)

    def scan(self, *hosts, ports=(), status="ok", days=0):
        profile = InventoryProfile.objects.create(
            tenant=self.tenant, name=f"p{InventoryProfile.objects.count()}", kind="service_scan",
            ports=list(ports))
        run = InventoryRun.objects.create(tenant=self.tenant, profile=profile,
                                          kind="service_scan")
        for h in hosts:
            InventoryHostResult.objects.create(
                tenant=self.tenant, run=run, device=h, status=status,
                finished_at=self.now - timedelta(days=days))

    def test_an_open_port(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="10.0.0.1")
        ObservedService.objects.create(
            tenant=self.tenant, ip_address=ip, device=self.pc, address="10.0.0.1", port=23,
            service_name="telnet", first_seen=self.now, last_seen=self.now)
        self.scan(self.pc, self.srv, ports=[22, 23])
        self.scan(self.never, ports=[80])          # did not look at 23
        self.scan(self.old, ports=[23], days=40)   # too long ago
        rule = self.rule(self.has("port", True, ports=[23]))
        failing, unknown = self.judge(rule)
        self.assertEqual(list(failing), ["pc"])
        self.assertTrue(failing["pc"].startswith("23/tcp telnet, first seen "))
        self.assertEqual(unknown, 2)
        self.assertEqual(installed.why_not(self.tenant, "device", [rule.condition], [
            self.never.pk, self.old.pk, self.srv.pk]), {
            self.never.pk: "No discovery profile scans port 23",
            self.old.pk: "Last scanned 40 days ago"})
        new = self.rule(self.has("port", True, ports=[23], accepted=False))
        self.assertEqual(list(self.judge(new)[0]), ["pc"])
        Service.objects.create(tenant=self.tenant, name="Telnet", protocol="tcp", ports=[22, 23],
                               device=self.pc)
        self.assertEqual(self.judge(new)[0], {})

    def test_a_profile_that_also_reads_software(self):
        """Only its runs over the ports looked at them."""
        self.scan(self.srv, ports=[23])
        InventoryProfile.objects.update(kind="inventory", also_kind="service_scan")
        profile = InventoryProfile.objects.get()
        run = InventoryRun.objects.create(tenant=self.tenant, profile=profile, kind="inventory")
        InventoryHostResult.objects.create(tenant=self.tenant, run=run, device=self.never,
                                           status="ok", finished_at=self.now)
        rule = self.rule(self.has("port", True, ports=[23]))
        self.assertEqual(installed.why_not(self.tenant, "device", [rule.condition],
                                           [self.never.pk]), {self.never.pk: "Never scanned"})
        self.assertEqual(self.judge(rule), ({}, 3))

    def why(self, node, *hosts):
        got = installed.why_not(self.tenant, "device", [node], [h.pk for h in hosts])
        return {h.name: got[h.pk] for h in hosts if h.pk in got}

    def test_a_windows_role(self):
        self.server(self.pc, state="not_applicable")
        self.server(self.srv, ENGLISH, (2, "Web Server (IIS)"), (140, "Web Server"))
        danish, none, refused, failed, linux, early = (
            Device.objects.create(tenant=self.tenant, name=n, site=self.hq)
            for n in ("danish", "none", "refused", "failed", "linux", "early"))
        self.server(danish, (13, "DNS-server"), (481, "Fil- og lagertjenester"),
                    (2, "Webserver (IIS)"), (2222, "Noget nyt"))
        self.server(none)
        self.server(refused, state="refused")
        self.server(failed, state="failed")
        # Its names would do, but nobody can tell which roles they are.
        self.server(early, "File and Storage Services", "Web Server (IIS)")
        self.read(linux)
        HostOsFact.objects.filter(device=linux).update(os_id="debian")
        iis = self.has("windows_role", True, names=["web server (iis)"])
        # The role in the language of the host.
        self.assertEqual(self.judge(self.rule(iis)), (
            {"srv": "Web Server (IIS)", "danish": "Webserver (IIS)"}, 5))
        # A PC and a Linux host have no Windows roles.
        self.assertEqual(self.judge(self.rule({**iis, "negated": False}))[0],
                         {n: "No web server (iis)" for n in ("pc", "linux", "none")})
        self.assertEqual(self.why(iis, danish, refused, failed, early, self.never, self.old), {
            "refused": "The login can't read the roles", "failed": "Could not read the roles",
            "early": "The last read didn't get the numbers of the roles",
            "never": "Never read", "old": "Last read 60 days ago"})
        hyper_v = self.has("windows_role", names=["Hyper-V"])
        self.assertIn("danish", self.judge(self.rule(hyper_v))[0])
        # Without a number: by the name on the host, and "no" only in English.
        new = self.has("windows_role", True, names=["Noget nyt"])
        self.assertEqual(list(self.judge(self.rule(new))[0]), ["danish"])
        other = self.has("windows_role", names=["Something New"])
        self.assertNotIn("danish", self.judge(self.rule(other))[0])
        self.assertIn("srv", self.judge(self.rule(other))[0])
        self.assertEqual(self.why(other, danish, self.srv), {
            "danish": "Its Windows is not in English, and Danbyte only knows this role by name"})
        # A pattern: by number, and by name for what the table doesn't have.
        for name, want in (("web*", {"srv", "danish", "early"}), ("noget*", {"danish"}),
                           ("*DNS*", {"danish"})):
            self.assertEqual(set(self.judge(self.rule(
                self.has("windows_role", True, names=[name])))[0]), want, name)

    def test_the_numbers_of_roles(self):
        self.assertEqual(windows_roles.numbers("dns server"), {13})
        self.assertEqual(windows_roles.numbers("Windows Server Update Services"), {21, 404})
        self.assertEqual(windows_roles.numbers("DNS-server"), set())
        self.assertLessEqual({130, 134}, windows_roles.numbers("Remote Desktop*"))
        for use in ready_made.USES:
            for p in (q for line in use.programs for q in line.all()):
                for role in p.roles:
                    self.assertTrue(windows_roles.numbers(role), role)

    def test_open_ports_only_where_the_roles_were_not_read(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        for n, (host, ports) in enumerate((
                (self.pc, (88, 389, 445)), (self.never, (88, 389, 445)), (self.old, (88, 445)))):
            ip = IPAddress.objects.create(
                tenant=self.tenant, prefix=prefix, ip_address=f"10.0.0.{n + 1}")
            for port in ports:
                ObservedService.objects.create(
                    tenant=self.tenant, ip_address=ip, device=host, address=ip.ip_address,
                    port=port, first_seen=self.now, last_seen=self.now)
        self.server(self.pc, ENGLISH)
        self.server(self.srv, (481, "Fil- og lagertjenester"),
                    (10, "Active Directory-domænetjenester"))
        self.scan(self.pc, self.never, self.old, ports=[88, 389, 445])
        dc = self.has("windows_role", True, names=["Active Directory Domain Services"],
                      else_ports=[88, 389, 445])
        self.assertEqual(self.judge(self.rule(dc)), (
            {"srv": "Active Directory-domænetjenester",
             "never": "Ports 88, 389, 445 are open"}, 0))
        self.assertIsNotNone(installed.SUBJECTS["windows_role"].clean({"else_ports": [88]})[1])

    def test_the_last_update(self):
        day = timezone.localdate()
        for host, ago, read in ((self.pc, 90, 1), (self.srv, 5, 1), (self.old, 90, 40)):
            HostOsFact.objects.filter(device=host).update(
                last_updated_on=day - timedelta(days=ago),
                updates_read_at=self.now - timedelta(days=read))
        node = self.has("last_update", True, days=60)
        self.assertEqual(self.judge(self.rule(node)), (
            {"pc": f"Last updated {day - timedelta(days=90)}"}, 2))
        self.assertEqual(self.why(node, self.never, self.old, self.srv), {
            "never": "Its updates were never read",
            "old": "Its updates were last read 40 days ago"})
        self.assertEqual(list(self.judge(self.rule(
            self.has("last_update", True, days=90)))[0]), [])
        for bad in ({}, {"days": 0}, {"names": ["x"]}):
            self.assertIsNotNone(installed.SUBJECTS["last_update"].clean(bad)[1], bad)

    def test_a_service(self):
        Service.objects.create(tenant=self.tenant, name="SQL", protocol="tcp", ports=[1433],
                               device=self.pc, monitored=False)
        self.scan(self.srv)
        for match in ({"names": ["sql*"]}, {"ports": [1433]},
                      {"ports": ["1433"], "protocol": "tcp", "monitored": False}):
            node, problem = installed.SUBJECTS["service"].clean(match)
            self.assertIsNone(problem)
            failing, unknown = self.judge(self.rule(self.has("service", True, **node)))
            self.assertEqual((failing, unknown), ({"pc": "SQL (tcp/1433)"}, 2))


class ApiTests(Base):
    def body(self, *terms, **kw):
        r = self.rule(*terms)
        return {"name": "No TeamViewer", "object_types": ["device"], "check_type": "expression",
                "condition": r.condition, **kw}

    def test_make_preview_and_read_one(self):
        self.login(self.su)
        body = self.body(self.has(negated=True, names=["TeamViewer*"]))
        r = self.client.post(f"{self.URL}preview/", body, format="json").json()
        row = r["by_type"]["device"]
        self.assertEqual((row["in_scope"], row["failing"], row["unknown"]), (4, 1, 2))
        self.assertIn("15.62.4", row["sample"][0]["detail"])
        pk = self.client.post(self.URL, body, format="json").json()["id"]
        got = {s: self.client.get(f"{self.URL}{pk}/results/", {"state": s}).json()
               for s in ("failed", "unknown", "passed")}
        self.assertEqual({s: [o["object_repr"] for o in g["results"]] for s, g in got.items()},
                         {"failed": ["pc"], "unknown": ["never", "old"], "passed": ["srv"]})
        self.assertEqual(got["failed"]["counts"], {"failed": 1, "unknown": 2, "passed": 1})
        self.assertEqual(got["failed"]["results"][0]["link"],
                         f"/devices/{self.pc.pk}?tab=packages")
        self.assertEqual([o["detail"] for o in got["unknown"]["results"]],
                         ["Never read", "Last read 60 days ago"])
        status = self.client.get(f"/api/compliance/devices/{self.never.pk}/")
        if status.status_code == 200:
            self.assertEqual([u["rule_name"] for u in status.json()["unknown"]],
                             ["No TeamViewer"])

    def test_what_is_refused(self):
        self.login(self.su)
        foreign = Application.objects.create(tenant=self.other, name="X", slug="x")
        for node in (self.has(), self.has(names=["*"]), self.has(names=[" * * "]),
                     self.has(names=["a"] * 0, version={"cmp": "lt", "value": "3"}),
                     self.has(names=["x"], version={"cmp": "lt", "value": "new"}),
                     self.has(names=["x"], nothing=1), self.has(seen_within=3),
                     self.has("port", ports=[0]), self.has("port", ports=["a"]),
                     self.has("software", applications=[str(foreign.pk)]),
                     self.has("software", applications=["x"]),
                     {"kind": "has", "field": "name", "match": {}},
                     {"kind": "has", "field": "package"},
                     {"kind": "cmp", "field": "package", "cmp": "=", "value": "x"}):
            r = self.client.post(self.URL, self.body(node), format="json")
            self.assertEqual((r.status_code, list(r.json())), (400, ["condition"]), (node, r.json()))
        r = self.client.post(self.URL, self.body(
            self.has(names=["x"]), object_types=["site"]), format="json")
        self.assertEqual(r.status_code, 400)

    def test_what_one_may_not_see_is_not_told(self):
        """Neither by the result, nor by trying rules until one matches."""
        rule = self.rule(self.has(negated=True, names=["TeamViewer*"]))
        rule.save()
        user = User.objects.create_user("aud")
        UserProfile.objects.create(user=user, role="custom")
        perm = ObjectPermission.objects.create(
            name="g", object_types=["compliancerule", "device"],
            actions=["view", "add", "change"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        r = self.client.get(f"{self.URL}{rule.pk}/results/").json()
        self.assertEqual([(o["object_repr"], o["detail"]) for o in r["results"]], [("pc", "")])
        r = self.client.get(f"{self.URL}{rule.pk}/results/", {"state": "unknown"}).json()
        self.assertEqual({o["detail"] for o in r["results"]}, {""})
        got = self.client.get("/api/compliance/evaluate/").json()["violations"]
        self.assertEqual([v["detail"] for v in got], [""])
        r = self.client.post(f"{self.URL}preview/", self.body(self.has(names=["x"])),
                             format="json")
        self.assertIn("can't view", str(r.json()))
        keys = {f["key"] for f in self.client.get(
            "/api/compliance/fields/?object_types=device").json()["fields"]}
        # What is part of the host itself is there for who sees the host.
        self.assertEqual(keys & set(installed.SUBJECTS), {"windows_role", "last_update"})
        r = self.client.post("/api/compliance/installed/", {
            "object_types": ["device"], "field": "package", "match": {"names": ["*igss*"]}},
            format="json")
        self.assertEqual(r.json(), {"results": []})
        perm.object_types += ["installedsoftware"]
        perm.save()
        r = self.client.get(f"{self.URL}{rule.pk}/results/").json()
        self.assertIn("15.62.4", r["results"][0]["detail"])

    def test_what_the_form_offers(self):
        self.login(self.su)
        r = self.client.post("/api/compliance/installed/", {
            "object_types": ["device", "virtualmachine"], "field": "package",
            "match": {"names": ["IGSS"], "version": {"cmp": "lt", "value": "x"}}}, format="json")
        self.assertEqual(r.json()["results"], [{"value": "11.4", "hosts": 1},
                                               {"value": "R2", "hosts": 1}])
        r = self.client.post("/api/compliance/installed/", {
            "object_types": ["device"], "field": "package", "search": "ig"}, format="json")
        self.assertEqual(r.json()["results"], [{"value": "IGSS", "hosts": 2}])
        self.server(self.srv, ENGLISH, (2, "Webserver (IIS)"))
        for body, want in (
                ({"field": "windows_role", "search": "web"},
                 [{"value": "Web Server (IIS)", "hosts": 1}]),
                ({"field": "windows_role", "search": "webserver"},
                 [{"value": "Web Server (IIS)", "hosts": 1}]),
                ({"field": "windows_role", "match": {"names": ["x"]}}, []),
                ({"field": "last_update", "search": "x"}, [])):
            r = self.client.post("/api/compliance/installed/", {
                "object_types": ["device"], **body}, format="json")
            self.assertEqual(r.json()["results"], want, body)
