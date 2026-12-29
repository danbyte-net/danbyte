"""The download of a release on a bundle install (core/upgrade_download.py):
against a local HTTP server that is slow, drops, lies or has no Range, and as
the real process that becomes the bundle launcher."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import httpx
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from core import github, upgrade, upgrade_download

TAG = "v99.1.0"
NAME = "danbyte-99.1.0-linux-x86_64.tar.gz"
REPO = "https://github.com/acme/danbyte"
BODY = os.urandom(3_000_000)


def setUpModule():
    """No test here asks GitHub for the security advisories."""
    from unittest import mock

    patcher = mock.patch("core.advisories.fetch", return_value=[])
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


class ReleaseServer:
    """The release API and its files. ``script`` has one entry for each
    request of the bundle; the last one repeats."""

    def __init__(self, body: bytes = BODY):
        self.body = body
        self.etag = '"one"'
        self.last_modified = ""
        self.sha = hashlib.sha256(body).hexdigest()
        self.has_sha = True
        self.has_bundle = True
        self.ranges = True
        self.size = None
        self.script: list[dict] = [{}]
        self.redirect_to = ""
        self.asked: list[dict] = []        # headers of each bundle request
        self.paths: list[tuple[str, dict]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.paths.append((self.path, dict(self.headers)))
                try:
                    outer.answer(self)
                except (BrokenPipeError, ConnectionResetError):
                    self.close_connection = True

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, args=(0.05,), daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    @staticmethod
    def send(h, code: int, body: bytes = b"", **headers):
        h.send_response(code)
        for k, v in headers.items():
            h.send_header(k.replace("_", "-"), v)
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)

    def answer(self, h):
        if h.path.startswith("/repos/"):
            assets = []
            if self.has_bundle:
                assets.append({"name": NAME, "size": self.size or len(self.body)})
            if self.has_sha:
                assets.append({"name": f"{NAME}.sha256", "size": 80})
            for i, a in enumerate(assets):
                a["browser_download_url"] = f"{self.url}/dl/{a['name']}"
                a["url"] = f"{self.url}/assets/{i}"
            if not h.path.endswith(f"/{TAG}"):
                return self.send(h, 404)
            return self.send(h, 200, json.dumps({"assets": assets}).encode())
        if h.path.endswith(".sha256") or h.path == "/assets/1":
            return self.send(h, 200, f"{self.sha}  {NAME}\n".encode())
        if self.redirect_to and h.path != "/file":
            return self.send(h, 302, Location=f"{self.redirect_to}/file")
        self.asked.append(dict(h.headers))
        do = self.script[min(len(self.asked), len(self.script)) - 1]
        if "before" in do:
            do["before"]()
        if "code" in do:
            return self.send(h, do["code"])
        body, start, code = self.body, 0, 200
        m = re.match(r"bytes=(\d+)-", h.headers.get("Range", ""))
        if m and self.ranges and h.headers.get("If-Range") in (self.etag, self.last_modified):
            start, code = int(m.group(1)), 206
        h.send_response(code)
        if code == 206:
            h.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
        if self.etag:
            h.send_header("ETag", self.etag)
        if self.last_modified:
            h.send_header("Last-Modified", self.last_modified)
        h.send_header("Content-Length", str(len(body) - start))
        h.end_headers()
        part = body[start:start + do["drop"]] if "drop" in do else body[start:]
        step = do.get("step", 1 << 16)
        for i in range(0, len(part), step):
            h.wfile.write(part[i:i + step])
            if do.get("pause"):
                time.sleep(do["pause"])
        h.wfile.flush()
        if do.get("silent"):
            time.sleep(do["silent"])
        if "drop" in do:
            h.close_connection = True


class Files:
    """The upgrade's files in a temp dir, and a server."""

    def make_files(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = {
            "LOCK_FILE": self.root / ".upgrade.lock",
            "LOCK_GUARD_FILE": self.root / ".upgrade.lock.guard",
            "STATUS_FILE": self.root / ".upgrade-status.json",
            "BUNDLE_UPLOAD": self.root / ".upgrade-bundle.tar.gz",
            "BUNDLE_PART": self.root / ".upgrade-bundle.tar.gz.part",
            "BUNDLE_PART_INFO": self.root / ".upgrade-bundle.tar.gz.part.json",
            "UPGRADE_ROOTS": (self.root / ".danbyte-upgrade",),
        }
        for name, path in self.paths.items():
            self.use(patch.object(upgrade, name, path))
        self.server = ReleaseServer()
        self.addCleanup(self.server.close)
        self.use(patch.object(github, "API", self.server.url))
        self.token = ""
        self.use(patch.object(upgrade_download, "_source", lambda: (REPO, self.token)))
        self.use(patch.object(upgrade_download, "RETRY_WAITS", (0.01,) * 5))

    def use(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def status(self) -> dict:
        return json.loads(upgrade.STATUS_FILE.read_text())


class FetchTests(Files, SimpleTestCase):
    def setUp(self):
        self.make_files()
        self.seen: list[tuple[int, int, bool]] = []

    def fetch(self) -> Path:
        return upgrade_download.fetch(
            TAG, lambda done, total, retrying=False, force=False:
            self.seen.append((done, total, retrying)))

    def fails(self) -> str:
        with patch("core.upgrade_download.log"), \
                self.assertRaises(upgrade_download.DownloadError) as ctx:
            self.fetch()
        return str(ctx.exception)

    def test_the_whole_file_checked_and_nothing_left_beside_it(self):
        path = self.fetch()
        self.assertEqual(path.read_bytes(), BODY)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), [path.name])
        self.assertEqual(self.seen[0][:2], (0, len(BODY)))
        self.assertEqual(self.seen[-1][:2], (len(BODY), len(BODY)))

    def test_a_drop_goes_on_where_it_stopped(self):
        self.server.script = [{"drop": 1_200_000}, {"drop": 1_100_000}, {}]
        with self.assertLogs("core.upgrade_download", "WARNING"):
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertEqual([a.get("Range") for a in self.server.asked],
                         [None, "bytes=1200000-", "bytes=2300000-"])
        self.assertEqual(self.server.asked[1]["If-Range"], '"one"')
        self.assertIn((1_200_000, len(BODY), True), self.seen)

    def test_a_date_does_when_there_is_no_etag(self):
        self.server.etag = 'W/"weak"'
        self.server.last_modified = "Thu, 24 Dec 2026 10:00:00 GMT"
        self.server.script = [{"drop": 1_200_000}, {}]
        with self.assertLogs("core.upgrade_download", "WARNING"):
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertEqual(self.server.asked[1]["Range"], "bytes=1200000-")
        self.assertEqual(self.server.asked[1]["If-Range"], self.server.last_modified)

    def test_a_server_without_ranges_starts_over(self):
        self.server.ranges = False
        self.server.script = [{"drop": 1_200_000}, {}]
        with self.assertLogs("core.upgrade_download", "WARNING"):
            self.assertEqual(self.fetch().read_bytes(), BODY)

    def test_without_ranges_a_line_that_keeps_dropping_ends(self):
        self.server.ranges = False
        self.server.script = [{"drop": 2_000_000}]
        self.assertEqual(self.fails(), "The connection was lost.")
        self.assertEqual(len(self.server.asked), 6)

    def test_a_server_that_names_no_version_of_the_file_starts_over(self):
        self.server.etag = ""
        self.server.script = [{"drop": 1_200_000}, {}]
        with self.assertLogs("core.upgrade_download", "WARNING"):
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertNotIn("Range", self.server.asked[1])

    def test_tries_that_get_further_do_not_use_up_the_retries(self):
        with patch.object(upgrade_download, "STEP", 100_000), \
                self.assertLogs("core.upgrade_download", "WARNING"):
            self.server.script = [{"drop": 200_000}]
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertEqual(len(self.server.asked), 15)

    def test_a_file_replaced_during_the_download(self):
        new = os.urandom(len(BODY))

        def replace():
            self.server.body, self.server.etag = new, '"two"'
            self.server.sha = hashlib.sha256(new).hexdigest()

        self.server.script = [{"drop": 1_200_000}, {"before": replace}]
        with self.assertLogs("core.upgrade_download", "WARNING"), \
                self.assertRaises(upgrade_download.DownloadError):
            self.fetch()
        # Never a mix of the two files; the next start takes the new one.
        self.assertFalse(upgrade.BUNDLE_PART.exists())
        self.assertEqual(self.fetch().read_bytes(), new)

    def test_a_file_of_another_size_is_looked_up_again(self):
        def replace():
            self.server.body, self.server.size = BODY[:-7], None
            self.server.sha = hashlib.sha256(BODY[:-7]).hexdigest()

        self.server.script = [{"before": replace}, {}]
        self.assertEqual(self.fetch().read_bytes(), BODY[:-7])

    def test_silence_is_a_lost_connection(self):
        self.server.script = [{"drop": 1_200_000, "silent": 3}, {}]
        with patch.object(upgrade_download, "TIMEOUT", httpx.Timeout(0.3)), \
                self.assertLogs("core.upgrade_download", "WARNING"):
            began = time.monotonic()
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertLess(time.monotonic() - began, 2)

    def test_lasting_silence_says_so_and_keeps_the_part(self):
        self.server.script = [{"drop": 1_200_000, "silent": 1}, {"drop": 0, "silent": 1}]
        with patch.object(upgrade_download, "TIMEOUT", httpx.Timeout(0.2)):
            self.assertEqual(self.fails(), "The server sent no data for 0.2 seconds.")
        self.assertEqual(upgrade.BUNDLE_PART.stat().st_size, 1_200_000)
        # the next upgrade goes on from there
        self.server.script, self.server.asked = [{}], []
        self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertEqual(self.server.asked[0]["Range"], "bytes=1200000-")

    def test_a_slow_line_has_no_limit(self):
        self.assertIsNone(re.search(r"total|deadline", repr(upgrade_download.TIMEOUT)))
        self.server.script = [{"step": 200_000, "pause": 0.1}]
        with patch.object(upgrade_download, "TIMEOUT", httpx.Timeout(0.5)):
            began = time.monotonic()
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertGreater(time.monotonic() - began, 1)

    def test_a_wrong_checksum_is_refused_and_the_file_removed(self):
        self.server.sha = "0" * 64
        self.assertIn("damaged", self.fails())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_no_checksum_downloads_nothing(self):
        self.server.has_sha = False
        self.assertIn("no published checksum", self.fails())
        self.server.has_sha, self.server.sha = True, "not a checksum"
        self.assertIn("can't be read", self.fails())
        self.assertEqual(self.server.asked, [])

    def test_no_bundle_and_no_release(self):
        self.server.has_bundle = False
        self.assertIn("no bundle", self.fails())
        with self.assertRaises(upgrade_download.DownloadError) as ctx:
            upgrade_download.fetch("v99.2.0", lambda *a, **k: None)
        self.assertIn("not a release", str(ctx.exception))

    def test_an_older_release_is_refused_before_anything_is_asked(self):
        with self.assertRaises(upgrade_download.DownloadError) as ctx:
            upgrade_download.fetch("v0.1.0", lambda *a, **k: None)
        self.assertIn("can't go back", str(ctx.exception))
        self.assertEqual(self.server.paths, [])

    def test_too_little_disk_space_says_how_much_is_needed(self):
        Usage = namedtuple("Usage", "total used free")
        with patch.object(upgrade_download.shutil, "disk_usage",
                          return_value=Usage(10**12, 0, 5_000_000)):
            said = self.fails()
        self.assertEqual(said, "Not enough free disk space: 5 MB free, 12 MB needed to download "
                               "and unpack the release.")
        self.assertEqual(self.server.asked, [])

    def test_a_disk_that_fills_up_is_not_filled_further(self):
        real = open

        def full(path, mode="r", *a, **k):
            f = real(path, mode, *a, **k)
            if mode == "ab":
                f.close()
                f = real("/dev/full", "ab", buffering=0)
            return f

        with patch("builtins.open", side_effect=full):
            self.assertIn("disk became full", self.fails())
        self.assertFalse(upgrade.BUNDLE_PART.exists())

    def test_a_bundle_kept_from_a_failed_upgrade_is_used_again(self):
        upgrade.BUNDLE_UPLOAD.write_bytes(BODY)
        self.fetch()
        self.assertEqual(self.server.asked, [])
        upgrade.BUNDLE_UPLOAD.write_bytes(BODY[::-1])
        self.assertEqual(self.fetch().read_bytes(), BODY)

    def test_the_part_of_another_release_is_not_continued(self):
        upgrade.BUNDLE_PART.write_bytes(b"x" * 500)
        upgrade.BUNDLE_PART_INFO.write_text(json.dumps(
            {"version": "v99.0.0", "name": NAME, "size": len(BODY), "sha256": self.server.sha,
             "validator": '"one"'}))
        self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertNotIn("Range", self.server.asked[0])

    def test_a_server_error_is_tried_again_and_a_refusal_is_not(self):
        self.server.script = [{"code": 503}, {}]
        with self.assertLogs("core.upgrade_download", "WARNING"):
            self.fetch()
        upgrade.BUNDLE_UPLOAD.unlink()
        self.server.script, self.server.asked = [{"code": 403}], []
        with self.assertRaises(upgrade_download.DownloadError) as ctx:
            self.fetch()
        self.assertIn("refused the download", str(ctx.exception))
        self.assertEqual(len(self.server.asked), 1)

    def test_the_token_stays_with_the_release_source(self):
        self.token = "s3cret-token"
        store = ReleaseServer()
        self.addCleanup(store.close)
        # another host than the API's 127.0.0.1
        self.server.redirect_to = store.url.replace("127.0.0.1", "localhost")
        store.script = [{"drop": 1_200_000}, {}]
        with self.assertLogs("core.upgrade_download", "WARNING") as logs:
            self.assertEqual(self.fetch().read_bytes(), BODY)
        self.assertTrue(self.server.paths)
        for path, headers in self.server.paths:
            self.assertEqual(headers.get("Authorization"), "Bearer s3cret-token", path)
        self.assertEqual(self.server.paths[-1][1]["Accept"], "application/octet-stream")
        self.assertEqual(len(store.paths), 2)
        for _, headers in store.paths:
            self.assertNotIn("Authorization", headers)
        self.assertEqual(store.asked[1]["Range"], "bytes=1200000-")
        self.assertNotIn("s3cret", str(logs.output))
        self.assertNotIn(b"s3cret", b"".join(p.read_bytes() for p in self.root.iterdir()))

    def test_the_token_is_not_sent_to_an_address_outside_the_api(self):
        self.assertEqual(upgrade_download._headers("https://evil.example.test/x", "t"), {})


class NoInternetTests(APITestCase):
    def test_a_server_without_internet_asks_nobody(self):
        from core.models import DeploymentSettings

        dep = DeploymentSettings.load()
        dep.disable_update_check = True
        dep.save()
        with patch("core.github.list_releases") as releases:
            with self.assertRaises(upgrade_download.DownloadError):
                upgrade_download._source()
            with self.assertRaises(RuntimeError) as ctx:
                upgrade.find_release()
        self.assertIn("no internet access", str(ctx.exception))
        releases.assert_not_called()


CHILD = """
import sys
from pathlib import Path
import django
django.setup()
import httpx
from core import github, upgrade, upgrade_download
root = Path(sys.argv[1])
for name in ("LOCK_FILE", "LOCK_GUARD_FILE", "STATUS_FILE", "BUNDLE_UPLOAD", "BUNDLE_PART",
             "BUNDLE_PART_INFO"):
    setattr(upgrade, name, root / getattr(upgrade, name).name)
upgrade.UPGRADE_ROOTS = (root / ".danbyte-upgrade",)
upgrade.BUNDLE_SCRIPT = root / "launcher.sh"
github.API = sys.argv[2]
upgrade_download._source = lambda: ("https://github.com/acme/danbyte", "s3cret-token")
upgrade_download.RETRY_WAITS = (0.1,) * 5
upgrade_download.STATUS_SECONDS = 0.05
from django.core.management import call_command
call_command("upgrade_download", sys.argv[3])
"""

LAUNCHER = """\
#!/bin/sh
env >"$DANBYTE_DIR/launcher.env"
printf '%s\\n' "$$" "$@" >"$DANBYTE_DIR/launcher.args"
printf '{"state":"running","step":"preflight","pct":31}' >"$DANBYTE_DIR/status.new"
mv "$DANBYTE_DIR/status.new" "$DANBYTE_DIR/.upgrade-status.json"
sleep 60
"""


class ProcessTests(Files, APITestCase):
    """The API, the lock and the real process, with only systemd replaced."""

    def setUp(self):
        self.make_files()
        self.admin = get_user_model().objects.create_superuser("admin", "a@example.test", "pw")
        self.client.force_login(self.admin)
        (self.root / "launcher.sh").write_text(LAUNCHER)
        self.child: subprocess.Popen | None = None
        self.launches: list[list[str]] = []
        release = {"tag": TAG, "name": TAG, "body": "", "published_at": None, "prerelease": False}
        self.use(patch("core.github.list_releases", return_value=[release]))
        self.use(patch.object(upgrade, "_is_git_install", return_value=False))
        self.use(patch("core.version.self_upgrade_supported", return_value=True))
        self.use(patch.object(upgrade, "_systemd_run", self.systemd_run))
        self.use(patch.object(upgrade, "_systemd_unit_active", self.unit_active))
        self.addCleanup(self.kill)

    def systemd_run(self, cmd, env, extra_env, *, on_failure=True):
        self.launches.append(cmd)
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
        # What settings reads from .env on a server.
        for k in ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT", "DJANGO_SECRET_KEY",
                  "MONITORING_SECRET_KEY", "ALLOWED_HOSTS", "DEBUG", "REDIS_URL"):
            if k in os.environ:
                env[k] = os.environ[k]
        env |= {"DJANGO_SETTINGS_MODULE": "danbyte.settings", "DANBYTE_DIR": str(self.root),
                "PYTHONPATH": str(settings.BASE_DIR), **(extra_env or {})}
        self.child = subprocess.Popen(
            [sys.executable, "-c", CHILD, str(self.root), self.server.url, cmd[-1]],
            env=env, cwd=self.root, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def unit_active(self):
        return self.child is not None and self.child.poll() is None

    def kill(self):
        if self.child is not None:
            try:
                os.killpg(self.child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            self.child.wait(5)

    def start(self):
        return self.client.post("/api/system/upgrade/", {"version": TAG}, format="json")

    def poll(self) -> dict:
        r = self.client.get("/api/system/upgrade/status/")
        self.assertEqual(r.status_code, 200)
        return r.json()

    def until(self, test, seconds=30) -> dict:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            st = self.poll()
            if test(st):
                return st
            time.sleep(0.05)
        raise AssertionError(f"timed out at {st}")

    @staticmethod
    def downloading(st):
        return st["step"] == "download" and (st.get("download") or {}).get("done", 0) > 100_000

    def slow(self):
        self.server.script = [{"step": 60_000, "pause": 0.1}]

    def test_the_button_answers_at_once_and_the_process_becomes_the_launcher(self):
        self.slow()
        began = time.monotonic()
        r = self.start()
        self.assertEqual(r.status_code, 200, r.content)
        self.assertLess(time.monotonic() - began, 2)
        self.assertEqual(self.launches[0][1:], [str(settings.BASE_DIR / "manage.py"),
                                                "upgrade_download", TAG])
        self.assertNotIn("s3cret", str(self.launches))
        st = self.poll()
        self.assertEqual((st["state"], st["step"], st["pct"], st["active"]),
                         ("running", "download", 0, True))
        pcts, st = [], self.until(self.downloading)
        self.assertEqual(st["download"]["total"], len(BODY))
        self.assertTrue(st["can_cancel"])
        # A second press and the timer wait for it, whatever the web service does.
        self.assertEqual(self.start().status_code, 409)
        from core.auto_upgrade import check_and_upgrade
        from core.models import DeploymentSettings
        dep = DeploymentSettings.load()
        dep.auto_update_enabled = True
        dep.save()
        self.assertEqual(check_and_upgrade()["skipped"], "already_running")

        def later(s):
            pcts.append(s["pct"])
            return s["step"] == "preflight"

        st = self.until(later)
        self.assertEqual(pcts, sorted(pcts))
        self.assertFalse(st["can_cancel"])
        self.assertTrue(st["active"])
        args = (self.root / "launcher.args").read_text().split("\n")
        # The same process, so the unit, the PID and the lock stay valid.
        self.assertEqual(args[0], str(self.child.pid))
        self.assertEqual(args[1:4], [str(upgrade.BUNDLE_UPLOAD), "--version", TAG])
        env = (self.root / "launcher.env").read_text()
        self.assertIn("DANBYTE_UPGRADE_TRIGGER=button\n", env)
        self.assertIn("DANBYTE_UPGRADE_PCT_BASE=30\n", env)
        self.assertNotIn("s3cret", env)
        self.assertEqual(self.client.post("/api/system/upgrade/cancel/").status_code, 409)
        self.assertEqual(self.start().status_code, 409)

    def test_a_killed_download_is_failed_at_once_and_can_start_again(self):
        self.slow()
        self.start()
        self.until(self.downloading)
        os.kill(self.child.pid, signal.SIGKILL)
        self.child.wait(5)
        st = self.poll()
        self.assertEqual((st["state"], st["error"], st["active"]),
                         ("failed", "The download stopped.", False))
        self.assertEqual(st["outcome"]["code"], "unchanged")
        self.assertTrue(st["retryable"])
        self.assertFalse(upgrade.LOCK_FILE.exists())
        self.server.script, self.server.asked = [{}], []
        self.assertEqual(self.start().status_code, 200)
        self.until(lambda s: s["step"] == "preflight")
        self.assertRegex(self.server.asked[0]["Range"], r"bytes=\d+-")

    def test_a_press_right_after_a_kill_needs_no_poll_in_between(self):
        self.slow()
        self.start()
        self.until(self.downloading)
        os.kill(self.child.pid, signal.SIGKILL)
        self.child.wait(5)
        self.assertEqual(self.start().status_code, 200)

    def test_a_stopped_unit_says_how_it_ended(self):
        self.slow()
        self.start()
        self.until(self.downloading)
        os.kill(self.child.pid, signal.SIGTERM)
        self.assertEqual(self.child.wait(10), 1)
        st = self.status()
        self.assertEqual((st["state"], st["error"], st["retryable"]),
                         ("failed", "The download stopped.", True))
        self.assertTrue(upgrade.BUNDLE_PART.exists())

    def test_cancel(self):
        self.slow()
        self.start()
        self.until(self.downloading)
        r = self.client.post("/api/system/upgrade/cancel/")
        self.assertEqual((r.status_code, r.json()["cancelled"]), (200, True))
        self.child.wait(10)
        st = self.poll()
        self.assertEqual((st["state"], st["cancelled"], st["retryable"], st["active"]),
                         ("failed", True, False, False))
        self.assertEqual([p.name for p in self.root.glob(".upgrade-bundle*")], [])
        self.assertFalse((self.root / "launcher.args").exists())
        self.assertEqual(self.start().status_code, 200)

    def test_cancel_before_the_process_is_up(self):
        self.slow()
        self.start()
        self.assertEqual(self.client.post("/api/system/upgrade/cancel/").status_code, 200)
        self.child.wait(30)
        st = self.poll()
        self.assertTrue(st["cancelled"], st)
        self.assertEqual(self.server.asked, [])

    def test_a_silent_failure_reaches_the_jobs_page_too(self):
        self.server.sha = "0" * 64
        self.start()
        self.child.wait(30)
        up = upgrade.system_status()["upgrade"]
        self.assertEqual((up["state"], up["active"], up["can_cancel"]), ("failed", False, False))
        self.assertIn("damaged", up["error"])
        self.assertFalse((self.root / "launcher.args").exists())

    def test_only_administrators(self):
        self.slow()
        self.start()
        self.until(self.downloading)
        self.client.force_login(get_user_model().objects.create_user("r", password="pw"))
        self.assertEqual(self.client.post("/api/system/upgrade/cancel/").status_code, 403)
        self.assertEqual(self.start().status_code, 403)
        self.assertTrue(self.unit_active())

    def test_an_older_release_is_refused_on_the_spot(self):
        old = {"tag": "v0.1.0", "name": "", "body": "", "published_at": None, "prerelease": False}
        with patch("core.github.list_releases", return_value=[old]):
            r = self.client.post("/api/system/upgrade/", {"version": "v0.1.0"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("can't go back", r.json()["detail"])
        self.assertEqual(self.launches, [])

    def test_the_command_downloads_on_a_bundle_install(self):
        self.slow()
        out = io.StringIO()
        call_command("start_upgrade", "--newest", "--dry-run", stdout=out)
        self.assertEqual(out.getvalue().strip(), TAG)
        self.assertEqual(self.launches, [])
        with self.assertRaises(CommandError):
            call_command("start_upgrade", "--tag", "v98.0.0")
        call_command("start_upgrade", "--tag", TAG.lstrip("v"), "--skip-backup", stdout=out)
        self.assertEqual(self.launches[0][-1], TAG)
        self.assertEqual(self.until(self.downloading)["trigger"], "admin")
        with self.assertRaises(CommandError) as ctx:
            call_command("start_upgrade", "--tag", TAG)
        self.assertIn("already running", str(ctx.exception))

    def test_a_cancelled_download_is_not_retried_by_the_timer_or_mailed(self):
        from core.auto_upgrade import _retry_decision
        from core.upgrade_report import report_finished

        status = {"state": "failed", "step": "download", "cancelled": True, "retryable": False,
                  "version_to": TAG, "stage_api": 1, "trigger": "auto", "attempt": 1}
        self.assertEqual(_retry_decision(status, TAG)[1]["skipped"], "failed_before")
        self.assertIsNone(report_finished(status))

    def test_an_older_upgraders_status_still_reads(self):
        upgrade.STATUS_FILE.write_text(json.dumps(
            {"state": "done", "step": "done", "pct": 100, "version_to": "0.16.13"}))
        st = self.poll()
        self.assertEqual((st["state"], st["active"], st["can_cancel"]), ("done", False, False))
        self.assertIsNone(upgrade.system_status()["upgrade"]["download"])


class PercentTests(SimpleTestCase):
    """The launcher and the stage go on from where the download left the bar."""

    def pct(self, script: str, base: str | None, value: int) -> int:
        text = (Path(settings.BASE_DIR) / "scripts" / script).read_text()
        block = re.search(r"^PCT_BASE=.*?^pct\(\).*?$", text, re.M | re.S).group(0)
        env = {"PATH": os.environ["PATH"]} | ({"DANBYTE_UPGRADE_PCT_BASE": base} if base else {})
        return int(subprocess.run(["/bin/sh", "-c", f"set -u\n{block}\npct {value}"], env=env,
                                  capture_output=True, text=True, check=True).stdout)

    def test_the_bar_never_goes_back(self):
        share = str(upgrade_download.PCT_SHARE)
        seen = [upgrade_download.PCT_SHARE]
        seen += [self.pct("danbyte-upgrade-bundle.sh", share, p) for p in (2, 4)]
        seen += [self.pct("upgrade/lib.sh", share, p) for p in (5, 15, 35, 75, 95, 100)]
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], 100)

    def test_an_upgrade_without_a_download_counts_as_before(self):
        for script in ("danbyte-upgrade-bundle.sh", "upgrade/lib.sh"):
            for base in (None, "", "junk", "950"):
                self.assertEqual(self.pct(script, base, 45), 45, (script, base))
