"""The ready-made rules (#616): right names, and adding them."""
from __future__ import annotations

import json
import re
from pathlib import Path

from django.contrib.auth.models import User
from django.test import SimpleTestCase

from auth_api.models import ObjectPermission, UserProfile
from core.models import Tag
from monitoring.models import SharedCredential

from . import ready_made
from .models import ComplianceRule, TagRule
from .tests_auto_tags import Base

#: ``{entry: {"it": names of the program, "other": names that begin alike}}``, from the
#: winget index and the package lists of Debian and Ubuntu. Made by
#: ``scripts/ready_made_names.py``.
NAMES = json.loads((Path(__file__).parent / "testdata/ready_made_names.json").read_text())


def fits(pattern: str, name: str) -> bool:
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), name, re.I) is not None


class ListTests(SimpleTestCase):
    def test_no_entry_takes_another_program_for_its_own(self):
        for e in ready_made.ENTRIES:
            if e.port:
                continue
            wrong = [n for n in NAMES[e.key]["other"]
                     if any(fits(p, n) for p in (*e.windows, *e.linux))]
            self.assertEqual(wrong, [], e.key)
            self.assertTrue(all(any(fits(p, n) for p in (*e.windows, *e.linux))
                                for n in NAMES[e.key]["it"]), e.key)

    def test_every_entry_is_whole(self):
        groups = {k for k, _label, _tag in ready_made.GROUPS}
        self.assertEqual(len(ready_made.BY_KEY), len(ready_made.ENTRIES))
        self.assertEqual({e.group for e in ready_made.ENTRIES}, groups)
        for e in ready_made.ENTRIES:
            self.assertRegex(e.source, r"^(winget:\S+|installer:https://\S+|read|debian|iana)$")
            self.assertTrue(e.port or e.windows or e.linux, e.key)
            for name in (*e.windows, *e.linux):
                # A * only behind a name and what begins its version.
                self.assertRegex(name, r"^[^*]{3,}\*?( SSL \(64 bit\))?$", e.key)
            for name in e.linux:
                self.assertEqual(name, name.lower(), e.key)


class PageTests(Base):
    READY = "/api/tag-rules/ready-made/"

    def pick(self, *items):
        return self.client.post(self.READY, {"items": [
            {"key": k, "tag": t, "not_allowed": s} for k, t, s in items]}, format="json")

    def test_what_is_on_your_hosts(self):
        self.login(self.su)
        got = self.client.get(self.READY).json()
        by_key = {e["key"]: e for e in got["entries"]}
        self.assertEqual((by_key["teamviewer"]["hosts"], by_key["steam"]["hosts"]), (1, 0))
        self.assertEqual(by_key["ollama"]["one_user"], True)
        self.assertEqual(got["tags"], {})
        self.assertEqual(TagRule.objects.count(), 0)

    def test_add_both_kinds(self):
        self.login(self.su)
        TagRule.objects.create(tenant=self.tenant, name="TeamViewer", object_types=["device"],
                               condition=self.has(names=["x"]))
        r = self.pick(("teamviewer", True, "critical"), ("steam", True, None),
                      ("telnet", False, "warning"))
        self.assertEqual((r.status_code, r.json()), (201, {"added": 2, "compliance": 2}))
        made = TagRule.objects.get(ready_made="teamviewer")
        self.assertEqual((made.name, made.not_allowed.severity, made.runs_as),
                         ("TeamViewer 2", "critical", self.su))
        self.assertEqual(sorted(Tag.objects.filter(tenant=self.tenant, name__in=[
            "remote-access", "gaming"]).values_list("name", flat=True)),
            ["gaming", "remote-access"])
        telnet = ComplianceRule.objects.get(ready_made="telnet")
        self.assertEqual(telnet.condition, self.has("port", True, ports=[23], protocol="tcp"))
        added = {e["key"]: e["added"] for e in self.client.get(self.READY).json()["entries"]}
        self.assertEqual((added["teamviewer"], added["steam"], added["telnet"]),
                         (["not_allowed", "tag"], ["tag"], ["not_allowed"]))
        # Picked again: what is there already stays as it is.
        self.assertEqual(self.pick(("steam", True, None)).json(), {"added": 0, "compliance": 0})

    def test_every_entry_can_be_added(self):
        self.login(self.su)
        r = self.pick(*((e.key, True, "info") for e in ready_made.ENTRIES))
        n = len(ready_made.ENTRIES)
        self.assertEqual((r.status_code, r.json()), (201, {"added": n, "compliance": n}))

    def test_all_or_none(self):
        self.login(self.su)
        tag = Tag.objects.create(tenant=self.tenant, name="gaming", slug="gaming")
        SharedCredential.objects.create(
            tenant=self.tenant, name="W", kind="ssh_password").tags.add(tag)
        r = self.pick(("teamviewer", True, None), ("steam", True, None))
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("gaming can't be set by a rule", str(r.json()))
        self.assertEqual(TagRule.objects.count(), 0)
        for items in ([], [("nothing", True, None)], [("steam", False, None)],
                      [("steam", True, "awful")]):
            self.assertEqual(self.pick(*items).status_code, 400, items)

    def test_who_may(self):
        user = User.objects.create_user("v")
        UserProfile.objects.create(user=user, role="custom")
        perm = ObjectPermission.objects.create(
            name="v", actions=["view"], object_types=["tag", "device"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        got = self.client.get(self.READY).json()
        self.assertEqual({e["hosts"] for e in got["entries"]}, {None})
        self.assertEqual(got["may"], {"tag": False, "not_allowed": False})
        for item in (("steam", True, None), ("steam", False, "info")):
            self.assertEqual(self.pick(item).status_code, 403)
