"""Worker-pool size control (Settings → Updates → Services, superuser)."""
from __future__ import annotations

import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from core import services
from core.models import DeploymentSettings, Organization, Tenant


class WorkerControlTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.admin = User.objects.create_superuser("root", "r@a.c", "pw")
        # The tests may run as the account that runs Danbyte: never its own
        # units, and never a restart of them.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dropin = Path(tmp.name) / "danbyte-workers.service.d" / "override.conf"
        self.unit_env = ""
        self.restarted = []

        def systemctl(argv, **_):
            return mock.Mock(stdout=self.unit_env, returncode=0)

        def restart(keys):
            self.restarted.append(keys)
            return {"ok": True, "units": keys, "detail": ""}

        for name, value in (
            ("_worker_dropin_path", lambda: self.dropin),
            ("list_services", lambda: [{"key": "workers"}]),
            ("restart_services", restart),
        ):
            patch = mock.patch.object(services, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(services.subprocess, "run", side_effect=systemctl)
        self.systemctl = patch.start()
        self.addCleanup(patch.stop)

    def _login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_requires_superuser(self):
        plain = User.objects.create_user("plain", "p@a.c", "pw")
        self._login(plain)
        r = self.client.post("/api/system/services/workers/", {"count": 4}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_rejects_out_of_range(self):
        self._login(self.admin)
        r = self.client.post("/api/system/services/workers/", {"count": 999}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(DeploymentSettings.load().rq_workers, 8)  # unchanged

    def test_saves_the_count(self):
        self._login(self.admin)
        r = self.client.post("/api/system/services/workers/", {"count": 12}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(DeploymentSettings.load().rq_workers, 12)
        self.assertEqual(self.dropin.read_text(), "[Service]\nEnvironment=RQ_WORKERS=12\n")
        self.assertEqual(self.restarted, [["workers"]])

    def test_shows_the_number_the_unit_starts(self):
        # Set by hand in a drop-in, so the saved number is not the one in use.
        for env, want in (("PYTHONUNBUFFERED=1 RQ_WORKERS=12", 12), ("PYTHONUNBUFFERED=1", 8),
                          ("", 8)):
            self.unit_env = env
            with self.subTest(env=env):
                self.assertEqual(services.worker_config()["rq_workers"], want)

    def test_services_list_includes_worker_config(self):
        self._login(self.admin)
        r = self.client.get("/api/system/services/")
        self.assertEqual(r.status_code, 200, r.content)
        w = r.json()["workers"]
        self.assertEqual(w["rq_workers"], 8)
        self.assertIn("min", w)
        self.assertIn("max", w)
