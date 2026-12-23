"""The fifth review (December 2026): what is compiled or read before it is
checked."""
from __future__ import annotations

import resource
import time

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.label_templates import label_env
from api.models import ExportTemplate, LabelTemplate
from auth_api.models import UserProfile
from core.models import (
    Organization,
    Tenant,
)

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
