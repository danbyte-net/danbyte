"""Post-upgrade notices: which steps apply, who starts with them done, and
the endpoints and command that surface and acknowledge them."""
from __future__ import annotations

import json
import shutil
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APITestCase

from core import upgrade_notes as un
from core.models import DeploymentSettings

A = un.UpgradeNote(id="1.0.0-a", version="1.0.0", title="A", body="a", platforms=("systemd",))
B = un.UpgradeNote(id="1.1.0-b", version="1.1.0", title="B", body="b")
C = un.UpgradeNote(id="1.1.0-c", version="1.1.0", title="C", body="c", check=lambda: True)
D = un.UpgradeNote(id="2.0.0-d", version="2.0.0", title="D", body="d")
NOTES = (D, C, B, A)


def _notes(test):
    p = patch.object(un, "NOTES", NOTES)
    p.start()
    test.addCleanup(p.stop)
    for target, value in (("core.upgrade_notes.system_version", {"version": "1.1.0", "commit": "x", "tag": ""}),
                          ("core.upgrade_notes.deployment_method", "systemd")):
        q = patch(target, return_value=value)
        q.start()
        test.addCleanup(q.stop)


class SelectionTests(APITestCase):
    def setUp(self):
        _notes(self)

    def test_applicable_filters_version_platform_and_check(self):
        self.assertEqual([n.id for n in un.applicable()], ["1.1.0-b", "1.0.0-a"])
        self.assertEqual([n.id for n in un.applicable(platform="docker")], ["1.1.0-b"])
        self.assertEqual([n.id for n in un.applicable(version="2.0.0")], ["2.0.0-d", "1.1.0-b", "1.0.0-a"])

    def test_pending_excludes_acknowledged(self):
        dep = DeploymentSettings.load()
        dep.upgrade_notes_done = ["1.0.0-a"]
        dep.save()
        self.assertEqual([n.id for n in un.pending(dep)], ["1.1.0-b"])
        self.assertEqual(un.acknowledge(dep, ["1.1.0-b", "nope"]), ["1.1.0-b"])
        self.assertEqual(un.pending(dep), [])
        self.assertEqual(DeploymentSettings.load().upgrade_notes_done, ["1.0.0-a", "1.1.0-b"])

    def test_fresh_row_starts_with_the_current_notes_done(self):
        DeploymentSettings.objects.all().delete()
        with patch("core.version.system_version", return_value={"version": "1.1.0", "commit": "", "tag": ""}):
            dep = DeploymentSettings.load()
        self.assertEqual(dep.upgrade_notes_done, ["1.1.0-c", "1.1.0-b", "1.0.0-a"])
        self.assertEqual(un.pending(dep), [])

    def test_upgraded_row_leaves_notes_pending(self):
        dep = DeploymentSettings.load()
        dep.upgrade_notes_done = []
        dep.save()
        self.assertEqual([n.id for n in un.pending(dep)], ["1.1.0-b", "1.0.0-a"])


class ApiTests(APITestCase):
    def setUp(self):
        _notes(self)
        self.admin = get_user_model().objects.create_superuser("admin", "a@e.com", "x")
        dep = DeploymentSettings.load()
        dep.upgrade_notes_done = []
        dep.save()

    def test_requires_deployment_admin(self):
        self.client.force_login(get_user_model().objects.create_user("u", "u@e.com", "x"))
        self.assertEqual(self.client.get("/api/system/upgrade-notes/").status_code, 403)
        self.assertEqual(self.client.post("/api/system/upgrade-notes/ack/", {"all": True}, format="json").status_code, 403)

    def test_get_and_ack(self):
        self.client.force_login(self.admin)
        r = self.client.get("/api/system/upgrade-notes/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["version"], "1.1.0")
        self.assertEqual(r.json()["deployment"], "systemd")
        self.assertEqual([n["id"] for n in r.json()["pending"]], ["1.1.0-b", "1.0.0-a"])
        self.assertEqual(r.json()["pending"][0]["platforms"], ["systemd", "docker"])
        r = self.client.post("/api/system/upgrade-notes/ack/", {"ids": ["1.0.0-a"]}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([n["id"] for n in r.json()["pending"]], ["1.1.0-b"])
        r = self.client.post("/api/system/upgrade-notes/ack/", {"all": True}, format="json")
        self.assertEqual(r.json()["pending"], [])
        self.assertEqual(sorted(r.json()["done"]), ["1.0.0-a", "1.1.0-b"])
        # read-only on the settings payload
        r = self.client.get("/api/deployment/email/")
        self.assertEqual(sorted(r.json()["upgrade_notes_done"]), ["1.0.0-a", "1.1.0-b"])
        r = self.client.put("/api/deployment/email/", {"upgrade_notes_done": []}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(sorted(DeploymentSettings.load().upgrade_notes_done), ["1.0.0-a", "1.1.0-b"])

    def test_command_lists_then_acks(self):
        out = StringIO()
        call_command("upgrade_notes", stdout=out)
        self.assertIn("2 step(s)", out.getvalue())
        self.assertIn("[1.1.0] B", out.getvalue())
        out = StringIO()
        call_command("upgrade_notes", ack="all", stdout=out)
        self.assertIn("marked 2", out.getvalue())
        out = StringIO()
        call_command("upgrade_notes", stdout=out)
        self.assertIn("nothing to do", out.getvalue())


class RealNotesTests(APITestCase):
    def test_shipped_notes_are_well_formed(self):
        ids = [n.id for n in un.NOTES]
        self.assertEqual(len(ids), len(set(ids)))
        for n in un.NOTES:
            self.assertTrue(n.id.startswith(n.version), n.id)
            self.assertTrue(set(n.platforms) <= set(un.PLATFORMS), n.id)
            self.assertTrue(n.title and n.body, n.id)
        self.assertEqual([n.id for n in un.applicable(version="0.16.0", platform="docker")], [])
        # The tls-unit note checks the host for the unit file; the nginx ones
        # read the site config (unreadable here, so they stay up).
        with patch("core.site_tls.UNIT_FILE", Path("/nonexistent/danbyte-tls.path")), \
                patch("core.upgrade_notes._site_config", return_value=None):
            self.assertEqual([n.id for n in un.applicable(version="0.16.0", platform="systemd")],
                             ["0.16.0-tls-unit", "0.16.0-nginx-acme", "0.16.0-nginx-backups"])
        with patch("core.site_tls.UNIT_FILE", Path("/")), \
                patch("core.upgrade_notes._site_config", return_value=None):
            self.assertEqual([n.id for n in un.applicable(version="0.16.0", platform="systemd")],
                             ["0.16.0-nginx-acme", "0.16.0-nginx-backups"])
        self.assertEqual(un.applicable(version="0.15.1", platform="systemd"), [])

    def test_the_nginx_notes_hide_once_the_site_has_the_locations(self):
        site = (
            "server { listen 80;\n"
            "  location /.well-known/acme-challenge/ { proxy_pass http://127.0.0.1:8000; }\n}\n"
            "server { listen 443 ssl;\n"
            "  location ^~ /api/backups/ { proxy_pass http://127.0.0.1:8000; }\n}\n"
        )
        with patch("core.upgrade_notes._site_config", return_value=site):
            self.assertTrue(un._acme_proxied())
            self.assertTrue(un._backups_location())
        with patch("core.upgrade_notes._site_config", return_value="server { listen 443; }"):
            self.assertFalse(un._acme_proxied())
            self.assertFalse(un._backups_location())

    def test_the_backup_notes_agree_on_buffering(self):
        # A host that never had the block sees both notes when Danbyte can't
        # read its nginx site; they must not tell it opposite things (#242).
        notes = {n.id: n for n in un.NOTES}
        add = notes["0.16.0-nginx-backups"].snippet
        self.assertIn("proxy_request_buffering on;", add)
        self.assertNotIn("proxy_request_buffering off;", add)
        self.assertIn("proxy_max_temp_file_size 10240m;", add)
        self.assertIn("before 0.16.12", notes["0.16.12-nginx-backups-buffer"].body)
        with patch("core.upgrade_notes._site_config", return_value=add):
            self.assertTrue(un._backups_location())

    def test_the_certificate_unit_must_not_run_the_apps_own_script(self):
        from django.conf import settings

        with tempfile.TemporaryDirectory() as d:
            unit = Path(d) / "danbyte-tls.service"
            with patch.object(un, "TLS_SERVICE_FILE", str(unit)):
                self.assertTrue(un._tls_unit_runs_root_owned_script())   # none: 0.16.0 note
                unit.write_text(f"[Service]\nExecStart=/usr/bin/env bash "
                                f"{settings.BASE_DIR}/scripts/danbyte-tls-apply.sh\n")
                self.assertFalse(un._tls_unit_runs_root_owned_script())
                unit.write_text("[Service]\nExecStart=/usr/local/libexec/danbyte/danbyte-tls-apply.sh\n")
                self.assertTrue(un._tls_unit_runs_root_owned_script())

    def test_the_host_files_step_compares_the_stamp_with_this_tree(self):
        import json

        want = un.host_sources_digest()
        self.assertIsNotNone(want)
        with tempfile.TemporaryDirectory() as d:
            stamp = Path(d) / "host-sync.json"
            with patch.object(un, "HOST_SYNC_STAMP", str(stamp)):
                self.assertFalse(un._host_files_applied())         # host-sync never ran here
                stamp.write_text(json.dumps({"sources": want, "ok": True}))
                self.assertTrue(un._host_files_applied())
                stamp.write_text(json.dumps({"sources": "0" * 64, "ok": True}))
                self.assertFalse(un._host_files_applied())         # an earlier release's files
                stamp.write_text(json.dumps({"sources": want, "ok": False}))
                self.assertFalse(un._host_files_applied())         # nginx refused the new site
                stamp.write_text("{")
                self.assertFalse(un._host_files_applied())
            self.assertIsNone(un.host_sources_digest(Path(d)))     # a tree without them
        note = next(n for n in un.NOTES if n.id == "0.17.0-host-files")
        self.assertEqual(note.platforms, ("systemd",))
        self.assertEqual(note.as_dict()["snippet"], un.host_sync_command())
        self.assertIn("never from the app directory", note.body)

    def test_host_steps_lead_with_the_one_command(self):
        from danbyte import __version__

        command = un.host_sync_command()
        # the root steps of the release that runs, for anyone with sudo
        self.assertIn(f"| sudo DANBYTE_VERSION={__version__} ", command)
        self.assertIn("sh -c 'cd /root && bash -s -- --host-only && ", command)
        # one command, to be copied as it is
        self.assertNotIn("#", command)
        self.assertEqual(command.count("--host-only"), 1)
        self.assertIn("sudo ./install.sh --host-only", un._host_card([un.NOTES[0]])["body"])
        note = next(n for n in un.NOTES if n.id == "0.16.12-logrotate")
        self.assertTrue(note.as_dict()["snippet"].startswith(f"{command}\n# or by hand:\n"))
        wildcard = next(n for n in un.NOTES if n.id == "0.17.0-wildcard-access")
        self.assertNotIn("install.sh", wildcard.as_dict()["snippet"])

    def test_the_stamp_ends_the_root_steps_when_nginx_cannot_be_read(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest import mock

        note = next(n for n in un.NOTES if n.id == "0.22.0-nginx-library-csp")
        want = un.host_sources_digest()
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(un, "HOST_SYNC_STAMP", str(Path(d) / "s.json")), \
                mock.patch.object(un, "_site_config", return_value=None):
            self.assertFalse(un._done(note))
            for nginx, ok, done in (("re-rendered", True, True), ("fresh", True, True),
                                    ("current", True, True), ("edited", True, False),
                                    ("off", True, False), ("re-rendered", False, False)):
                Path(un.HOST_SYNC_STAMP).write_text(
                    json.dumps({"sources": want, "ok": ok, "nginx": nginx}))
                self.assertEqual(un._done(note), done, (nginx, ok))
            Path(un.HOST_SYNC_STAMP).write_text(
                json.dumps({"sources": "0" * 64, "ok": True, "nginx": "fresh"}))
            self.assertFalse(un._done(note))

    def test_no_step_has_root_run_a_file_from_the_app_directory(self):
        # The app directory belongs to the service account: a script or a
        # template changed there must never be what root runs or installs
        # (#287). The root steps run from the bundle, and a step by hand
        # spells out what root writes.
        import re

        for n in un.NOTES:
            snippet = n.as_dict()["snippet"]
            with self.subTest(n.id):
                if n.host:
                    self.assertTrue(snippet.startswith(un.host_sync_command()), snippet)
                self.assertNotRegex(snippet, r"make -C|host-sync|from the (app|Danbyte) directory")
                for line in snippet.splitlines():
                    if not re.match(r"\s*sudo ", line):
                        continue
                    self.assertNotRegex(line, r"(?<![\w/.-])(deploy|scripts)/", line)
                    if re.search(r"\bmake\b", line):     # in the bundle, for the install
                        self.assertIn(" APP=", line)

    def test_the_map_csp_step_turns_the_old_policy_into_the_shipped_one(self):
        # #467: the step by hand, run on the 0.19 policy, gives the
        # template's policy; the note hides once the site has worker-src.
        import re
        import shlex
        import shutil
        import subprocess

        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.20.0-nginx-map-csp")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        new = re.search(r'add_header Content-Security-Policy "[^"]*" always;', template).group(0)
        old = new.replace(" https://vector.openstreetmap.org", "").replace(
            " worker-src 'self' blob:;", "")
        self.assertNotEqual(old, new)
        with patch("core.upgrade_notes._site_config", return_value=old):
            self.assertFalse(un._map_csp_allows_vector())
        with patch("core.upgrade_notes._site_config", return_value=new):
            self.assertTrue(un._map_csp_allows_vector())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._map_csp_allows_vector())
        if not shutil.which("sed"):
            return
        command = note.snippet.replace("\\\n", " ")
        line = next(ln for ln in command.splitlines() if ln.startswith("sudo sed"))
        argv = shlex.split(line)[1:]
        with tempfile.TemporaryDirectory() as d:
            conf = Path(d) / "danbyte.conf"
            conf.write_text(old + "\n")
            argv[-1] = str(conf)
            subprocess.run(argv, check=True)
            self.assertEqual(conf.read_text(), new + "\n")

    def test_the_vuln_csp_step_turns_the_old_policy_into_the_shipped_one(self):
        # #451: the step by hand on the policy before browser sync gives the
        # template's policy, a second run changes nothing, and the note hides
        # once the site allows NVD.
        import re
        import shlex
        import shutil
        import subprocess

        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.20.0-nginx-vuln-csp")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        new = re.search(r'add_header Content-Security-Policy "[^"]*" always;', template).group(0)
        for later in ("https://library.danbyte.net", un._LIBRARY_HOST):
            new = new.replace(f" {later}", "")
        old = new.replace(" https://services.nvd.nist.gov https://api.first.org"
                          " https://api.osv.dev", "")
        self.assertNotEqual(old, new)
        with patch("core.upgrade_notes._site_config", return_value=old):
            self.assertFalse(un._vuln_csp_allows_browser_sync())
        with patch("core.upgrade_notes._site_config", return_value=new):
            self.assertTrue(un._vuln_csp_allows_browser_sync())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._vuln_csp_allows_browser_sync())
        if not shutil.which("sed") or not shutil.which("sh"):
            return
        command = note.snippet.replace("\\\n", " ")
        line = next(ln for ln in command.splitlines() if "sudo sed" in ln)
        with tempfile.TemporaryDirectory() as d:
            conf = Path(d) / "danbyte.conf"
            conf.write_text(old + "\n")
            script = line.replace("/etc/nginx/sites-available/danbyte.conf",
                                  shlex.quote(str(conf))).replace("sudo ", "")
            for _ in range(2):  # idempotent: the grep guard skips the second
                subprocess.run(["sh", "-c", script], check=True)
                self.assertEqual(conf.read_text(), new + "\n")

    def test_the_wasm_csp_step_turns_the_old_policy_into_the_shipped_one(self):
        # meshopt-compressed 3D models: the step by hand on the policy before
        # 'wasm-unsafe-eval' gives the template's policy, a second run changes
        # nothing, and the note hides once the site allows it.
        import re
        import shlex
        import shutil
        import subprocess

        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.20.0-nginx-wasm-csp")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        new = re.search(r'add_header Content-Security-Policy "[^"]*" always;', template).group(0)
        old = new.replace(" 'wasm-unsafe-eval'", "")
        self.assertNotEqual(old, new)
        with patch("core.upgrade_notes._site_config", return_value=old):
            self.assertFalse(un._wasm_csp_allows_models())
        with patch("core.upgrade_notes._site_config", return_value=new):
            self.assertTrue(un._wasm_csp_allows_models())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._wasm_csp_allows_models())
        if not shutil.which("sed") or not shutil.which("sh"):
            return
        command = note.snippet.replace("\\\n", " ")
        line = next(ln for ln in command.splitlines() if "sudo sed" in ln)
        with tempfile.TemporaryDirectory() as d:
            conf = Path(d) / "danbyte.conf"
            conf.write_text(old + "\n")
            script = line.replace("/etc/nginx/sites-available/danbyte.conf",
                                  shlex.quote(str(conf))).replace("sudo ", "")
            for _ in range(2):  # idempotent: the grep guard skips the second
                subprocess.run(["sh", "-c", script], check=True)
                self.assertEqual(conf.read_text(), new + "\n")

    def test_the_library_csp_step_turns_the_old_policy_into_the_shipped_one(self):
        # Browse library through the browser: the same for the library's host.
        import re
        import shlex
        import shutil
        import subprocess

        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.22.0-nginx-library-csp")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        new = re.search(r'add_header Content-Security-Policy "[^"]*" always;', template).group(0)
        old = new.replace(f" {un._LIBRARY_HOST}", "")
        self.assertNotEqual(old, new)
        with patch("core.upgrade_notes._site_config", return_value=old):
            self.assertFalse(un._library_csp_allows_browser())
        with patch("core.upgrade_notes._site_config", return_value=new):
            self.assertTrue(un._library_csp_allows_browser())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._library_csp_allows_browser())
        if not shutil.which("sed") or not shutil.which("sh"):
            return
        command = note.snippet.replace("\\\n", " ")
        line = next(ln for ln in command.splitlines() if "sudo sed" in ln)
        with tempfile.TemporaryDirectory() as d:
            conf = Path(d) / "danbyte.conf"
            conf.write_text(old + "\n")
            script = line.replace("/etc/nginx/sites-available/danbyte.conf",
                                  shlex.quote(str(conf))).replace("sudo ", "")
            for _ in range(2):  # idempotent: the grep guard skips the second
                subprocess.run(["sh", "-c", script], check=True)
                self.assertEqual(conf.read_text(), new + "\n")

    def test_the_tls_step_spells_out_the_templates_lines(self):
        # #497: the lines by hand are the template's, and the note hides once
        # the site names its own protocols and suites.
        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.20.0-nginx-tls")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        self.assertIn(un.NGINX_TLS_LINES + "\n", template)
        self.assertIn(un.NGINX_TLS_LINES, note.snippet)
        with patch("core.upgrade_notes._site_config", return_value=template):
            self.assertTrue(un._tls_pinned())
        old = template.replace(un.NGINX_TLS_LINES + "\n", "")
        with patch("core.upgrade_notes._site_config", return_value=old):
            self.assertFalse(un._tls_pinned())
        commented = old.replace("server_tokens off;",
                                "# ssl_protocols TLSv1.2;\n# ssl_ciphers HIGH;\nserver_tokens off;")
        with patch("core.upgrade_notes._site_config", return_value=commented):
            self.assertFalse(un._tls_pinned())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._tls_pinned())

    def test_the_rate_limit_step_spells_out_the_templates_lines(self):
        # #499: every line by hand is one of the template's, and the note
        # hides once the site limits the sign-in endpoints.
        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.20.0-nginx-rate-limits")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        lines = {ln.strip() for ln in template.splitlines()}
        for line in note.snippet.splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                with self.subTest(line=line):
                    self.assertIn(line.strip(), lines)
        with patch("core.upgrade_notes._site_config", return_value=template):
            self.assertTrue(un._rate_limited())
        with patch("core.upgrade_notes._site_config",
                   return_value=template.replace("limit_req zone=danbyte_auth", "# limit")):
            self.assertFalse(un._rate_limited())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._rate_limited())

    def test_the_maintenance_csp_step_spells_out_the_templates_line(self):
        # #498: the line by hand is the template's, in its maintenance
        # location, and the note hides once the site's page has a policy.
        from django.conf import settings

        note = next(n for n in un.NOTES if n.id == "0.20.0-nginx-maintenance-csp")
        self.assertTrue(note.host)
        self.assertEqual(note.platforms, ("systemd",))
        template = (Path(settings.BASE_DIR) / "deploy/nginx/danbyte.prod.conf.template").read_text()
        block = template[template.index("location @danbyte_maintenance"):]
        self.assertIn(un.NGINX_MAINTENANCE_CSP_LINE + "\n", block[:block.index("rewrite ^")])
        self.assertIn(un.NGINX_MAINTENANCE_CSP_LINE, note.snippet)
        with patch("core.upgrade_notes._site_config", return_value=template):
            self.assertTrue(un._maintenance_csp())
        old = template.replace(un.NGINX_MAINTENANCE_CSP_LINE + "\n", "")
        with patch("core.upgrade_notes._site_config", return_value=old):
            # The server-level policy is not the maintenance page's.
            self.assertIn("add_header Content-Security-Policy", old)
            self.assertFalse(un._maintenance_csp())
        commented = old.replace("add_header Retry-After 30 always;",
                                "add_header Retry-After 30 always;\n"
                                "        # add_header Content-Security-Policy \"x\" always;")
        with patch("core.upgrade_notes._site_config", return_value=commented):
            self.assertFalse(un._maintenance_csp())
        with patch("core.upgrade_notes._site_config", return_value=None):
            self.assertFalse(un._maintenance_csp())

    def test_the_redis_step_hides_once_danbyte_authenticates(self):
        # #502: opt-in, so it is only a step; an install that sends a
        # password or uses the socket no longer sees it.
        from django.conf import settings
        from django.test import override_settings

        from danbyte.redis_conf import from_env

        note = next(n for n in un.NOTES if n.id == "0.20.0-redis-password")
        self.assertFalse(note.host)
        self.assertEqual(set(note.platforms), set(un.PLATFORMS))
        snippet = note.as_dict()["snippet"]
        self.assertIn(f"{settings.BASE_DIR}/.env", snippet)
        self.assertNotIn("@@", snippet)
        # the step's order: Redis first, then every unit, back to back
        self.assertIn("systemctl restart redis-server && danbyte services restart", snippet)
        for env, done in (({}, False), ({"REDIS_PASSWORD": "x"}, True),
                          ({"REDIS_SOCKET": "/run/redis/redis-server.sock"}, True)):
            with self.subTest(env=env), override_settings(DANBYTE_REDIS=from_env(env)):
                self.assertEqual(un._redis_auth_on(), done)

    def test_the_certificate_unit_alone_comes_from_the_bundle_too(self):
        # The root steps leave the unit out on an install without nginx;
        # make in the same bundle installs it for this install's directory.
        from django.conf import settings

        for nid in ("0.16.0-tls-unit", "0.17.0-tls-unit-root-script"):
            snippet = next(n for n in un.NOTES if n.id == nid).as_dict()["snippet"]
            self.assertIn(f"sudo make install-tls-unit APP={settings.BASE_DIR}", snippet)
            self.assertNotIn("@@", snippet)

    def test_the_logrotate_step_spells_out_the_shipped_config(self):
        # Root writes what the snippet shows; it must be what the installer
        # renders from deploy/logrotate/danbyte, with the default user and
        # log directory.
        from django.conf import settings

        rendered = [line for line in (Path(settings.BASE_DIR) / "deploy/logrotate/danbyte").read_text()
                    .replace("@@LOG_DIR@@", "/var/log/danbyte").replace("@@USER@@", "danbyte").splitlines()
                    if line and not line.startswith("#")]
        shown = un._LOGROTATE.split("<<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0].splitlines()
        self.assertEqual(shown, rendered)


class HostCardTests(APITestCase):
    """Root steps show as one card with one command; each keeps its by-hand
    form as a part, and acknowledging the card covers them all."""

    def setUp(self):
        notes = (
            un.UpgradeNote(id="1.1.0-nginx", version="1.1.0", title="Nginx", body="b",
                           snippet="sudo nginx -t", platforms=("systemd",), host=True),
            un.UpgradeNote(id="1.1.0-plain", version="1.1.0", title="Plain", body="b"),
            un.UpgradeNote(id="1.0.0-unit", version="1.0.0", title="Unit", body="b",
                           platforms=("systemd",), host=True),
        )
        p = patch.object(un, "NOTES", notes)
        p.start()
        self.addCleanup(p.stop)
        for target, value in (("core.upgrade_notes.system_version",
                               {"version": "1.1.0", "commit": "x", "tag": ""}),
                              ("core.upgrade_notes.deployment_method", "systemd")):
            q = patch(target, return_value=value)
            q.start()
            self.addCleanup(q.stop)
        dep = DeploymentSettings.load()
        dep.upgrade_notes_done = []
        dep.save()
        self.client.force_login(get_user_model().objects.create_superuser("admin", "a@e.com", "x"))

    def test_one_card_for_every_root_step(self):
        pending = self.client.get("/api/system/upgrade-notes/").json()["pending"]
        self.assertEqual([n["id"] for n in pending], [un.HOST_STEPS_ID, "1.1.0-plain"])
        card = pending[0]
        self.assertEqual(card["snippet"], un.host_sync_command())
        self.assertIn("sudo ./install.sh --host-only", card["body"])
        self.assertEqual([p["id"] for p in card["parts"]], ["1.1.0-nginx", "1.0.0-unit"])
        self.assertEqual(card["parts"][0]["snippet"], "sudo nginx -t")
        r = self.client.post("/api/system/upgrade-notes/ack/", {"ids": [un.HOST_STEPS_ID]},
                             format="json")
        self.assertEqual([n["id"] for n in r.json()["pending"]], ["1.1.0-plain"])
        self.assertEqual(sorted(r.json()["done"]), ["1.0.0-unit", "1.1.0-nginx"])


class HardenNoteTests(APITestCase):
    """A hardened server whose release needs a port that its firewall keeps
    closed: an upgrade from the web app has no root to open it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.answers, self.ports = self.tmp / "harden.json", self.tmp / "ports.json"
        for name, path in (("HARDEN_ANSWERS", self.answers), ("HARDEN_PORTS", self.ports)):
            p = patch.object(un, name, str(path))
            p.start()
            self.addCleanup(p.stop)
        self.note = next(n for n in un.NOTES if n.id.endswith("-harden-ports"))

    def test_only_a_hardened_server_with_a_new_port_has_the_step(self):
        listed = un._release_ports()
        self.assertTrue(listed)
        self.assertTrue(self.note.check())                       # not hardened
        self.answers.write_text("{}")
        self.ports.write_text(json.dumps({"version": 1, "ports": listed}))
        self.assertTrue(self.note.check())                       # nothing new
        self.ports.write_text(json.dumps({"version": 1, "ports": listed[:1]}))
        self.assertFalse(self.note.check())
        self.assertIn(f"{listed[1]['port']}/tcp", self.note.as_dict()["body"])
        self.assertEqual(self.note.as_dict()["snippet"], "sudo danbyte-harden update")

    def test_a_new_port_is_a_new_step(self):
        with patch.object(un, "_release_ports", return_value=[
                {"since": "0.9.0"}, {"since": "0.24.0"}, {"since": "0.3.1"}]):
            self.assertEqual(un._newest_port(), "0.24.0")
        self.assertEqual(self.note.id, f"{un._newest_port()}-harden-ports")
