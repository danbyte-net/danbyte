"""Rules on the antivirus and the .NET of a Windows host (#616)."""
from __future__ import annotations

from datetime import timedelta

from discovery.models import HostAntivirus, HostOsFact

from . import installed
from .auto_tags import version_leaf
from .tests_installed import Base

READ = {"state": "read", "source": "cim", "error": ""}
REFUSED = {"state": "refused", "source": "", "error": "0x80041003"}
SERVER = {"state": "not_applicable", "source": "", "error": ""}
NET = {"framework": READ, "dotnet": READ}


class AntivirusTests(Base):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        HostOsFact.objects.all().delete()

    def pc_with(self, *rows, host=None, listed=READ, defender=READ, days=0):
        """``rows``: (name, state, age of the signatures in days)."""
        host = host or self.pc
        self.read(host, days=days, parts={"antivirus": listed, "defender": defender})
        at = self.now - timedelta(days=days)
        for name, state, age in rows:
            HostAntivirus.objects.create(
                tenant=self.tenant, device=host, name=name, state=state, seen_at=at,
                builtin="Defender" in name,
                signatures_at=None if age is None else at - timedelta(days=age))

    def ask(self, negated=False, **match):
        """The rule must hold: what fails and why, and why the rest is not checked."""
        rule = self.rule(self.has("antivirus", negated, **match))
        failing, _n = self.judge(rule)
        why = installed.why_not(self.tenant, "device", [rule.condition],
                                [self.pc.pk, self.srv.pk], self.now)
        names = {self.pc.pk: "pc", self.srv.pk: "srv"}
        return failing, {names[k]: v for k, v in why.items()}

    def test_any(self):
        self.pc_with(("Microsoft Defender Antivirus", "on", 1))
        self.pc_with(("Microsoft Defender Antivirus", "off", 200), host=self.srv)
        failing, why = self.ask()
        self.assertEqual(list(failing), ["srv"])
        self.assertIn("Microsoft Defender Antivirus, part of Windows, off", failing["srv"])
        self.assertEqual(why, {})

    def test_could_not_look_is_not_checked(self):
        self.pc_with(("Microsoft Defender Antivirus", "off", None), listed=REFUSED)
        self.pc_with(host=self.srv, listed=SERVER)
        for match in ({}, {"on": True}, {"names": ["Sophos*"]}):
            failing, why = self.ask(**match)
            self.assertEqual(failing, {}, match)
            self.assertEqual(why, {
                "pc": "The login can't read the list of antivirus programs (0x80041003)",
                "srv": "Windows Server has no list of antivirus programs"}, match)

    def test_not_known_if_it_is_on(self):
        self.pc_with(("Bitdefender", "", None))
        failing, why = self.ask(on=True)
        self.assertEqual((failing, why), ({}, {"pc": "Not known if Bitdefender is on",
                                               "srv": "Never read"}))
        # It is installed all the same.
        self.assertEqual(self.ask()[0], {})
        self.assertEqual(list(self.ask(True, names=["*bitdefender*"])[0]), ["pc"])
        self.assertEqual(self.ask(True, on=True)[0], {})

    def test_defender_is_known_without_the_list(self):
        self.pc_with(listed=SERVER)
        self.pc_with(("Microsoft Defender Antivirus", "off", 3), host=self.srv, listed=SERVER)
        self.assertEqual(self.ask(names=["*Defender*"])[0], {"pc": "No *Defender*"})
        self.assertEqual(set(self.ask(names=["*Defender*"], on=True)[0]), {"pc", "srv"})

    def test_signatures(self):
        self.pc_with(("Microsoft Defender Antivirus", "on", 9))
        self.pc_with(("ESET Security", "on", None), host=self.srv)
        failing, why = self.ask(True, signatures=7)
        self.assertEqual(list(failing), ["pc"])
        self.assertEqual(why, {
            "srv": "Not known when the signatures of ESET Security were updated"})
        self.assertEqual(self.ask(True, signatures=10)[0], {})

    def test_their_age_is_of_the_day_of_the_read(self):
        self.pc_with(("Microsoft Defender Antivirus", "on", 1), days=20)
        self.assertEqual(self.ask(True, signatures=7)[0], {})

    def test_a_read_from_before_and_linux(self):
        self.read(self.pc)
        self.read(self.srv)
        HostOsFact.objects.filter(device=self.srv).update(os_id="debian")
        self.assertEqual(self.ask(), ({}, {
            "pc": "The last read did not ask for the list of antivirus programs",
            "srv": "Only known of Windows"}))

    def test_what_the_form_offers(self):
        self.pc_with(("Microsoft Defender Antivirus", "off", 1))
        self.login(self.su)

        def offered(**kw):
            return self.client.post("/api/compliance/installed/", {
                "object_types": ["device"], "field": "antivirus", **kw}, format="json").json()

        self.assertEqual(offered(search="def"), {"results": [
            {"value": "Microsoft Defender Antivirus", "hosts": 1}]})
        self.assertEqual(offered(match={}), {"results": []})


class DotnetTests(Base):
    def setUp(self):
        self.read(self.pc, (".NET Runtime 6.0.36", "6.0.36"), (".NET Runtime 8.0.11", "8.0.11"),
                  (".NET Framework 4.8", "4.8"), parts=NET)
        self.read(self.srv, (".NET SDK 8.0.404", "8.0.404"),
                  parts={"framework": READ, "dotnet": REFUSED})

    def test_versions(self):
        failing, unknown = self.judge(self.rule(self.has(
            "dotnet", True, kind="runtime", version={"cmp": "lt", "value": "8"})))
        self.assertEqual(list(failing), ["pc"])
        self.assertTrue(failing["pc"].startswith(".NET Runtime 6.0.36, first seen"))
        self.assertEqual(unknown, 3)
        failing, _n = self.judge(self.rule(self.has(
            "dotnet", kind="runtime", version={"cmp": "gte", "value": "9"})))
        self.assertEqual(list(failing), ["pc"])
        self.assertIn("No .NET Runtime 9 or newer", failing["pc"])
        failing, _n = self.judge(self.rule(self.has(
            "dotnet", kind="framework", version={"cmp": "gte", "value": "4.8"})))
        self.assertEqual(list(failing), ["srv"])

    def test_could_not_look(self):
        node = self.has("dotnet", kind="runtime")
        got = installed.why_not(self.tenant, "device", [node], [self.srv.pk], self.now)
        self.assertEqual(got[self.srv.pk], "The login can't read .NET (0x80041003)")

    def test_a_rule_on_its_package_name(self):
        rule = self.rule(self.has(names=[".NET Runtime*"]))
        failing, _n = self.judge(rule)
        self.assertEqual(failing, {})
        got = installed.why_not(self.tenant, "device", [rule.condition], [self.srv.pk], self.now)
        self.assertEqual(got[self.srv.pk], "The last read did not get its .NET")

    def test_it_says_which(self):
        self.assertEqual(installed.SUBJECTS["dotnet"].clean({})[1], "Say what to look for.")
        self.assertEqual(installed.SUBJECTS["antivirus"].clean({}), ({}, None))
        node = self.has("dotnet", kind="sdk")
        self.assertIs(version_leaf(node), node)
