"""One person or tenant can't keep every web worker rendering (#608)."""
from __future__ import annotations

import ast
import os
import signal
import subprocess
import sys
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import AnonymousUser, User
from django.test import RequestFactory, SimpleTestCase, override_settings
from rest_framework.test import APITestCase

from api.models import ExportTemplate, LabelTemplate, Site
from auth_api.models import UserProfile
from core.models import Organization, Tenant

from . import render_slots
from .middleware import RenderSlotMiddleware


def held(tenant=None, user=None):
    """Slots taken by another request, until they are closed."""
    return [render_slots._lock(key, 9) for key in (
        *([f"person:{user.pk}"] if user else []), *([f"tenant:{tenant.pk}"] if tenant else []))]


class CodeTests(SimpleTestCase):
    def test_every_pdf_is_counted(self):
        """``write_pdf`` in a function that takes a slot, or in one that only
        ever runs in ``run_with_deadline``'s child, whose parent took it."""
        child = {"api/drawing_pdf.py:render_pdf", "api/floor_plan_pdf.py:render_floor_pdf",
                 "api/topology_export.py:render_topology_pdf",
                 "api/floor_plan_report.py:render_report_pdf",
                 "api/object_report.py:render_report_pdf",
                 "api/cable_schedule.py:render_schedule_pdf",
                 "api/reports/kinds/topology.py:render_files"}
        root, found = Path(settings.BASE_DIR), set()
        for path in root.rglob("*.py"):
            name = path.relative_to(root).as_posix()
            if any(s in name for s in ("tests", ".venv", "node_modules", "site-packages")):
                continue
            text = path.read_text()
            if "write_pdf(" not in text:
                continue
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.FunctionDef) and "write_pdf(" in (
                        body := ast.unparse(node)) and "render_slots.take()" not in body:
                    found.add(f"{name}:{node.name}")
        self.assertEqual(found, child)


class SlotTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant, self.other = (Tenant.objects.create(org=org, name=n, slug=n)
                                   for n in ("a", "b"))
        self.user = User.objects.create_superuser("root", password="x")
        UserProfile.objects.get_or_create(user=self.user)[0].tenants.set([self.tenant])
        self.client.force_login(self.user)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")
        self.site = Site.objects.create(tenant=self.tenant, name="HQ")
        self.export = ExportTemplate.objects.create(
            tenant=self.tenant, name="E", object_type="site",
            template_code="{% for s in objects %}{{ s.name }}{% endfor %}")
        self.url = f"/api/export-templates/{self.export.pk}/render/"
        self.fds: list = []
        self.addCleanup(self.free)

    def free(self):
        while self.fds:
            os.close(self.fds.pop())

    def test_one_too_many_waits_its_turn(self):
        self.assertContains(self.client.get(self.url), "HQ")
        self.fds = held(user=self.user) + held(user=self.user)
        r = self.client.get(self.url)
        self.assertEqual((r.status_code, r["Retry-After"], r.json()["code"]),
                         (429, "2", "render_busy"))
        # Everything else goes on.
        self.assertEqual(self.client.get("/api/sites/").status_code, 200)
        self.free()
        for _ in range(5):  # a finished one gives its slot back
            self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_a_tenant_has_a_limit_of_its_own(self):
        for _ in range(3):
            self.fds += held(tenant=self.other)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        for _ in range(3):
            self.fds += held(tenant=self.tenant)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 429)
        self.assertIn("Your tenant", r.json()["detail"])

    def test_labels(self):
        label = LabelTemplate.objects.create(
            tenant=self.tenant, name="L", object_type="site", width_mm=50, height_mm=20,
            template_html="{{ obj.name }}", created_by=self.user)
        url = f"/api/label-templates/{label.pk}"
        made = [lambda kind=kind: self.client.get(f"{url}/{kind}/?ids={self.site.pk}")
                for kind in ("render", "text", "pdf")]
        made.append(lambda: self.client.post("/api/label-templates/preview/", {
            "object_type": "site", "template_html": "{{ obj.name }}"}, format="json"))
        for ask in made:
            r = ask()
            self.assertEqual(r.status_code, 200, r.content[:200])
        self.fds = held(user=self.user) + held(user=self.user)
        for ask in made:
            self.assertEqual(ask().status_code, 429)

    def test_without_redis(self):
        with mock.patch("django.core.cache.cache.add", side_effect=ConnectionError), \
                mock.patch("django.core.cache.cache.get", side_effect=ConnectionError):
            self.fds = held(user=self.user) + held(user=self.user)
            request = RequestFactory().get("/x")
            request.user, request.session = self.user, {}
            with render_slots.counting(request) as state, \
                    self.assertRaises(render_slots.Busy):
                render_slots.take()
            self.assertTrue(state.refused)

    def test_a_killed_worker_lets_go(self):
        code = ("import os,sys,time;sys.path.insert(0,'.');"
                "os.environ['DJANGO_SETTINGS_MODULE']='danbyte.settings';"
                "from unittest import mock;from core import render_slots as r;"
                f"from pathlib import Path;r._file=lambda:Path({str(render_slots._file())!r});"
                f"print(r._lock('person:{self.user.pk}',9),r._lock('person:{self.user.pk}',9),"
                "flush=True);time.sleep(60)")
        proc = subprocess.Popen([sys.executable, "-c", code], cwd=settings.BASE_DIR,
                                stdout=subprocess.PIPE)
        self.addCleanup(proc.stdout.close)
        self.assertNotIn(b"None", proc.stdout.readline())
        self.assertEqual(self.client.get(self.url).status_code, 429)
        proc.send_signal(signal.SIGKILL)
        proc.wait(5)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_one_worker_is_always_left(self):
        for workers, limits in (("2", (1, 1)), ("3", (2, 2)), ("9", (2, 3)), ("", (2, 3)),
                                ("1", (1, 1))):
            with mock.patch.dict(os.environ, {"WEB_CONCURRENCY": workers}):
                self.assertEqual(render_slots.limits(), limits, workers)
        with override_settings(RENDER_CONCURRENCY=5, RENDER_TENANT_CONCURRENCY=4), \
                mock.patch.dict(os.environ, {"WEB_CONCURRENCY": ""}):
            self.assertEqual(render_slots.limits(), (4, 4))

    def test_a_refusal_the_view_swallowed_is_still_one(self):
        def view(request):
            from django.http import HttpResponse

            try:
                render_slots.take()
            except Exception:  # noqa: BLE001 - as a view that reports any problem does
                return HttpResponse("The template failed.")
            return HttpResponse("ok")

        request = RequestFactory().get("/x")
        request.user, request.session = self.user, {}
        self.assertEqual(RenderSlotMiddleware(view)(request).content, b"ok")
        self.fds = held(user=self.user) + held(user=self.user)
        self.assertEqual(RenderSlotMiddleware(view)(request).status_code, 429)
        request.user = AnonymousUser()
        self.assertEqual(RenderSlotMiddleware(view)(request).content, b"ok")

    def test_a_job_is_not_counted(self):
        self.fds = held(user=self.user) + held(user=self.user)
        render_slots.take()
