"""The fifth review (December 2026): what is compiled or read before it is
checked, a worker for everybody, and settings that several people save."""
from __future__ import annotations

import copy
import os
import resource
import time
from unittest import mock

import yaml
from django.apps import apps
from django.contrib.auth.models import User
from django.test import RequestFactory, SimpleTestCase, TestCase
from rest_framework.test import APITestCase

from api.label_templates import label_env
from api.models import ExportTemplate, LabelTemplate
from auth_api import prove_setting
from auth_api.models import UserProfile
from core.models import (
    DeploymentSettings,
    Organization,
    SettingsRow,
    SiteSettings,
    Tenant,
    TenantSettings,
)

from . import expressions, render_slots, safe_yaml

#: Constant sums that would take minutes, or gigabytes, to work out.
SUMS = ("{{ 'a' * 300000000 }}", "{{ (9 ** (9 ** 9)) % 7 }}", "{{ '%0300000000d' % 1 }}",
        "{{ 'a'|center(300000000) }}", "{{ '{:>300000000}'.format(1) }}")
#: And what is refused: too deep, too many, too long, a number of 5,000 digits.
BODIES = ("{{ " + "(" * 3000 + "1" + ")" * 3000 + " }}", "{% if a %}" * 300 + "{% endif %}" * 300,
          "{{ a }}" * 200_000, "a" * 1_500_000, "{{ " + "9" * 5000 + " }}")


def grown() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


class _Signed(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.user = User.objects.create_superuser("root", password="x")
        UserProfile.objects.get_or_create(user=self.user)[0].tenants.add(self.tenant)
        self.client.force_login(self.user)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")


class SavingATemplateTests(_Signed):
    """23."""

    def asks(self, text):
        yield self.client.post("/api/label-templates/", {
            "name": f"L{LabelTemplate.objects.count()}", "object_type": "site", "width_mm": 50,
            "height_mm": 20, "template_html": text}, format="json")
        yield self.client.post("/api/label-templates/", {
            "name": f"Q{LabelTemplate.objects.count()}", "object_type": "site", "width_mm": 50,
            "height_mm": 20, "template_html": "x", "qr_content": text}, format="json")
        yield self.client.post("/api/label-templates/validate/", {
            "template_html": text}, format="json")
        yield self.client.post("/api/export-templates/", {
            "name": f"E{ExportTemplate.objects.count()}", "object_type": "site",
            "template_code": text}, format="json")
        yield self.client.post("/api/export-templates/validate/", {
            "template_code": text}, format="json")

    def test_nothing_is_worked_out(self):
        before, started = grown(), time.monotonic()
        for text in SUMS:
            for r in self.asks(text):
                self.assertIn(r.status_code, (200, 201), r.content[:200])
        self.assertLess(time.monotonic() - started, 10)
        self.assertLess(grown() - before, 150)

    def test_what_python_could_not_take_is_refused(self):
        started = time.monotonic()
        for text in BODIES:
            for r in self.asks(text):
                if r.status_code == 200:  # the editor's check answers with the error
                    self.assertFalse(r.json()["ok"], text[:20])
                else:
                    self.assertEqual(r.status_code, 400, (text[:20], r.content[:200]))
        self.assertLess(time.monotonic() - started, 10)

    def test_a_label_is_checked_with_its_own_filters(self):
        for text in ("{{ obj.created_at|date }}", "{% if a %}x{% endif %}"):
            label_env().from_string(text)
        r = next(self.asks("{{ x|nothing }}"))
        self.assertIn("nothing", str(r.json()["template_html"]))


class ReadingTests(SimpleTestCase):
    def test_a_number_that_takes_long_to_read(self):
        """24."""
        for text in ("- 1" + ":59" * 600_000, "- 0x" + "f" * 1_900_000,
                     "- " + "1" * 1_900_000 + ".0", "- !!int 1" + ":59" * 600_000,
                     "- !!timestamp 2001-12-14 21:59:43." + "1" * 500_000,
                     "- 1e+" + "9" * 500_000, "- !!float 1" + ":59" * 600_000):
            with self.subTest(text[:20]):
                started = time.monotonic()
                try:
                    self.assertIsInstance(safe_yaml.load(text), list)  # text, not a number
                except yaml.YAMLError as exc:
                    self.assertIn("Line 1:", str(exc))
                self.assertLess(time.monotonic() - started, 2)

    def test_what_is_only_long(self):
        for text in ("? " + "k" * 1_900_000 + "\n: 1", "a: !!binary " + "QUFB" * 400_000,
                     "a: " + "x" * 1_900_000):
            started = time.monotonic()
            self.assertTrue(safe_yaml.load(text))
            self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(safe_yaml.load("[1:30, 0x10, 1.5e+3, 2001-12-14 21:59:43.10 -5]")[:3],
                         [90, 16, 1500.0])

    def test_a_number_in_a_condition(self):
        """``1e9999999`` in a compliance rule or a filter, written out."""
        for v in ("1e9999999", "-1e9999999", "1e-9999999"):
            self.assertEqual(expressions._typed("number", v), (None, "Must be a number."))
            started = time.monotonic()
            expressions._number(v)
            self.assertLess(time.monotonic() - started, 0.5)
        self.assertGreater(expressions._number("1e9999999"), 10 ** 39)
        self.assertLess(expressions._number("-1e9999999"), -(10 ** 39))
        for v, want in (("1.50", 1.5), ("12", 12), ("0e99999999", 0), ("1e12", 10 ** 12)):
            self.assertEqual(expressions._number(expressions._typed("number", v)[0]), want)


class SlotTests(TestCase):
    """25."""

    def test_a_worker_is_left_whoever_asks(self):
        org = Organization.objects.create(name="O", slug="o")
        got = []
        with mock.patch.dict(os.environ, {"WEB_CONCURRENCY": "8"}):
            asks = []
            for n in range(12):
                tenant = Tenant.objects.create(org=org, name=f"t{n}", slug=f"t{n}")
                user = User.objects.create_user(f"u{n}")
                UserProfile.objects.get_or_create(user=user)[0].tenants.add(tenant)
                request = RequestFactory().get("/x")
                request.user, request.session = user, {}
                asks.append(render_slots._Request(request))
            try:
                for state in asks:
                    token = render_slots._current.set(state)
                    try:
                        render_slots.take()
                        got.append(state)
                    except render_slots.Busy as busy:
                        self.assertIn("as many documents as it can", str(busy.detail))
                    finally:
                        render_slots._current.reset(token)
            finally:
                for state in got:
                    for fd in state.held:
                        os.close(fd)
        self.assertEqual(len(got), 7)


class SettingsTests(TestCase):
    """26."""

    def test_two_forms_at_once_keep_both(self):
        DeploymentSettings.load()
        mine, theirs = DeploymentSettings.load(), DeploymentSettings.load()
        theirs.ssh_terminal_per_person = 9
        theirs.upgrade_notes_done.append("x")  # in place
        theirs.save()
        mine.session_idle_timeout_minutes = 30
        mine.save()
        now = DeploymentSettings.load()
        self.assertEqual((now.ssh_terminal_per_person, now.session_idle_timeout_minutes,
                          "x" in now.upgrade_notes_done), (9, 30, True))
        # And the one that saved second shows what is there.
        self.assertEqual(mine.ssh_terminal_per_person, 9)

    def test_a_change_waits_for_the_save_that_takes_it(self):
        """A save of one field does not make the others look saved."""
        row = DeploymentSettings.load()
        row.ssh_terminal_per_person, row.deployment_name = 9, "x"
        row.save(update_fields=["deployment_name"])
        row.session_idle_timeout_minutes = 30
        row.refresh_from_db(fields=["deployment_name"])
        row.save()
        now = DeploymentSettings.load()
        self.assertEqual((now.ssh_terminal_per_person, now.session_idle_timeout_minutes,
                          now.deployment_name), (9, 30, "x"))

    def test_a_picture_kept_in_the_row(self):
        """Bytes come back from the database as a view, which can't be copied."""
        tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        TenantSettings.for_tenant(tenant)
        mine, theirs = TenantSettings.for_tenant(tenant), TenantSettings.for_tenant(tenant)
        theirs.report_cover_image = b"picture"
        theirs.save()
        mine.smtp_host = "mail"
        mine.save()
        self.assertEqual(copy.deepcopy(mine).report_cover_image, b"picture")
        now = TenantSettings.for_tenant(tenant)
        self.assertEqual((bytes(now.report_cover_image), now.smtp_host), (b"picture", "mail"))

    def test_no_other_save_touches_the_proof(self):
        DeploymentSettings.load()
        prove_setting.change("off", 60)
        stale = DeploymentSettings.load()
        prove_setting.change("always", 5)
        stale.deployment_name = "x"
        stale.save()
        now = DeploymentSettings.load()
        self.assertEqual((now.prove_ask, now.prove_minutes), ("always", 5))
        now.prove_ask = "off"  # by a form that should not have it
        now.save()
        self.assertEqual(DeploymentSettings.load().prove_ask, "always")

    def test_every_row_of_settings(self):
        rows = [m for m in apps.get_models() if m.__name__.endswith("Settings")
                and m._meta.app_label != "auth"]
        self.assertGreater(len(rows), 8)
        self.assertEqual([m.__name__ for m in rows if not issubclass(m, SettingsRow)], [])

    def test_a_tenants_and_a_sites(self):
        from api.models import Site

        tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        site = Site.objects.create(tenant=tenant, name="S")
        for load in (lambda: TenantSettings.for_tenant(tenant),
                     lambda: SiteSettings.for_site(site)):
            load()
            a, b = load(), load()
            a.smtp_host = "mail"
            a.save()
            b.smtp_port = 2525
            b.secrets = {"password": "p"}
            b.save()
            now = load()
            self.assertEqual((now.smtp_host, now.smtp_port, now.secrets),
                             ("mail", 2525, {"password": "p"}))
