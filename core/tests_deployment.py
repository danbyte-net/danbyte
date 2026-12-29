"""Deployment Email & Delivery settings - endpoint + secret handling."""
from __future__ import annotations

import os
import re
import subprocess
import time
import unittest
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APITestCase

from .models import DeploymentSettings


def setUpModule():
    """No test here asks GitHub for the security advisories."""
    from unittest import mock

    patcher = mock.patch("core.advisories.fetch", return_value=[])
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


class DeploymentSettingsApiTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_requires_manage_permission(self):
        reader = get_user_model().objects.create_user("reader", "r@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(self.client.get("/api/deployment/email/").status_code, 403)

    def test_get_returns_singleton_without_secret(self):
        self.client.force_login(self.admin)
        r = self.client.get("/api/deployment/email/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("smtp_password_set", r.json())
        self.assertNotIn("smtp_password", r.json())
        self.assertNotIn("secrets", r.json())

    def test_put_sets_encrypted_password(self):
        self.client.force_login(self.admin)
        r = self.client.put(
            "/api/deployment/email/",
            {
                "email_enabled": True,
                "smtp_host": "smtp.acme.com",
                "smtp_password": "topsecret",
                "smtp_security": "ssl",
            },
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["smtp_password_set"])
        obj = DeploymentSettings.load()
        self.assertEqual(obj.secrets.get("password"), "topsecret")
        self.assertEqual(obj.smtp_security, "ssl")

    def test_blank_password_keeps_existing(self):
        obj = DeploymentSettings.load()
        obj.smtp_host, obj.smtp_username = "smtp.old.com", "bot"
        obj.secrets = {"password": "keepme"}
        obj.save()
        self.client.force_login(self.admin)
        self.client.put(
            "/api/deployment/email/",
            {"smtp_host": "smtp.old.com", "smtp_password": "", "email_from": "a@old.com"},
            format="json",
        )
        obj = DeploymentSettings.load()
        self.assertEqual(obj.secrets.get("password"), "keepme")
        self.assertEqual(obj.email_from, "a@old.com")

    def test_put_sets_session_idle_timeout(self):
        self.client.force_login(self.admin)
        r = self.client.put(
            "/api/deployment/email/",
            {"session_idle_timeout_minutes": 15},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["session_idle_timeout_minutes"], 15)
        self.assertEqual(DeploymentSettings.load().session_idle_timeout_minutes, 15)


class EmailPreviewApiTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_requires_manage_permission(self):
        reader = get_user_model().objects.create_user("reader", "r@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(
            self.client.get("/api/deployment/email/templates/").status_code, 403
        )
        self.assertEqual(
            self.client.post("/api/deployment/email/preview/").status_code, 403
        )

    def test_lists_templates(self):
        self.client.force_login(self.admin)
        r = self.client.get("/api/deployment/email/templates/")
        self.assertEqual(r.status_code, 200)
        keys = {t["key"] for t in r.json()["templates"]}
        self.assertIn("cert_digest", keys)
        self.assertIn("monitoring_digest", keys)

    def test_renders_one_template_for_the_page(self):
        self.client.force_login(self.admin)
        r = self.client.get("/api/deployment/email/templates/alert/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r["Content-Type"].startswith("text/html"))
        html = r.content.decode()
        self.assertIn("<!doctype html>", html)
        self.assertIn("data:image/png;base64,", html)  # the logo, browser-visible
        self.assertNotIn("cid:logo", html)
        # Opened directly, the page stays locked down (#401).
        self.assertEqual(
            r["Content-Security-Policy"],
            "default-src 'none'; img-src data:; style-src 'unsafe-inline'",
        )
        self.assertEqual(r["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(self.client.get("/api/deployment/email/templates/nope/").status_code, 404)
        reader = get_user_model().objects.create_user("reader2", "r2@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(self.client.get("/api/deployment/email/templates/alert/").status_code, 403)

    def test_preview_all_sends_every_template(self):
        from django.core import mail

        self.client.force_login(self.admin)
        r = self.client.post(
            "/api/deployment/email/preview/",
            {"to": "me@acme.com", "template": "all"}, format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        from core.email_samples import TEMPLATE_KEYS

        self.assertEqual(len(r.json()["sent"]), len(TEMPLATE_KEYS))
        self.assertEqual(len(mail.outbox), len(TEMPLATE_KEYS))
        self.assertTrue(all(m.subject.startswith("[Preview]") for m in mail.outbox))
        self.assertTrue(all(m.alternatives for m in mail.outbox))  # multipart HTML

    def test_preview_single_template(self):
        from django.core import mail

        self.client.force_login(self.admin)
        r = self.client.post(
            "/api/deployment/email/preview/",
            {"to": "me@acme.com", "template": "cert_digest"}, format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["sent"], ["cert_digest"])
        self.assertEqual(len(mail.outbox), 1)

    def test_unknown_template_is_rejected(self):
        self.client.force_login(self.admin)
        r = self.client.post(
            "/api/deployment/email/preview/",
            {"template": "nope"}, format="json",
        )
        self.assertEqual(r.status_code, 400)


class EndAllSessionsApiTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_requires_manage_permission(self):
        reader = get_user_model().objects.create_user("reader", "r@acme.com", "pw")
        self.client.force_login(reader)
        r = self.client.post("/api/deployment/end-all-sessions/")
        self.assertEqual(r.status_code, 403)

    def test_deletes_all_sessions(self):
        from django.contrib.sessions.models import Session

        self.client.force_login(self.admin)
        key = self.client.session.session_key
        self.assertTrue(Session.objects.filter(session_key=key).exists())
        r = self.client.post("/api/deployment/end-all-sessions/")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(r.json()["ended"], 1)
        # The caller's authenticated session is gone (they must sign in again);
        # it must not be resurrected by session middleware on this request.
        self.assertFalse(Session.objects.filter(session_key=key).exists())


class SessionIdleTimeoutMiddlewareTests(APITestCase):
    def test_authenticated_request_gets_rolling_expiry_when_configured(self):
        from core.middleware import clear_idle_timeout_cache

        obj = DeploymentSettings.load()
        obj.session_idle_timeout_minutes = 30
        obj.save(update_fields=["session_idle_timeout_minutes"])
        clear_idle_timeout_cache()
        admin = get_user_model().objects.create_superuser(
            "a2", "a2@acme.com", "pw"
        )
        self.client.force_login(admin)
        # Any authenticated request runs the middleware; the session's expiry age
        # should now reflect the configured 30 minutes (1800s), not indefinite.
        self.client.get("/api/deployment/email/")
        self.assertLessEqual(self.client.session.get_expiry_age(), 30 * 60)
        clear_idle_timeout_cache()

    def _login_with_timeout(self, minutes):
        from core.middleware import clear_idle_timeout_cache

        obj = DeploymentSettings.load()
        obj.session_idle_timeout_minutes = minutes
        obj.save(update_fields=["session_idle_timeout_minutes"])
        clear_idle_timeout_cache()
        self.addCleanup(clear_idle_timeout_cache)
        admin = get_user_model().objects.create_superuser("a3", "a3@acme.com", "pw")
        self.client.force_login(admin)

    def test_expiry_is_written_once_per_minute_not_per_request(self):
        """#486: a burst of requests writes the session row once."""
        from django.contrib.sessions.models import Session
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self._login_with_timeout(30)
        self.client.get("/api/deployment/email/")  # first request sets the date
        expire = Session.objects.get().expire_date
        with CaptureQueriesContext(connection) as ctx:
            for _ in range(3):
                self.client.get("/api/deployment/email/")
        writes = [q["sql"] for q in ctx.captured_queries
                  if 'UPDATE "django_session"' in q["sql"]]
        self.assertEqual(writes, [])
        self.assertEqual(Session.objects.get().expire_date, expire)

    def test_sign_in_starts_the_window_so_the_first_request_writes_nothing(self):
        """The first request after signing in costs what every later one does:
        the expiry was set at sign-in and the timeout's cache warmed."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self._login_with_timeout(30)
        self.assertLessEqual(self.client.session.get_expiry_age(), 30 * 60)
        self.assertGreater(self.client.session.get_expiry_age(), 29 * 60)
        counts = []
        for _ in range(2):
            with CaptureQueriesContext(connection) as ctx:
                self.client.get("/api/deployment/email/")
            counts.append(len(ctx.captured_queries))
            self.assertNotIn(
                'UPDATE "django_session"', " ".join(q["sql"] for q in ctx.captured_queries)
            )
        self.assertEqual(counts[0], counts[1])

    def test_no_timeout_no_expiry_at_sign_in(self):
        self._login_with_timeout(0)
        self.assertIsNone(self.client.session.get("_session_expiry"))

    def test_the_settings_row_is_made_in_one_write(self):
        """A fresh install's first load writes the row once, with the notes
        up to its version already done."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        DeploymentSettings.objects.all().delete()
        with CaptureQueriesContext(connection) as ctx:
            row = DeploymentSettings.load()
        writes = [q["sql"] for q in ctx.captured_queries
                  if q["sql"].startswith(('INSERT INTO "core_deploymentsettings"',
                                          'UPDATE "core_deploymentsettings"'))]
        self.assertEqual(len(writes), 1, writes)
        self.assertTrue(row.upgrade_notes_done)

    def test_expiry_is_refreshed_once_it_drifted_a_minute(self):
        from datetime import timedelta
        from unittest.mock import patch

        from django.contrib.sessions.models import Session
        from django.utils import timezone

        self._login_with_timeout(30)
        self.client.get("/api/deployment/email/")
        first = Session.objects.get().expire_date
        later = timezone.now() + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=later):
            self.client.get("/api/deployment/email/")
        self.assertGreaterEqual(
            (Session.objects.get().expire_date - first).total_seconds(), 60)

    def test_a_lowered_timeout_shortens_a_longer_expiry(self):
        from core.middleware import clear_idle_timeout_cache

        self._login_with_timeout(120)
        self.client.get("/api/deployment/email/")
        obj = DeploymentSettings.load()
        obj.session_idle_timeout_minutes = 10
        obj.save(update_fields=["session_idle_timeout_minutes"])
        clear_idle_timeout_cache()
        self.client.get("/api/deployment/email/")
        self.assertLessEqual(self.client.session.get_expiry_age(), 10 * 60)

    def test_singleton_enforced(self):
        a = DeploymentSettings.load()
        b = DeploymentSettings.load()
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(DeploymentSettings.objects.count(), 1)


class DeviceFieldVisibilityApiTests(APITestCase):
    URL = "/api/deployment/device-fields/"
    DEFAULTS = {
        "comments": True,
        "location": True,
        "cluster": False,
        "airflow": False,
        "cooling_method": False,
        "latitude": True,
        "longitude": True,
    }

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_requires_manage_permission(self):
        reader = get_user_model().objects.create_user("reader", "r@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(self.client.get(self.URL).status_code, 403)

    def test_get_returns_defaults_when_empty(self):
        self.client.force_login(self.admin)
        r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), self.DEFAULTS)

    def test_put_persists_and_get_reflects(self):
        self.client.force_login(self.admin)
        r = self.client.put(
            self.URL, {"cluster": True, "airflow": True}, format="json"
        )
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["cluster"])
        self.assertTrue(body["airflow"])
        # Others keep their defaults.
        self.assertTrue(body["comments"])
        self.assertTrue(body["location"])
        self.assertTrue(body["latitude"])
        self.assertTrue(body["longitude"])
        # Persisted to the singleton and reflected on a fresh GET.
        obj = DeploymentSettings.load()
        self.assertTrue(obj.device_field_visibility["cluster"])
        self.assertTrue(obj.device_field_visibility["airflow"])
        self.assertEqual(self.client.get(self.URL).json(), body)

    def test_unknown_keys_ignored(self):
        self.client.force_login(self.admin)
        r = self.client.put(
            self.URL, {"bogus": True, "cluster": True}, format="json"
        )
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("bogus", r.json())
        self.assertNotIn("bogus", DeploymentSettings.load().device_field_visibility)


_LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                       "LOCATION": "update-check-tests"}}


@override_settings(CACHES=_LOCMEM)
class SystemUpdatesApiTests(APITestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_requires_manage(self):
        reader = get_user_model().objects.create_user("r", "r@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(self.client.get("/api/system/updates/").status_code, 403)

    def test_lists_releases_and_flags_update(self):
        from unittest.mock import patch

        self.client.force_login(self.admin)
        fake = [
            {"tag": "v0.2.0", "name": "0.2.0", "body": "## New\n- stuff",
             "published_at": "2026-07-06T00:00:00Z", "prerelease": False,
             "has_binary": False},
            {"tag": "v0.1.0", "name": "0.1.0", "body": "", "published_at": None,
             "prerelease": False, "has_binary": False},
        ]
        # Pin the running version too - the assertion below broke every time a
        # real release bumped danbyte.__version__ past the fixture tags.
        from core.update_check import refresh

        with patch("core.github.list_releases", return_value=fake):
            refresh()
        with patch("core.version.system_version",
                   return_value={"version": "0.1.0"}):
            r = self.client.get("/api/system/updates/")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["current"]["version"], "0.1.0")
        self.assertTrue(d["update_available"])  # 0.2.0 > running 0.1.0
        tags = {x["tag"]: x for x in d["releases"]}
        self.assertTrue(tags["v0.1.0"]["is_current"])
        self.assertFalse(tags["v0.2.0"]["is_current"])
        self.assertIn("New", tags["v0.2.0"]["body"])  # changelog surfaced

    def test_names_the_newest_release_and_the_ones_there_is_no_way_back_to(self):
        from unittest.mock import patch

        from core.update_check import refresh

        self.client.force_login(self.admin)
        fake = [{"tag": t, "name": t, "body": "", "published_at": None,
                 "prerelease": False, "has_binary": False}
                for t in ("v0.2.1", "v0.3.0", "v0.2.0", "v0.1.0")]
        with patch("core.github.list_releases", return_value=fake):
            refresh()
        for running, newest, older in (("0.2.0", "v0.3.0", ["v0.1.0"]),
                                       ("0.3.0", "", ["v0.2.1", "v0.2.0", "v0.1.0"])):
            with patch("core.version.system_version", return_value={"version": running}):
                d = self.client.get("/api/system/updates/").json()
            self.assertEqual((d["newest"], d["update_available"]), (newest, bool(newest)))
            self.assertEqual([r["tag"] for r in d["releases"] if r["is_older"]], older)

    def test_stable_channel_hides_prereleases(self):
        from unittest.mock import patch

        self.client.force_login(self.admin)
        fake = [{"tag": "v0.3.0-rc1", "name": "rc", "body": "", "published_at": None,
                 "prerelease": True, "has_binary": False}]
        from core.update_check import refresh

        with patch("core.github.list_releases", return_value=fake):
            refresh()
        r = self.client.get("/api/system/updates/").json()
        self.assertEqual(r["releases"], [])          # stable channel filters it
        self.assertFalse(r["update_available"])

    def test_cold_cache_answers_checking_and_enqueues_one_refresh(self):
        """#478: a request never fetches the repo; a cold cache answers at
        once and asks for one background refresh, however many requests see
        it."""
        from unittest.mock import patch

        self.client.force_login(self.admin)
        with patch("core.github.list_releases") as lr, \
             patch("django_rq.get_queue") as q:
            a = self.client.get("/api/system/updates/").json()
            b = self.client.get("/api/system/updates/").json()
        lr.assert_not_called()
        self.assertTrue(a["checking"])
        self.assertTrue(b["checking"])
        self.assertEqual(a["releases"], [])
        q.return_value.enqueue.assert_called_once_with("core.update_check.refresh_job")

    def test_a_failed_refresh_keeps_the_last_list_and_reports_the_error(self):
        from unittest.mock import patch

        from core.update_check import refresh

        self.client.force_login(self.admin)
        good = [{"tag": "v0.2.0", "name": "0.2.0", "body": "", "published_at": None,
                 "prerelease": False, "has_binary": False}]
        with patch("core.github.list_releases", return_value=good):
            refresh()
        with patch("core.github.list_releases", side_effect=OSError("timed out")):
            entry = refresh()
        self.assertEqual(entry["error"], "timed out")
        d = self.client.get("/api/system/updates/").json()
        self.assertEqual([r["tag"] for r in d["releases"]], ["v0.2.0"])
        self.assertEqual(d["error"], "timed out")
        self.assertNotIn("checking", d)
        self.assertTrue(d["checked_at"])

    def test_refresh_is_a_noop_when_the_check_is_disabled(self):
        from unittest.mock import patch

        from core.update_check import refresh

        s = DeploymentSettings.load()
        s.disable_update_check = True
        s.save()
        with patch("core.github.list_releases") as lr:
            self.assertIsNone(refresh())
        lr.assert_not_called()

    def test_a_new_token_reads_as_a_cold_cache(self):
        """The key covers repo and token: a token that can see a private repo
        gets its own list rather than the anonymous one."""
        from unittest.mock import patch

        from core.update_check import cached, refresh

        with patch("core.github.list_releases", return_value=[]):
            refresh()
        s = DeploymentSettings.load()
        self.assertIsNotNone(cached(s))
        s.secrets = {**(s.secrets or {}), "release_repo_token": "ghp_new"}
        self.assertIsNone(cached(s))

    def test_update_check_command_fills_the_cache(self):
        from io import StringIO
        from unittest.mock import patch

        from django.core.management import call_command

        from core.update_check import cached

        with patch("core.github.list_releases", return_value=[]) as lr:
            call_command("update_check", stdout=StringIO())
        self.assertEqual(lr.call_args.kwargs["timeout"], 15)
        self.assertEqual(cached(DeploymentSettings.load())["releases"], [])

    def test_request_timeout_stays_at_most_five_seconds(self):
        """Any path that still reads the repo inside a request (the upgrade
        target check) waits at most 5 s."""
        import inspect

        from core.github import list_releases

        self.assertLessEqual(inspect.signature(list_releases).parameters["timeout"].default, 5)

    def test_release_repo_token_write_only(self):
        self.client.force_login(self.admin)
        r = self.client.put(
            "/api/deployment/email/",
            {"release_repo_url": "https://github.com/acme/danbyte",
             "release_repo_token": "ghp_x"},
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["release_repo_token_set"])
        self.assertNotIn("release_repo_token", r.json())


class UpgradeLockTests(SimpleTestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from core import upgrade

        self.upgrade = upgrade
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for name, path in {
            "LOCK_FILE": root / ".upgrade.lock",
            "LOCK_GUARD_FILE": root / ".upgrade.lock.guard",
            "STATUS_FILE": root / ".upgrade-status.json",
            "BUNDLE_UPLOAD": root / ".upgrade-bundle.tar.gz",
            "UPGRADE_ROOTS": (root / ".danbyte-upgrade",),
        }.items():
            patcher = patch.object(upgrade, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.root = root

    def test_only_one_concurrent_caller_acquires_the_slot(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        barrier = Barrier(2)

        def acquire():
            barrier.wait()
            return self.upgrade._acquire_upgrade_lock()

        with ThreadPoolExecutor(max_workers=2) as pool:
            owners = list(pool.map(lambda _: acquire(), range(2)))
        self.assertEqual(sum(owner is not None for owner in owners), 1)

    def test_only_one_process_acquires_the_slot(self):
        import multiprocessing
        from unittest.mock import patch

        ctx = multiprocessing.get_context("fork")
        barrier = ctx.Barrier(2)
        results = ctx.Queue()

        def acquire():
            barrier.wait()
            results.put(self.upgrade._acquire_upgrade_lock())

        with patch("core.upgrade._legacy_upgrade_running", return_value=False):
            processes = [ctx.Process(target=acquire) for _ in range(2)]
            for process in processes:
                process.start()
            owners = [results.get(timeout=5) for _ in processes]
            for process in processes:
                process.join(timeout=5)
                self.assertEqual(process.exitcode, 0)
        self.assertEqual(sum(owner is not None for owner in owners), 1)

    def test_upload_lock_cannot_be_stolen_before_status_is_written(self):
        owner = self.upgrade._acquire_upgrade_lock()
        self.assertIsNotNone(owner)
        # Reproduce the old race: the previous run's terminal status remains
        # visible while the new request is still streaming its upload.
        self.upgrade.STATUS_FILE.write_text('{"state":"done"}')
        competing_owners = []

        class RacingUpload:
            def chunks(inner_self):
                competing_owners.append(
                    self.upgrade._acquire_upgrade_lock()
                )
                yield b"first"
                yield b"second"

        self.upgrade._store_uploaded_bundle(RacingUpload())
        self.assertEqual(competing_owners, [None])
        self.assertEqual(self.upgrade.BUNDLE_UPLOAD.read_bytes(), b"firstsecond")

    def test_only_owner_can_release_and_later_upgrade_can_acquire(self):
        owner = self.upgrade._acquire_upgrade_lock()
        self.assertIsNotNone(owner)
        self.assertFalse(self.upgrade._release_upgrade_lock("wrong-owner"))
        self.assertIsNone(self.upgrade._acquire_upgrade_lock())
        self.assertTrue(self.upgrade._release_upgrade_lock(owner))
        self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())

    def test_systemd_and_detached_launches_are_checked_without_real_systemd(self):
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        self.upgrade._set_upgrade_lock_phase(
            owner,
            "launched",
            via="detached",
            child_pid=4242,
            child_pid_start="start",
            launched_at=0,
        )
        with patch("core.upgrade._pid_matches", return_value=True):
            self.assertTrue(self.upgrade._upgrade_running())

        self.upgrade._set_upgrade_lock_phase(
            owner, "launched", via="systemd-run", launched_at=0
        )
        with patch("core.upgrade._systemd_unit_active", return_value=True):
            self.assertTrue(self.upgrade._upgrade_running())
        with patch("core.upgrade._systemd_unit_active", return_value=False), \
             patch.object(self.upgrade, "LOCK_LAUNCH_GRACE_SECONDS", 0):
            self.assertFalse(self.upgrade._upgrade_running())
            self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())

    def test_a_run_that_ended_frees_the_slot_without_a_pause(self):
        import json
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        self.upgrade._write_start_status("v1.0.0", owner)
        self.upgrade._set_upgrade_lock_phase(
            owner, "launched", via="systemd-run", launch_confirmed=True, launched_at=time.time())
        with patch("core.upgrade._systemd_unit_active", return_value=False):
            self.assertTrue(self.upgrade._upgrade_running())
            status = json.loads(self.upgrade.STATUS_FILE.read_text())
            # the launcher writes whole seconds
            status |= {"state": "failed", "step": "preflight",
                       "started_at": int(status["started_at"])}
            self.upgrade.STATUS_FILE.write_text(json.dumps(status))
            self.assertFalse(self.upgrade._upgrade_running())
            # another run's end says nothing about this one
            status["started_at"] -= 60
            self.upgrade.STATUS_FILE.write_text(json.dumps(status))
            self.assertTrue(self.upgrade._upgrade_running())

    def test_an_upgrade_killed_before_it_changed_anything_reads_as_failed(self):
        import json
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        self.upgrade._write_start_status("v1.0.0", owner)
        self.upgrade._set_upgrade_lock_phase(
            owner, "launched", via="systemd-run", launch_confirmed=True, launched_at=1)
        with patch("core.upgrade._systemd_unit_active", return_value=False):
            status = self.upgrade._settled_status()
            self.assertEqual((status["state"], status["error"]), ("failed", "The upgrade stopped."))
            self.assertFalse(self.upgrade.LOCK_FILE.exists())
            # past that point only the recovery may say how it ended
            self.upgrade.STATUS_FILE.write_text(json.dumps(
                {"state": "running", "step": "migrate", "stage_api": 1}))
            self.assertEqual(self.upgrade._settled_status()["state"], "running")

    def test_systemd_probe_is_tri_state(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        cases = (
            (SimpleNamespace(returncode=1, stdout="", stderr="Failed to connect to bus"), None),
            (SimpleNamespace(returncode=3, stdout="inactive\n", stderr=""), False),
            (
                SimpleNamespace(
                    returncode=4,
                    stdout="",
                    stderr="Unit danbyte-upgrade.service could not be found.",
                ),
                False,
            ),
            (SimpleNamespace(returncode=3, stdout="deactivating\n", stderr=""), True),
        )
        for result, expected in cases:
            with self.subTest(result=result), patch(
                "core.upgrade.subprocess.run", return_value=result
            ):
                self.assertIs(self.upgrade._systemd_unit_active(), expected)

    def test_no_lock_still_reconciles_systemd_and_legacy_status(self):
        from unittest.mock import patch

        with patch("core.upgrade._systemd_unit_active", return_value=True):
            self.assertIsNone(self.upgrade._acquire_upgrade_lock())

        self.upgrade.STATUS_FILE.write_text('{"state":"running"}')
        with patch("core.upgrade._systemd_unit_active", return_value=False):
            # Inactive systemd does not disprove a legacy detached process.
            self.assertIsNone(self.upgrade._acquire_upgrade_lock())

        self.upgrade.STATUS_FILE.write_text('{"state":"done"}')
        with patch("core.upgrade._systemd_unit_active", return_value=False):
            self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())

    def test_legacy_failed_status_blocks_during_old_script_rollback(self):
        from unittest.mock import patch

        self.upgrade.STATUS_FILE.write_text('{"state":"failed"}')
        with patch("core.upgrade._systemd_unit_active", return_value=False), patch(
            "core.upgrade._status_age", return_value=10
        ):
            self.assertIsNone(self.upgrade._acquire_upgrade_lock())
        with patch("core.upgrade._systemd_unit_active", return_value=False), patch(
            "core.upgrade._status_age",
            return_value=self.upgrade.LEGACY_FAILED_GRACE_SECONDS + 1,
        ):
            self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())

    def test_prelaunch_failure_marker_does_not_create_a_legacy_deadlock(self):
        from unittest.mock import patch

        self.upgrade.STATUS_FILE.write_text(
            '{"state":"failed","launch_attempted":false}'
        )
        with patch("core.upgrade._systemd_unit_active", return_value=None):
            self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())

    def test_unknown_systemd_state_does_not_expire_a_running_structured_lock(self):
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        self.upgrade.STATUS_FILE.write_text('{"state":"running"}')
        self.upgrade._set_upgrade_lock_phase(
            owner,
            "launched",
            via="systemd-run",
            launched_at=0,
        )
        with patch("core.upgrade._systemd_unit_active", return_value=None), patch.object(
            self.upgrade, "LOCK_LAUNCH_GRACE_SECONDS", 0
        ):
            self.assertTrue(self.upgrade._upgrade_running())
            self.assertIsNone(self.upgrade._acquire_upgrade_lock())

    def test_pid_identity_uncertainty_is_fail_closed(self):
        from unittest.mock import patch

        with patch("core.upgrade._process_identity", return_value=("S", "new")):
            self.assertFalse(self.upgrade._pid_matches(42, "old"))
            self.assertIsNone(self.upgrade._pid_matches(42, None))
        with patch("core.upgrade._process_identity", return_value=(None, None)), patch(
            "core.upgrade.os.kill", side_effect=PermissionError
        ):
            self.assertIsNone(self.upgrade._pid_matches(42, "old"))

    def test_launch_handoff_records_the_systemd_attempt(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        seen_during_systemd = {}
        argv = []

        def accept_systemd(cmd, *args, **kwargs):
            argv.extend(cmd)
            seen_during_systemd.update(
                json.loads(self.upgrade.LOCK_FILE.read_text())
            )
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("core.upgrade.subprocess.run", side_effect=accept_systemd):
            self.assertEqual(
                self.upgrade._launch_command(
                    ["/bin/true"], owner, {"DANBYTE_UPGRADE_TRIGGER": "auto"}),
                "systemd-run",
            )
        self.assertEqual(seen_during_systemd["owner"], owner)
        self.assertEqual(seen_during_systemd["via"], "systemd-run")
        # The stage traps TERM, gets time to put files back, and a death
        # hands over to the recovery unit.
        for prop in ("KillMode=mixed", "TimeoutStopSec=300",
                     "OnFailure=danbyte-upgrade-recover.service"):
            self.assertIn(prop, argv)
        self.assertIn("--setenv=DANBYTE_UPGRADE_TRIGGER=auto", argv)
        self.assertEqual(argv[-1], "/bin/true")

    def test_a_systemd_without_onfailure_on_transient_units_still_launches(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        calls = []

        def run(cmd, *args, **kwargs):
            calls.append(cmd)
            if "OnFailure=danbyte-upgrade-recover.service" in cmd:
                return SimpleNamespace(returncode=1, stdout="",
                                       stderr="Unknown assignment: OnFailure=...")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("core.upgrade.subprocess.run", side_effect=run), \
                patch("core.upgrade._systemd_unit_active", return_value=False):
            self.assertEqual(self.upgrade._launch_command(["/bin/true"], owner), "systemd-run")
        self.assertEqual(len(calls), 2)
        self.assertIn("KillMode=mixed", calls[1])

    def test_without_systemd_the_launch_fails_visibly_and_starts_nothing(self):
        import subprocess
        from types import SimpleNamespace
        from unittest.mock import patch

        cases = (
            {"side_effect": FileNotFoundError("systemd-run")},
            {"side_effect": subprocess.TimeoutExpired("systemd-run", 15)},
            {"return_value": SimpleNamespace(returncode=1, stdout="", stderr="no bus")},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                owner = self.upgrade._acquire_upgrade_lock()
                self.upgrade._write_start_status("v1.0.0", owner)
                with patch("core.upgrade.subprocess.run", **kwargs), \
                        patch("core.upgrade._systemd_unit_active", return_value=False), \
                        patch("core.upgrade.subprocess.Popen") as popen:
                    with self.assertRaises(RuntimeError) as ctx:
                        self.upgrade._launch_command(["/bin/true"], owner)
                self.assertNotIsInstance(ctx.exception, self.upgrade.UpgradeLaunchUncertain)
                popen.assert_not_called()
                # what every caller does with it: a retryable, released slot
                self.upgrade._record_launch_failure(ctx.exception)
                self.assertTrue(self.upgrade._release_upgrade_lock(owner))
                self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())
                self.upgrade.LOCK_FILE.unlink()

    def test_systemd_timeout_with_unknown_state_keeps_the_slot(self):
        import subprocess
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        self.upgrade._write_start_status("v1.0.0", owner)
        with patch(
            "core.upgrade.subprocess.run",
            side_effect=subprocess.TimeoutExpired("systemd-run", 15),
        ), patch("core.upgrade._systemd_unit_active", return_value=None):
            with self.assertRaises(self.upgrade.UpgradeLaunchUncertain):
                self.upgrade._launch_command(["/bin/true"], owner)
        self.assertTrue(self.upgrade.LOCK_FILE.exists())
        with patch("core.upgrade._systemd_unit_active", return_value=None):
            self.assertIsNone(self.upgrade._acquire_upgrade_lock())

    def test_nonzero_systemd_result_with_unknown_state_keeps_the_slot(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        owner = self.upgrade._acquire_upgrade_lock()
        self.upgrade._write_start_status("v1.0.0", owner)
        result = SimpleNamespace(returncode=1, stdout="", stderr="bus unavailable")
        with patch("core.upgrade.subprocess.run", return_value=result), patch(
            "core.upgrade._systemd_unit_active", return_value=None
        ):
            with self.assertRaises(self.upgrade.UpgradeLaunchUncertain):
                self.upgrade._launch_command(["/bin/true"], owner)

    def test_an_unfinished_upgrade_holds_the_slot(self):
        marker = self.root / ".danbyte-upgrade" / "active"
        marker.parent.mkdir()
        marker.write_text("WORK=/x\nPID=1\nSTART=0\n")
        self.assertTrue(self.upgrade._upgrade_running())
        self.assertIsNone(self.upgrade._acquire_upgrade_lock())
        marker.unlink()
        self.assertFalse(self.upgrade._upgrade_running())
        self.assertIsNotNone(self.upgrade._acquire_upgrade_lock())

    def test_the_stage_is_told_the_trigger_attempt_and_backup_choice(self):
        env = self.upgrade._stage_env(trigger="button", skip_backup=True, attempt=2)
        self.assertEqual(env["DANBYTE_UPGRADE_TRIGGER"], "button")
        self.assertEqual(env["DANBYTE_UPGRADE_ATTEMPT"], "2")
        self.assertEqual(env["DANBYTE_SKIP_BACKUP"], "1")
        self.assertNotIn("DANBYTE_UPGRADE_FAULT", env)
        # an unattended upgrade always takes its backup
        self.assertNotIn("DANBYTE_SKIP_BACKUP",
                         self.upgrade._stage_env(trigger="auto", skip_backup=True))
        fault = self.upgrade._stage_env(trigger="admin", fault="verify")
        self.assertEqual((fault["DANBYTE_UPGRADE_TEST"], fault["DANBYTE_UPGRADE_FAULT"]),
                         ("1", "verify"))


class SystemUpgradeApiTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )
        self.client.force_login(self.admin)
        self._clear_upgrade_files()
        self.addCleanup(self._clear_upgrade_files)

    @staticmethod
    def _clear_upgrade_files():
        # STATUS_FILE + LOCK_FILE live on disk in BASE_DIR; clear them between
        # tests so a prior test's "running" marker / lock doesn't 409 the next.
        from core import upgrade
        for p in (
            upgrade.STATUS_FILE,
            upgrade.LOCK_FILE,
            upgrade.LOCK_GUARD_FILE,
            upgrade.BUNDLE_UPLOAD,
        ):
            try:
                p.unlink()
            except OSError:
                pass

    def test_status_idle_by_default(self):
        r = self.client.get("/api/system/upgrade/status/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(r.json().get("state"), ("idle", "running", "done", "failed"))

    def test_requires_manage(self):
        reader = get_user_model().objects.create_user("r", "r@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(
            self.client.post("/api/system/upgrade/", {"version": "v0.1.0"},
                             format="json").status_code, 403)

    def test_rejects_unknown_version(self):
        from unittest.mock import patch
        # No such release → 400, nothing launched.
        with patch("core.github.list_releases", return_value=[]), \
             patch("core.upgrade._launch") as launch:
            r = self.client.post("/api/system/upgrade/",
                                  {"version": "v9.9.9"}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        launch.assert_not_called()

    def test_valid_version_launches(self):
        from unittest.mock import patch
        rel = [{"tag": "v0.1.0", "name": "0.1.0", "body": "", "published_at": None,
                "prerelease": False, "has_binary": False}]
        with patch("core.github.list_releases", return_value=rel), \
             patch("core.upgrade._is_git_install", return_value=True), \
             patch("core.upgrade._launch", return_value="systemd-run") as launch:
            r = self.client.post("/api/system/upgrade/",
                                  {"version": "v0.1.0"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["launched"])
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0], "v0.1.0")
        self.assertTrue(launch.call_args.args[1])

    def test_containerized_refuses_self_upgrade(self):
        """A Docker deployment can't rebuild its own image, so the endpoint
        refuses with the host commands instead of half-applying an upgrade."""
        from unittest.mock import patch
        rel = [{"tag": "v0.1.0", "name": "0.1.0", "body": "", "published_at": None,
                "prerelease": False, "has_binary": False}]
        with patch("core.github.list_releases", return_value=rel), \
             patch("core.version.deployment_method", return_value="docker"), \
             patch("core.upgrade._launch") as launch:
            r = self.client.post("/api/system/upgrade/",
                                  {"version": "v0.1.0"}, format="json")
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(r.json().get("deployment"), "docker")
        self.assertIn("docker compose", r.json()["detail"])
        launch.assert_not_called()

    def test_containerized_refuses_bundle_upload(self):
        from io import BytesIO
        from unittest.mock import patch

        from django.core.files.uploadedfile import SimpleUploadedFile
        bundle = SimpleUploadedFile("danbyte-0.1.0.tar.gz", b"x", "application/gzip")
        with patch("core.version.deployment_method", return_value="docker"), \
             patch("core.upgrade._launch") as launch:
            r = self.client.post("/api/system/upgrade/upload/",
                                  {"bundle": bundle}, format="multipart")
        self.assertEqual(r.status_code, 409, r.content)
        launch.assert_not_called()

    def test_airgapped_rejects_repo_version(self):
        # disable_update_check → the repo-version path is refused (upload only),
        # and _valid_target must never reach out to list releases.
        from unittest.mock import patch

        from core.models import DeploymentSettings
        s = DeploymentSettings.load()
        s.disable_update_check = True
        s.save()
        with patch("core.github.list_releases") as lr, \
             patch("core.upgrade._launch") as launch:
            r = self.client.post("/api/system/upgrade/",
                                  {"version": "v0.1.0"}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        lr.assert_not_called()
        launch.assert_not_called()

    def _bundle_install(self, **launch):
        """A POST on a bundle install, with only the launch replaced."""
        from unittest.mock import patch
        rel = [{"tag": "v99.0.0", "name": "99.0.0", "body": "", "published_at": None,
                "prerelease": False, "has_binary": False}]
        with patch("core.github.list_releases", return_value=rel), \
             patch("core.upgrade._is_git_install", return_value=False), \
             patch("core.upgrade._launch_command", **launch) as lc, \
             patch("core.upgrade._launch") as git_launch:
            r = self.client.post("/api/system/upgrade/",
                                  {"version": "v99.0.0"}, format="json")
        git_launch.assert_not_called()  # never use the git path on a bundle install
        return r, lc

    def test_bundle_install_leaves_the_download_to_the_unit(self):
        # No .git: the unit downloads the bundle (core/tests_upgrade_download.py).
        import json

        from core import upgrade
        r, lc = self._bundle_install(return_value="systemd-run")
        self.assertEqual(r.status_code, 200, r.content)
        cmd, owner, env = lc.call_args.args
        self.assertEqual(cmd[2:], ["upgrade_download", "v99.0.0"])
        self.assertEqual(env["DANBYTE_UPGRADE_TRIGGER"], "button")
        lock = json.loads(upgrade.LOCK_FILE.read_text())
        self.assertEqual((lock["owner"], lock["download"]), (owner, True))
        self.assertEqual(json.loads(upgrade.STATUS_FILE.read_text())["step"], "download")

    def test_a_launch_that_fails_surfaces_502(self):
        from core import upgrade
        r, _ = self._bundle_install(side_effect=RuntimeError("no systemd"))
        self.assertEqual(r.status_code, 502, r.content)
        self.assertIn("no systemd", r.json()["detail"])
        self.assertFalse(upgrade.LOCK_FILE.exists())

    def test_unexpected_launch_failure_is_not_echoed(self):
        import json

        from core import upgrade
        with self.assertLogs("danbyte.errors", "ERROR"):
            r, _ = self._bundle_install(side_effect=KeyError("release_repo_token"))
        self.assertEqual(r.status_code, 502, r.content)
        self.assertNotIn("release_repo_token", r.json()["detail"])
        self.assertIn("server log", r.json()["detail"])
        # the status file the Updates page polls says the same
        self.assertNotIn("release_repo_token", json.loads(upgrade.STATUS_FILE.read_text())["error"])
        self.assertFalse(upgrade.LOCK_FILE.exists())


class AutoUpgradeTests(APITestCase):
    def setUp(self):
        self.s = DeploymentSettings.load()

    def test_window_blank_is_always(self):
        from core.auto_upgrade import in_update_window
        self.s.update_window_days = ""
        self.s.update_window_start = ""
        self.s.update_window_end = ""
        self.assertTrue(in_update_window(self.s))

    def test_window_day_and_time(self):
        import datetime
        from unittest.mock import patch

        from core.auto_upgrade import in_update_window
        self.s.update_window_days = "sun"
        self.s.update_window_start = "02:00"
        self.s.update_window_end = "04:00"
        # A Sunday at 03:00 → inside; a Monday → outside.
        sun3 = datetime.datetime(2026, 7, 5, 3, 0)   # Sun
        mon3 = datetime.datetime(2026, 7, 6, 3, 0)   # Mon
        sun5 = datetime.datetime(2026, 7, 5, 5, 0)   # Sun, after window
        self.assertTrue(in_update_window(self.s, sun3))
        self.assertFalse(in_update_window(self.s, mon3))
        self.assertFalse(in_update_window(self.s, sun5))

    def test_window_needs_both_ends(self):
        """A start alone would be ignored, and updates would run any time."""
        admin = get_user_model().objects.create_superuser("window-admin", "", "x")
        self.client.force_authenticate(admin)
        url = "/api/deployment/email/"
        DeploymentSettings.objects.filter(pk=self.s.pk).update(
            update_window_start="", update_window_end="")
        r = self.client.put(url, {"update_window_start": "02:00"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(list(r.data), ["update_window_end"])
        r = self.client.put(
            url, {"update_window_start": "", "update_window_end": "04:00"}, format="json")
        self.assertEqual(list(r.data), ["update_window_start"])
        r = self.client.put(
            url, {"update_window_start": "02:00", "update_window_end": "04:00"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        # A half window from before does not stop other settings.
        DeploymentSettings.objects.filter(pk=self.s.pk).update(update_window_end="")
        r = self.client.put(url, {"hide_update_badge": True}, format="json")
        self.assertEqual(r.status_code, 200, r.data)

    def test_check_disabled(self):
        from core.auto_upgrade import check_and_upgrade
        self.s.auto_update_enabled = False
        self.s.save()
        self.assertEqual(check_and_upgrade()["skipped"], "disabled")

    def test_check_upgrades_when_newer(self):
        from unittest.mock import patch

        from core.auto_upgrade import check_and_upgrade
        self.s.auto_update_enabled = True
        self.s.update_window_days = ""
        self.s.update_window_start = ""
        self.s.update_window_end = ""
        self.s.save()
        rels = [{"tag": "v9.9.9", "name": "9.9.9", "body": "", "published_at": None,
                 "prerelease": False, "has_binary": False}]
        with patch("core.github.list_releases", return_value=rels), \
             patch("core.upgrade.start_upgrade") as up, \
             patch("core.upgrade._acquire_upgrade_lock", return_value="owner"), \
             patch("core.upgrade._upgrade_running", return_value=False):
            r = check_and_upgrade()
        self.assertEqual(r.get("upgrading"), "v9.9.9")
        up.assert_called_once_with("v9.9.9", "owner", trigger="auto", attempt=1)

    def test_a_failed_tag_is_not_retried_by_the_timer(self):
        from unittest.mock import patch

        from core.auto_upgrade import check_and_upgrade
        self.s.auto_update_enabled = True
        self.s.update_window_days = ""
        self.s.update_window_start = ""
        self.s.update_window_end = ""
        self.s.save()
        rels = [{"tag": "v9.9.9", "name": "9.9.9", "body": "", "published_at": None,
                 "prerelease": False, "has_binary": False}]
        failed = {"state": "failed", "step": "healthcheck", "version_to": "v9.9.9",
                  "error": "app did not come back healthy"}
        with patch("core.github.list_releases", return_value=rels), \
             patch("core.upgrade._read_status", return_value=failed), \
             patch("core.upgrade.start_upgrade") as up, \
             patch("core.upgrade._acquire_upgrade_lock", return_value="owner"), \
             patch("core.upgrade._upgrade_running", return_value=False):
            r = check_and_upgrade()
        self.assertEqual(r.get("skipped"), "failed_before")
        up.assert_not_called()
        # A newer tag than the one that failed is tried.
        failed["version_to"] = "v9.9.8"
        with patch("core.github.list_releases", return_value=rels), \
             patch("core.upgrade._read_status", return_value=failed), \
             patch("core.upgrade.start_upgrade") as up, \
             patch("core.upgrade._acquire_upgrade_lock", return_value="owner"), \
             patch("core.upgrade._upgrade_running", return_value=False):
            r = check_and_upgrade()
        self.assertEqual(r.get("upgrading"), "v9.9.9")

    def test_containerized_skips_auto_upgrade_before_any_fetch(self):
        """The scheduled tick never even reaches the repo in a container - it
        could only half-apply, so it doesn't try."""
        from unittest.mock import patch

        from core.auto_upgrade import check_and_upgrade
        self.s.auto_update_enabled = True
        self.s.save()
        with patch("core.version.deployment_method", return_value="docker"), \
             patch("core.github.list_releases") as lr, \
             patch("core.upgrade.start_upgrade") as up:
            r = check_and_upgrade()
        self.assertEqual(r, {"skipped": "containerized"})
        lr.assert_not_called()
        up.assert_not_called()

    def test_deployment_method_detection(self):
        import os
        from unittest.mock import patch

        from core.version import deployment_method, self_upgrade_supported
        with patch.dict(os.environ, {"DANBYTE_DEPLOYMENT": "docker"}):
            self.assertEqual(deployment_method(), "docker")
            self.assertFalse(self_upgrade_supported())
        with patch.dict(os.environ, {"DANBYTE_DEPLOYMENT": "systemd"}):
            self.assertEqual(deployment_method(), "systemd")
            self.assertTrue(self_upgrade_supported())
        # No marker + no container tell-tales → assume a normal host.
        with patch.dict(os.environ, {}, clear=False), \
             patch("os.path.exists", return_value=False):
            os.environ.pop("DANBYTE_DEPLOYMENT", None)
            self.assertEqual(deployment_method(), "systemd")

    def test_airgapped_skips_before_any_fetch(self):
        # disable_update_check must short-circuit even with auto-update ON, and
        # must never call list_releases (no outbound network on an airgapped box).
        from unittest.mock import patch

        from core.auto_upgrade import check_and_upgrade
        self.s.auto_update_enabled = True
        self.s.disable_update_check = True
        self.s.save()
        with patch("core.github.list_releases") as lr:
            r = check_and_upgrade()
        self.assertEqual(r["skipped"], "airgapped")
        lr.assert_not_called()


class SystemUpdatesAirgappedTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_updates_endpoint_no_fetch_when_airgapped(self):
        from unittest.mock import patch
        s = DeploymentSettings.load()
        s.disable_update_check = True
        s.save()
        self.client.force_login(self.admin)
        with patch("core.github.list_releases") as lr:
            r = self.client.get("/api/system/updates/")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertTrue(d["disabled"])
        self.assertEqual(d["releases"], [])
        self.assertFalse(d["update_available"])
        lr.assert_not_called()


class SystemInfoTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_info_is_instant_and_never_fetches_the_repo(self):
        # The info endpoint must render version + environment WITHOUT ever
        # contacting the release repo - that's what makes the version load
        # instantly even when the repo check is slow/failing/airgapped.
        from unittest.mock import patch

        self.client.force_login(self.admin)
        with patch("core.github.list_releases") as lr:
            r = self.client.get("/api/system/info/")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        for key in ("version", "python", "django", "postgres"):
            self.assertIn(key, d)
        self.assertTrue(d["python"])
        self.assertTrue(d["django"])
        lr.assert_not_called()

    def test_info_requires_manage(self):
        user = get_user_model().objects.create_user("plain", password="pw")
        self.client.force_login(user)
        r = self.client.get("/api/system/info/")
        self.assertEqual(r.status_code, 403)


class UpgradeCancelTests(APITestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def test_cancel_clears_a_stuck_lock(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        self.client.force_login(self.admin)
        with tempfile.TemporaryDirectory() as d:
            lock = Path(d) / ".upgrade.lock"
            guard = Path(d) / ".upgrade.lock.guard"
            status = Path(d) / ".upgrade-status.json"
            bundle = Path(d) / ".upgrade-bundle.tar.gz"
            # A stale lock from an interrupted detached upgrade whose child
            # process is long gone (pid can't match anything alive).
            lock.write_text(json.dumps({
                "owner": "stale", "phase": "running", "via": "detached",
                "child_pid": 2 ** 31 - 1,
            }))
            status.write_text(json.dumps({"state": "running", "step": "deploy"}))
            with patch.multiple(
                "core.upgrade",
                LOCK_FILE=lock, LOCK_GUARD_FILE=guard,
                STATUS_FILE=status, BUNDLE_UPLOAD=bundle,
            ):
                r = self.client.post("/api/system/upgrade/cancel/")
            self.assertEqual(r.status_code, 200, r.content)
            self.assertTrue(r.json()["cleared"])
            self.assertTrue(r.json()["had_lock"])
            self.assertFalse(lock.exists())
            self.assertFalse(status.exists())

    def test_cancel_refuses_while_an_upgrade_is_unrecovered(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        self.client.force_login(self.admin)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / ".danbyte-upgrade"
            root.mkdir()
            (root / "active").write_text("WORK=/x\n")
            status = Path(d) / ".upgrade-status.json"
            status.write_text('{"state": "running", "step": "migrate"}')
            with patch.multiple("core.upgrade", UPGRADE_ROOTS=(root,), STATUS_FILE=status):
                r = self.client.post("/api/system/upgrade/cancel/")
            self.assertEqual(r.status_code, 409, r.content)
            self.assertIn("danbyte-admin upgrade recover", r.json()["detail"])
            self.assertTrue(status.exists())

    def test_cancel_requires_manage(self):
        user = get_user_model().objects.create_user("plain", password="pw")
        self.client.force_login(user)
        r = self.client.post("/api/system/upgrade/cancel/")
        self.assertEqual(r.status_code, 403)


def _png_bytes() -> bytes:
    """Smallest valid PNG Pillow will open (a 1×1 image)."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGBA", (1, 1), (0, 0, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


class DeploymentFaviconApiTests(APITestCase):
    URL = "/api/deployment/favicon/"

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )

    def _upload(self, data: bytes, name="fav.png", ctype="image/png"):
        from django.core.files.uploadedfile import SimpleUploadedFile

        return self.client.post(
            self.URL,
            {"favicon": SimpleUploadedFile(name, data, content_type=ctype)},
            format="multipart",
        )

    def test_requires_manage_permission(self):
        reader = get_user_model().objects.create_user("reader", "r@acme.com", "pw")
        self.client.force_login(reader)
        self.assertEqual(self._upload(_png_bytes()).status_code, 403)

    def test_default_favicon_url_is_null(self):
        self.client.force_login(self.admin)
        r = self.client.get("/api/deployment/email/")
        self.assertIsNone(r.json()["favicon_url"])

    def test_upload_sets_favicon_and_me_exposes_it(self):
        self.client.force_login(self.admin)
        r = self._upload(_png_bytes())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["favicon_url"])
        # The SPA reads the favicon from /api/me/.
        me = self.client.get("/api/me/").json()
        self.assertTrue(me["favicon_url"])
        DeploymentSettings.load().favicon.delete(save=False)

    def test_non_image_rejected(self):
        self.client.force_login(self.admin)
        r = self._upload(b"not really an image", name="x.png")
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(DeploymentSettings.load().favicon.name or None)

    def test_svg_rejected(self):
        # SVG must not land on the media origin (script-in-SVG stored XSS).
        self.client.force_login(self.admin)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>'
        r = self._upload(svg, name="x.svg", ctype="image/svg+xml")
        self.assertEqual(r.status_code, 400)

    def test_delete_clears_favicon(self):
        self.client.force_login(self.admin)
        self._upload(_png_bytes())
        r = self.client.delete(self.URL)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["favicon_url"])
        self.assertFalse(DeploymentSettings.load().favicon)


@override_settings(ALLOWED_HOSTS=["danbyte.test"])
class BrandingUrlPortTests(APITestCase):
    """Behind nginx on a non-443 port (Docker's 8443) the branding URLs keep
    working: same-origin paths, never an absolute URL that drops the port
    (#557)."""

    HOST = "danbyte.test:8443"

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            "admin", "admin@acme.com", "pw"
        )
        ds = DeploymentSettings.load()
        ds.favicon.name = "branding/f.png"
        ds.login_logo.name = "branding/logo.png"
        ds.save()

    def _check(self, body):
        self.assertEqual(body["favicon_url"], "/media/branding/f.png")
        self.assertEqual(body["login_logo_url"], "/media/branding/logo.png")

    def test_me_before_sign_in(self):
        self._check(self.client.get("/api/me/", HTTP_HOST=self.HOST).json())

    def test_me_signed_in(self):
        self.client.force_login(self.admin)
        self._check(self.client.get("/api/me/", HTTP_HOST=self.HOST).json())

    def test_deployment_settings(self):
        self.client.force_login(self.admin)
        self._check(self.client.get("/api/deployment/email/", HTTP_HOST=self.HOST).json())


class HealthApiTests(APITestCase):
    def test_health_is_public_and_reports_version(self):
        # No auth - a load balancer / install-smoke hits it anonymously.
        r = self.client.get("/api/health/")
        self.assertEqual(r.status_code, 200, r.content)
        d = r.json()
        self.assertEqual(d["status"], "ok")
        self.assertTrue(d["database"])
        self.assertIn("version", d)


class MigrationDriftTests(TestCase):
    """#45: applied migrations the running code does not ship are surfaced."""

    def setUp(self):
        # The per-process cache would otherwise serve a stale answer across
        # tests (and that's its job in production).
        from core import version

        version._drift_cache = None

    def tearDown(self):
        from django.db.migrations.recorder import MigrationRecorder

        MigrationRecorder.Migration.objects.filter(
            name__startswith="9999_"
        ).delete()

    def test_clean_database_reports_no_drift(self):
        from core.version import migration_drift

        self.assertEqual(migration_drift(), [])

    def test_unknown_applied_migration_is_flagged(self):
        from django.db.migrations.recorder import MigrationRecorder

        from core.version import migration_drift

        MigrationRecorder.Migration.objects.create(
            app="api", name="9999_from_the_future"
        )
        self.assertIn("api.9999_from_the_future", migration_drift())

    def test_uninstalled_apps_are_ignored(self):
        from django.db.migrations.recorder import MigrationRecorder

        from core.version import migration_drift

        row = MigrationRecorder.Migration.objects.create(
            app="app_that_was_removed", name="0001_initial"
        )
        try:
            self.assertEqual(migration_drift(), [])
        finally:
            row.delete()

    def test_system_info_carries_the_drift(self):
        from core.version import system_info

        self.assertEqual(system_info()["migration_drift"], [])


class HealthProbeTests(SimpleTestCase):
    """The upgrader probes /api/health/ over plain HTTP on the app port; on an
    HTTPS deployment that must answer, not redirect."""

    def test_health_is_exempt_from_the_https_redirect(self):
        from django.http import HttpResponse
        from django.middleware.security import SecurityMiddleware
        from django.test import RequestFactory

        with override_settings(SECURE_SSL_REDIRECT=True):
            mw = SecurityMiddleware(lambda r: HttpResponse())
            rf = RequestFactory()
            self.assertIsNone(mw.process_request(rf.get("/api/health/")))
            self.assertIsNone(mw.process_request(rf.get("/.well-known/acme-challenge/x")))
            self.assertEqual(mw.process_request(rf.get("/api/version/")).status_code, 301)


class DbBehindCodeTests(SimpleTestCase):
    """The mirror of code_behind_db: new code on a database that never ran
    its migrations is reported by the health probe and the system info."""

    databases = {"default"}

    def test_health_names_pending_migrations(self):
        from unittest.mock import patch

        from django.test import Client

        c = Client()
        body = c.get("/api/health/").json()
        self.assertFalse(body["db_behind_code"])
        with patch("core.version.pending_migrations", return_value=["api.0170_ipaddress_mask_length"]):
            body = c.get("/api/health/").json()
        self.assertTrue(body["db_behind_code"])
        self.assertEqual(body["status"], "degraded")

    def test_system_info_lists_them(self):
        from core.version import pending_migrations, system_info

        self.assertEqual(pending_migrations(), [])
        self.assertIn("pending_migrations", system_info())

    def fresh_probe(self):
        from core import version

        version._pending_cache = None
        version._unreadable_logged = False
        self.addCleanup(setattr, version, "_pending_cache", None)
        return version

    def test_migration_files_that_do_not_load_are_not_nothing_pending(self):
        # A failed upgrade's rollback left a migration of the newer release
        # behind; it needs a callable this code lacks, so migrate fails.
        from unittest.mock import patch

        from django.db.migrations.loader import MigrationLoader
        from django.test import Client

        version = self.fresh_probe()

        def broken(loader):
            raise AttributeError("module 'monitoring.models' has no attribute 'default_burn_alerts'")

        with patch.object(MigrationLoader, "build_graph", broken), \
                self.assertLogs("core.version", "ERROR"):
            pending = version.pending_migrations()
            r = Client().get("/api/health/")
        self.assertEqual(len(pending), 1)
        self.assertIn("cannot be loaded", pending[0])
        self.assertIn("default_burn_alerts", pending[0])
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["db_behind_code"])
        self.assertEqual(r.json()["status"], "degraded")
        # repaired: the next probe reads clean (the marker is never cached)
        self.assertEqual(version.pending_migrations(), [])

    def test_a_database_that_does_not_answer_is_not_a_broken_tree(self):
        from unittest.mock import patch

        from django.db import OperationalError
        from django.db.migrations.loader import MigrationLoader

        version = self.fresh_probe()
        real = MigrationLoader.build_graph

        def db_down(loader):
            if loader.connection is not None:
                raise OperationalError("connection refused")
            return real(loader)

        with patch.object(MigrationLoader, "build_graph", db_down):
            self.assertEqual(version.pending_migrations(), [])


class MigrationProbeCacheTests(TestCase):
    """The health probe's migration answers are cached per process, but only
    while the migration state reads the same: a migrate or a restore by
    another process shows on the next probe, not a minute later."""

    def setUp(self):
        from core import version

        for name in ("_pending_cache", "_drift_cache"):
            setattr(version, name, None)
            self.addCleanup(setattr, version, name, None)

    def last_applied(self):
        from django.db.migrations.recorder import MigrationRecorder

        return MigrationRecorder.Migration.objects.filter(app="core").order_by("-id").first()

    def test_health_turns_degraded_and_back_as_the_database_changes(self):
        from django.test import Client

        c = Client()
        self.assertEqual(c.get("/api/health/").json()["status"], "ok")
        row = self.last_applied()
        name, applied = row.name, row.applied
        row.delete()  # as a restore of an older database would
        body = c.get("/api/health/").json()
        self.assertEqual(body["status"], "degraded")
        self.assertTrue(body["db_behind_code"])
        from django.db.migrations.recorder import MigrationRecorder

        MigrationRecorder.Migration.objects.create(app="core", name=name, applied=applied)
        body = c.get("/api/health/").json()   # the migrate ran
        self.assertEqual(body["status"], "ok")
        self.assertFalse(body["db_behind_code"])

    def test_drift_shows_as_soon_as_the_database_moves_past_the_code(self):
        from django.db.migrations.recorder import MigrationRecorder

        from core.version import migration_drift

        self.assertEqual(migration_drift(), [])
        MigrationRecorder.Migration.objects.create(app="core", name="9999_from_the_future")
        self.assertEqual(migration_drift(), ["core.9999_from_the_future"])

    def test_an_unchanged_state_reuses_the_answer(self):
        from unittest.mock import patch

        from django.db.migrations import loader as loader_mod

        from core import version

        builds = []

        class Counting(loader_mod.MigrationLoader):
            def __init__(self, *a, **kw):
                builds.append(1)
                super().__init__(*a, **kw)

        self.assertEqual(version.pending_migrations(), [])
        with patch.object(loader_mod, "MigrationLoader", Counting):
            self.assertEqual(version.pending_migrations(), [])
            self.assertEqual(builds, [])
            # Another tree's migration folders are another state.
            with patch.object(version, "migration_state", return_value=("other",)):
                self.assertEqual(version.pending_migrations(), [])
            self.assertEqual(len(builds), 1)

    def test_the_answer_still_expires(self):
        from core import version

        self.assertEqual(version.pending_migrations(), [])
        stamp, state, _ = version._pending_cache
        version._pending_cache = (stamp - version._PROBE_TTL, state, ["core.stale"])
        self.assertEqual(version.pending_migrations(), [])


class StaticFileModesTests(SimpleTestCase):
    """nginx serves /static/ from disk as another user: collectstatic must
    write world-readable files even though uploads stay private (#227)."""

    def test_collectstatic_writes_files_the_web_server_can_read(self):
        import os
        import shutil
        import stat
        import tempfile

        from django.core.files.storage import default_storage
        from django.core.management import call_command

        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        old = os.umask(0o077)
        try:
            with override_settings(STATIC_ROOT=root):
                call_command("collectstatic", interactive=False, verbosity=0)
        finally:
            os.umask(old)
        css = os.path.join(root, "admin", "css", "base.css")
        self.assertEqual(stat.S_IMODE(os.stat(css).st_mode), 0o644)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(css)).st_mode), 0o755)
        # uploads keep their private modes
        self.assertEqual(default_storage.file_permissions_mode, 0o640)
        self.assertEqual(default_storage.directory_permissions_mode, 0o750)

    def test_every_script_that_collects_opens_what_was_there(self):
        # collectstatic skips unchanged files, so copies an earlier release
        # wrote 0640 stay closed unless the caller opens them afterwards.
        from pathlib import Path

        from django.conf import settings

        for rel in ("scripts/install.sh", "scripts/build-release.sh",
                    "scripts/upgrade/stage.sh", "deploy/docker/entrypoint.sh"):
            text = (Path(settings.BASE_DIR) / rel).read_text()
            collect = text.index("manage.py collectstatic")
            self.assertGreater(text.find("chmod -R u=rwX,go=rX", collect), collect, rel)


class InstallerDatabasePassword(TestCase):
    """The installer gives PostgreSQL the password on stdin: sudo writes the
    arguments of a command to the system log."""

    text = (Path(settings.BASE_DIR) / "scripts" / "install.sh").read_text()

    def test_no_password_on_a_command_line(self):
        for line in self.text.replace("\\\n", " ").splitlines():
            for part in line.split("|"):
                if re.search(r"\b(sudo|as_user)\b", part):
                    self.assertNotRegex(part, r"\$\{?\w*(PASSWORD|SECRET)", line)

    def test_any_password_arrives_as_it_is(self):
        from django.db import connection

        func = re.search(r"^pg_role_sql\(\) \{.*?^\}", self.text, re.M | re.S).group()
        conn = connection.settings_dict
        env = {**os.environ, "PGPASSWORD": conn["PASSWORD"], "PGCLIENTENCODING": "UTF8"}
        for value in ("Ab3", "it's", "a\\b\\'c", "x'; SELECT 1; --", ":pw $HOME `id` \"q\""):
            sql = subprocess.run(
                ["bash", "-c", func + "\npg_role_sql"], check=True, capture_output=True,
                text=True, env={**os.environ, "DB_PASSWORD": value}).stdout
            head, create = sql.splitlines()
            self.assertEqual(create, "CREATE ROLE danbyte LOGIN PASSWORD :'pw';")
            out = subprocess.run(
                ["psql", "-XqAt", "-v", "ON_ERROR_STOP=1", "-h", conn["HOST"] or "localhost",
                 "-p", str(conn["PORT"] or 5432), "-U", conn["USER"], conn["NAME"]],
                input=f"{head}\nSELECT :'pw';\n", check=True, capture_output=True, text=True,
                env=env).stdout
            self.assertEqual(out.rstrip("\n"), value)
