"""The Server protection card: what danbyte-harden wrote is shown to
superusers, and a file that is broken, old or missing breaks nothing."""
from __future__ import annotations

import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from core import server_protection as sp
from core import upgrade_notes as un
from core.models import Organization, Tenant
from monitoring.models import MonitoringEngine

URL = "/api/system/server-protection/"


class ServerProtectionTests(APITestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.answers, self.state = self.tmp / "harden.json", self.tmp / "state.json"
        self.copy = self.tmp / "danbyte-harden"
        for module, name, value in ((un, "HARDEN_ANSWERS", str(self.answers)),
                                    (un, "HARDEN_COMMAND", str(self.copy)),
                                    (sp, "STATE", str(self.state))):
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch("core.version.deployment_method", return_value="systemd")
        self.method = p.start()
        self.addCleanup(p.stop)
        self.now = int(timezone.now().timestamp())
        users = get_user_model().objects
        self.admin = users.create_superuser("root", password="x")
        self.staff = users.create_user("staff", password="x", is_staff=True)
        self.client.force_authenticate(self.admin)

    def written(self, **more) -> dict:
        self.answers.write_text(json.dumps({"at": self.now - 86400}))
        self.state.write_text(json.dumps({
            "version": 1, "checked_at": self.now - 60, "hardened": True, "keep_before": None,
            "parts": [{"id": "firewall", "title": "Firewall", "state": "on", "details": []},
                      {"id": "ssh", "title": "SSH", "state": "differs", "details": ["MaxAuthTries"]}],
            "ports": [{"port": 443, "protocol": "tcp", "name": "Danbyte", "from": ["10.0.0.0/24"]},
                      {"port": 80, "protocol": "tcp", "name": "Danbyte", "from": ["any"]}],
            "bans": [{"jail": "sshd", "address": "10.0.0.7", "until": "x", "until_at": self.now + 600}],
            "secret": "not for the page", **more}))
        return self.client.get(URL).json()

    def test_only_superusers(self):
        self.written()
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(URL).status_code, (401, 403))

    def test_it_can_not_be_written(self):
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(self.client, method)(URL, {}).status_code, 405)

    def test_not_hardened(self):
        d = self.client.get(URL).json()
        self.assertEqual((d["state"], d["installed"]), ("off", False))
        self.assertIn("--host-only", d["command"])
        self.copy.write_text("")
        self.state.write_text(json.dumps({"hardened": False, "put_back_at": self.now}))
        d = self.client.get(URL).json()
        self.assertEqual(d["command"], "sudo danbyte-harden")
        self.assertIsNotNone(d["put_back_at"])

    def test_docker(self):
        self.written()
        self.method.return_value = "docker"
        self.assertEqual(self.client.get(URL).json(), {"state": "docker"})

    def test_hardened(self):
        d = self.written()
        self.assertEqual((d["state"], d["stale"]), ("on", False))
        self.assertEqual([p["state"] for p in d["parts"]], ["on", "differs"])
        self.assertEqual([p["anyone"] for p in d["ports"]], [False, True])
        self.assertEqual(d["bans"][0]["address"], "10.0.0.7")
        self.assertNotIn("not for the page", json.dumps(d))

    def test_not_kept_yet_and_old(self):
        d = self.written(keep_before=self.now + 200)
        self.assertEqual(d["state"], "not_kept")
        self.assertIsNotNone(d["keep_before"])
        self.assertTrue(self.written(checked_at=self.now - 7300)["stale"])

    def test_a_broken_file_breaks_nothing(self):
        for more in ({"parts": 4, "ports": "x", "bans": {}}, {"parts": [None, {"state": []}]},
                     {"ports": [{"port": True}, {"port": 9, "protocol": "tcp", "from": [{}, "<b>"]}]},
                     {"bans": [{"address": 7}, {"address": "x"}]}, {"checked_at": 1e300},
                     {"checked_at": "soon", "keep_before": [1]}):
            with self.subTest(more=more):
                d = self.written(**more)
                self.assertEqual(d["state"], "on")
        for text in ("", "[]", "{", "[" * 200000, "\x00"):
            with self.subTest(text=text[:5]):
                self.state.write_text(text)
                self.answers.write_text(text)
                d = self.client.get(URL).json()
                self.assertEqual((d["state"], d["stale"], d["parts"]), ("on", True, []))
        self.state.write_bytes(b"\xff\xfe")
        self.assertEqual(self.client.get(URL).status_code, 200)

    def test_an_outpost_that_went_quiet_since(self):
        org = Organization.objects.create(name="O", slug="o")
        tenant = Tenant.objects.create(org=org, name="T", slug="t")
        now = timezone.now()

        def outpost(name, seen, quiet=True, **more):
            MonitoringEngine.objects.create(
                tenant=tenant, name=name, slug=name, kind=MonitoringEngine.REMOTE, enabled=True,
                last_seen_at=seen, stale_since=now if quiet else None,
                **{"transport": MonitoringEngine.PULL, **more})
        outpost("since", now - timedelta(hours=5))
        outpost("before", now - timedelta(days=3))
        outpost("alive", now, quiet=False)
        outpost("over-ssh", now - timedelta(hours=5), transport=MonitoringEngine.SSH)
        self.assertEqual([o["name"] for o in self.written()["quiet_outposts"]], ["since"])
