"""Naming the parts of a problem: who may, what is kept, and that a name never
reaches somebody who may not view the object."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from django.conf import settings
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
    Platform,
)
from audit.models import ChangeLogEntry
from auth_api.object_types import CAPABILITY_VERBS, is_registered
from core.models import Notification, TenantSettings
from monitoring.models import Alert

from .models import Problem, ProblemEvent, ProblemPart
from .parts import HIDDEN, PARTS
from .tests_base import Base, P

EVERYTHING = ["device", "interface", "platform", "installedsoftware", "application", "module",
              "ipaddress", "vrf", "cable", "circuit", "moduletype", "devicetype"]


class PartsBase(Base):
    """A problem on srv1. Bo is on the team and may view nothing; Tess is on the
    team and views what is in the south."""

    def setUp(self):
        super().setUp()
        self.os = Platform.objects.create(tenant=self.tenant, name="IOS XE", slug="iosxe")
        self.dev.platform, self.dev.software_version = self.os, "17.9.4"
        self.dev.save()
        self.eth = Interface.objects.create(device=self.dev, name="Eth1/1")
        self.far = self.device("far-secret", site=self.north)
        self.far_eth = Interface.objects.create(device=self.far, name="Gi1/0/24")
        self.bo_user = self.on_team("bo", self.bo, ())
        self.tess = self.on_team("tess", self.anna, EVERYTHING, sites=[self.south])
        self.report(self.uma)
        self.problem = self.the_problem()
        mail.outbox.clear()

    def on_team(self, name, contact, types, sites=()):
        types = list(types)
        u = self.person(name, *((types[n:n + 4], ["view"], list(sites))
                                for n in range(0, len(types), 4)))
        u.email = f"{name}@example.com"
        u.save()
        contact.user = u
        contact.save()
        return u

    SECRETS = ("far-secret", "Gi1/0/24")

    def leaks(self, data):
        said = data if isinstance(data, str) else json.dumps(data, default=str)
        self.assertEqual([s for s in self.SECRETS if s in said], [], said[:3000])

    def act(self, name, want=200, user=None, **data):
        self.login(user or self.admin)
        return self.do(f"{P}{self.problem.pk}/{name}/", want, **data)

    def suspect(self, obj, want=200, user=None):
        return self.act("suspect", want, user, object_type=obj._meta.model_name,
                        object_id=str(obj.pk))

    def note(self, *said, want=200, user=None):
        """``said``: words, and the objects between them."""
        return self.act("note", want, user, text=" ".join(
            s if isinstance(s, str) else f"#[{s._meta.model_name}:{s.pk}]" for s in said))

    def read(self, user=None):
        self.login(user or self.admin)
        return self.get(f"{P}{self.problem.pk}/")

    def cable(self, a, b):
        cable = Cable.objects.create(tenant=self.tenant, label="C-7")
        CableTermination.objects.create(cable=cable, end="A", interface=a)
        CableTermination.objects.create(cable=cable, end="B", interface=b)
        return cable


class KindTests(PartsBase):
    ROUTES = Path(settings.BASE_DIR) / "frontend/src/routes"

    def test_each_kind_has_a_page_a_right_and_a_tenant(self):
        tabs = {slug: (self.ROUTES / f"{page}.$id.tsx").read_text() for slug, page in (
            ("device", "devices"), ("virtualmachine", "virtual-machines"))}
        for slug, kind in PARTS.items():
            with self.subTest(slug):
                self.assertTrue(is_registered(slug))
                self.assertEqual(kind.seen(self.uma, self.other).count(), 0)
                self.assertEqual(kind.of_tenant(self.tenant).model, kind.model)
                if kind.page.startswith("/"):
                    page = kind.page.split("/")[1]
                    self.assertTrue((self.ROUTES / f"{page}.$id.tsx").exists(), page)
                    continue
                self.assertTrue(kind.host)
                for name in kind.page.partition("?")[2].split("&"):
                    value = name.partition("=")[2]
                    host = "virtualmachine" if kind.host == ("vm",) else "device"
                    self.assertIn(f'value: "{value}"', tabs[host])

    def test_no_people_secrets_or_settings(self):
        for slug in ("user", "group", "objectpermission", "contact", "devicecredential",
                     "sharedcredential", "snmpprofile", "routingkeychain", "ipsecprofile",
                     "rpkicache", "sitesettings", "tenant", "webhook", "problem"):
            self.assertNotIn(slug, PARTS)
            self.act("suspect", 404, object_type=slug, object_id=str(self.dev.pk))
        # What can be named has at most a password beside it, never as its name.
        self.assertEqual({s for s in PARTS if "reveal" in CAPABILITY_VERBS.get(s, ())},
                         {"wirelesslan", "fhrpgroup"})


class SuspectTests(PartsBase):
    def test_suspect_and_not(self):
        self.cable(self.eth, self.far_eth)
        got = self.suspect(self.eth)
        [part] = got["suspected"]["parts"]
        view = got["parts"][part["id"]]
        self.assertEqual((view["name"], view["where"], view["connected"], view["url"]),
                         ("Eth1/1", "", "far-secret Gi1/0/24", f"/interfaces/{self.eth.pk}"))
        self.suspect(self.eth)  # twice is once
        got = self.act("not-suspected", part=part["id"])
        self.assertEqual(got["suspected"], {"parts": [], "hidden": 0})
        self.assertEqual([(e["kind"], e["text"], e["team_only"]) for e in got["events"][-2:]], [
            ("suspected", "Eth1/1", True), ("not_suspected", "Eth1/1", True)])
        self.problem.refresh_from_db()
        self.assertEqual(self.problem.status, Problem.NEW)  # nobody took it by that

    def test_one_on_another_device_says_which(self):
        got = self.suspect(self.far_eth)
        self.assertEqual(got["events"][-1]["text"], "far-secret Gi1/0/24")

    def test_who_may(self):
        foreign = self.device("alien", tenant=self.other)
        port = Interface.objects.create(device=foreign, name="x")
        self.suspect(port, 404)
        self.suspect(foreign, 404)
        self.suspect(self.eth, 404, self.bo_user)  # the team gives no right on parts
        self.suspect(self.eth, 200, self.tess)
        self.suspect(self.far_eth, 404, self.tess)  # another site
        self.suspect(self.eth, 404, self.uma)  # a reporter
        self.act("suspect", 400, object_type="interface", object_id="nonsense")
        reader = self.user("reader", types=["problem", "device", "interface"])
        self.suspect(self.eth, 404, reader)
        self.assertEqual(ProblemPart.objects.count(), 1)

    def test_the_catalog_of_another_site(self):
        """With separated sites also a platform belongs to a site."""
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        north = Platform.objects.create(
            tenant=self.tenant, name="north-os", slug="north-os", owning_site=self.north)
        self.suspect(north, 404, self.tess)
        self.suspect(north)
        self.note("Is", north)
        got = self.read(self.tess)
        self.assertEqual((got["suspected"]["hidden"], got["events"][-1]["text"]),
                         (1, f"Is {HIDDEN}"))
        self.assertNotIn("north-os", json.dumps(got, default=str))

    def test_not_suspected_only_of_one_you_see(self):
        got = self.suspect(self.eth)
        part = got["suspected"]["parts"][0]["id"]
        self.act("not-suspected", 404, self.bo_user, part=part)
        self.assertTrue(ProblemPart.objects.get().suspected)

    def test_solve_says_what_was_at_fault(self):
        a = self.suspect(self.eth)["suspected"]["parts"][0]["id"]
        got = self.suspect(self.os)
        b = next(p["id"] for p in got["suspected"]["parts"] if p["id"] != a)
        self.note("Not", self.dev)
        got = self.act("solve", text="Dead optic", at_fault=[a])
        self.assertEqual({p["id"]: p["at_fault"] for p in got["suspected"]["parts"]},
                         {a: True, b: False})
        self.assertEqual([e["kind"] for e in got["events"][-2:]], ["at_fault", "solved"])
        self.act("at-fault", at_fault=[a, b])
        got = self.act("at-fault", at_fault=[b])
        self.assertEqual({p["id"]: p["at_fault"] for p in got["suspected"]["parts"]},
                         {a: False, b: True})
        got = self.act("reopen")
        self.assertEqual({p["at_fault"] for p in got["suspected"]["parts"]}, {False})
        self.act("at-fault", 400, at_fault=[a])

    def test_what_you_may_not_see_stays_at_fault(self):
        self.suspect(self.far_eth)
        self.suspect(self.eth)
        far = ProblemPart.objects.get(object_id=self.far_eth.pk)
        self.act("solve", at_fault=[str(far.pk)])
        self.act("at-fault", 400, self.tess, at_fault=[str(far.pk)])
        got = self.act("at-fault", user=self.tess, at_fault=[])
        self.assertEqual(got["suspected"]["hidden"], 1)
        far.refresh_from_db()
        self.assertTrue(far.at_fault)

    def test_a_merge_keeps_what_was_suspected(self):
        self.suspect(self.eth)
        first = self.problem
        self.report(self.uma, self.device("srv2"))
        into = Problem.objects.exclude(pk=first.pk).get()
        self.act("merge", into=str(into.pk))
        self.assertTrue(into.parts.get().suspected)
        self.suspect(self.os, 400)

    def test_the_page_costs_the_same_with_more_parts(self):
        def cost():
            self.login(self.tess)
            with CaptureQueriesContext(connection) as seen:
                self.get(f"{P}{self.problem.pk}/")
            return len(seen)
        self.suspect(self.eth)
        self.read(self.tess)
        few = cost()
        for n in range(10):
            self.suspect(Interface.objects.create(device=self.dev, name=f"Eth4/{n}"))
        self.assertEqual(cost(), few)


class NoteTests(PartsBase):
    def test_a_note_mentions_and_doesnt_suspect(self):
        got = self.note("Swapped the optic in", self.eth, "and #12 is next")
        e = got["events"][-1]
        part = next(iter(got["parts"]))
        self.assertEqual(e["text"], "Swapped the optic in Eth1/1 and #12 is next")
        self.assertEqual(e["pieces"], [
            "Swapped the optic in ", {"part": part}, " and #12 is next"])
        self.assertEqual(got["suspected"], {"parts": [], "hidden": 0})
        plain = self.note("Only #12")["events"][-1]
        self.assertEqual(plain["text"], "Only #12")
        self.assertNotIn("pieces", plain)

    def test_you_cant_name_what_you_cant_view(self):
        for user, obj in ((self.bo_user, self.eth), (self.tess, self.far_eth)):
            self.note("Look at", obj, want=400, user=user)
        self.assertFalse(ProblemPart.objects.exists())
        self.assertFalse(ProblemEvent.objects.filter(kind="note").exists())

    def test_the_id_of_a_row_from_elsewhere_stays_text(self):
        typed = "#[11111111-1111-4111-8111-111111111111]"
        self.assertEqual(self.note(typed)["events"][-1]["text"], typed)

    def test_version_and_name_as_they_were(self):
        self.note("Bug in", self.os)
        self.dev.software_version = "17.12.1"
        self.dev.save()
        Platform.objects.filter(pk=self.os.pk).update(name="Cisco IOS XE")
        self.suspect(self.os)
        got = self.read()
        self.assertEqual([e["text"] for e in got["events"][-2:]],
                         ["Bug in IOS XE 17.9.4", "Cisco IOS XE 17.12.1"])
        old = next(p for p in got["parts"].values() if p["version"] == "17.9.4")
        self.assertEqual((old["now"], old["deleted"]), ("Cisco IOS XE 17.12.1", False))

    def test_deleted_objects_still_read(self):
        app = self.app("nginx")
        soft = InstalledSoftware.objects.create(
            tenant=self.tenant, application=app, device=self.dev, version="1.24")
        self.note("Removed", soft, "from", self.eth, "beside", self.far_eth)
        soft.delete()
        self.dev.delete()
        self.far.delete()
        got = self.read()
        self.assertEqual(got["events"][-1]["text"],
                         "Removed nginx 1.24 from Eth1/1 beside far-secret Gi1/0/24")
        self.assertEqual({(p["deleted"], p["url"]) for p in got["parts"].values()}, {(True, None)})
        # Who may view interfaces in the south still reads the one that was there.
        self.assertEqual(self.read(self.tess)["events"][-1]["text"],
                         f"Removed nginx 1.24 from Eth1/1 beside {HIDDEN}")
        self.assertEqual(self.read(self.bo_user)["events"][-1]["text"],
                         f"Removed {HIDDEN} from {HIDDEN} beside {HIDDEN}")

    def test_one_that_moved_to_another_tenant_is_hidden(self):
        self.note("See", self.far)
        type(self.far).objects.filter(pk=self.far.pk).update(tenant=self.other, site=None)
        self.assertEqual(self.read()["events"][-1]["text"], f"See {HIDDEN}")


class HiddenTests(PartsBase):
    def everything(self):
        self.suspect(self.far_eth)
        self.note("Look at", self.far_eth, "on", self.far, "@tess @bo @uma")
        self.act("solve", text="Fixed", at_fault=[str(p.pk) for p in ProblemPart.objects.filter(
            suspected=True)])

    def test_on_the_page(self):
        self.everything()
        for user in (self.tess, self.bo_user):
            got = self.read(user)
            self.leaks(got)
            self.assertNotIn(str(self.far_eth.pk), json.dumps(got, default=str))
            self.assertEqual(got["suspected"], {"parts": [], "hidden": 1})
            self.assertEqual(next(
                e for e in got["events"] if e["kind"] == "note")["pieces"], [
                "Look at ", {"part": None}, " on ", {"part": None}, " @tess @bo @uma"])
        self.assertIn("far-secret", json.dumps(self.read(), default=str))

    def test_the_far_end_of_a_cable_is_hidden(self):
        self.cable(self.eth, self.far_eth)
        self.suspect(self.eth)
        self.leaks(self.read(self.tess))

    def test_the_port_without_the_device(self):
        only = self.on_team("portonly", self.boss, ["interface"])
        self.suspect(self.far_eth)
        got = self.read(only)
        [part] = got["parts"].values()
        self.assertEqual((part["name"], part["where"]), ("Gi1/0/24", ""))
        self.assertNotIn("far-secret", json.dumps(got, default=str))

    def test_the_version_of_a_platform_goes_with_the_device(self):
        only = self.on_team("osonly", self.boss, ["platform"])
        self.suspect(self.os)
        got = self.read(only)
        [part] = got["parts"].values()
        self.assertEqual((part["name"], part["version"], part["now"]), ("IOS XE", "", ""))
        self.assertNotIn("17.9.4", json.dumps(got, default=str))

    def test_change_log(self):
        self.everything()
        rows = ChangeLogEntry.objects.filter(object_type__startswith="problems.")
        self.assertTrue(rows)
        self.leaks([str(r.__dict__) for r in rows])

    def test_lists_and_search(self):
        self.everything()
        self.login(self.tess)
        self.leaks(self.get(P))
        self.assertEqual(self.get(f"{P}?search=far-secret")["count"], 0)
        self.assertEqual(self.get(f"{P}?search=Gi1/0/24")["count"], 0)

    def test_the_reporter_knows_nothing_of_it(self):
        self.suspect(self.eth)
        self.note("Look at", self.eth, "@tess")
        self.act("solve", text="Fixed")
        said = str([m.body for m in mail.outbox if m.to == ["uma@example.com"]])
        self.login(self.uma)
        said += json.dumps([self.get(f"{P}mine/"), self.about(self.dev), self.get(
            f"{P}open/?object_type=device")], default=str)
        self.assertIn("Fixed", said)
        for word in ("Eth1/1", "tess", "suspect", "Look at"):
            self.assertNotIn(word, said)
        self.assertEqual(self.client.get(f"{P}{self.problem.pk}/").status_code, 404)
        self.act("solve", 404, self.uma)
