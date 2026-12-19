"""A template render is bounded in time, output size and loop steps, so one
template cannot hold a worker or grow it by gigabytes. A render past a
limit is a 400 naming ``template_code``, never a 500 or a worker timeout."""
from __future__ import annotations

import time

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase

from core.models import Organization, Tenant

from .export_templates import _env, is_render_limit_error
from .models import Device, ExportTemplate, Site

User = get_user_model()


def _render(src: str, **ctx) -> str:
    return _env().from_string(src).render(**ctx)


class RenderLimitEndpointTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(self.admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()
        site = Site.objects.create(tenant=self.tenant, name="HQ")
        Device.objects.create(tenant=self.tenant, name="sw1", site=site)

    def _template(self, code: str) -> ExportTemplate:
        return ExportTemplate.objects.create(
            tenant=self.tenant, name=f"t{ExportTemplate.objects.count()}",
            object_type="device", template_code=code,
        )

    def _refused(self, code: str, action: str = "render"):
        tmpl = self._template(code)
        started = time.monotonic()
        r = self.client.get(f"/api/export-templates/{tmpl.id}/{action}/")
        self.assertEqual(r.status_code, 400, r.content[:300])
        self.assertIn("template_code", r.json())
        return r, time.monotonic() - started

    def test_string_multiplication_is_refused_before_it_allocates(self):
        r, took = self._refused("{{ 'x' * 300000000 }}")
        self.assertIn("characters", r.json()["template_code"][0])
        self.assertLess(took, 5)

    @override_settings(TEMPLATE_RENDER_SECONDS=1)
    def test_nested_loops_stop_at_the_deadline(self):
        r, took = self._refused(
            "{% for a in range(99999) %}{% for b in range(99999) %}{% endfor %}{% endfor %}"
        )
        self.assertLess(took, 10)

    @override_settings(TEMPLATE_RENDER_MAX_ITERATIONS=1000)
    def test_loop_steps_are_capped(self):
        r, _ = self._refused(
            "{% for a in range(99999) %}{% for b in range(99999) %}{% endfor %}{% endfor %}",
            "preview",
        )
        self.assertIn("loop steps", r.json()["detail"])

    def test_an_oversized_range_is_a_400_not_a_500(self):
        self._refused("{% for i in range(100000000) %}{{ i }}{% endfor %}")

    @override_settings(TEMPLATE_RENDER_MAX_CHARS=1000)
    def test_output_past_the_cap_is_refused(self):
        r, _ = self._refused("{% for i in range(5000) %}{{ i }}{% endfor %}")
        self.assertIn("1000 characters", r.json()["detail"])

    def test_an_ordinary_render_still_works(self):
        tmpl = self._template("{% for d in objects %}{{ d.name }}{% endfor %}")
        r = self.client.get(f"/api/export-templates/{tmpl.id}/render/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, b"sw1")


class RenderLimitSandboxTests(SimpleTestCase):
    """Each way a short template can build something huge."""

    REFUSED = {
        "multiply": "{{ 'x' * 300000000 }}",
        "list multiply": "{{ ([1] * 300000000)|length }}",
        "percent width": "{{ '%999999999s' % 'x' }}",
        "percent star": "{{ '%*s' % (5, 'x') }}",
        "format width": "{{ '{:>999999999}'.format('x') }}",
        "format filter": "{{ '%999999999s'|format('x') }}",
        "ljust": "{{ 'x'.ljust(999999999) }}",
        "center filter": "{{ 'x'|center(999999999) }}",
        "indent filter": "{{ ('x\n' * 1000)|indent(999999) }}",
        "replace": "{{ ('a' * 10000).replace('a', 'b' * 100000) }}",
        "power": "{{ 10 ** (10 ** 7) }}",
        "doubling concat": (
            "{% set ns = namespace(s='x') %}{% for i in range(40) %}"
            "{% set ns.s = ns.s ~ ns.s %}{% endfor %}"
        ),
        "doubling plus": (
            "{% set ns = namespace(s='x') %}{% for i in range(40) %}"
            "{% set ns.s = ns.s + ns.s %}{% endfor %}"
        ),
        "list extend": "{% set l = [1] %}{% for i in range(40) %}{{ l.extend(l) }}{% endfor %}",
        "macro output": (
            "{% set s = 'x' * 1000 %}{% macro m() %}{% for i in range(99999) %}{{ s }}"
            "{% endfor %}{% endmacro %}{% for j in range(1000) %}{{ m() }}{% endfor %}"
        ),
        "join": "{{ ([('x' * 1000000)] * 1000)|join }}",
        "recursion": "{% macro m() %}{{ m() }}{% endmacro %}{{ m() }}",
    }

    def test_each_is_refused_by_a_render_limit(self):
        for label, src in self.REFUSED.items():
            with self.subTest(label):
                try:
                    _render(src)
                except Exception as exc:  # noqa: BLE001
                    self.assertTrue(is_render_limit_error(exc), f"{label}: {exc!r}")
                else:
                    self.fail(f"{label} rendered")

    @override_settings(TEMPLATE_RENDER_SECONDS=1)
    def test_exponential_macro_recursion_stops_at_the_deadline(self):
        started = time.monotonic()
        with self.assertRaises(Exception) as ctx:
            _render(
                "{% macro m(n) %}{% if n %}{{ m(n-1) }}{{ m(n-1) }}{% endif %}"
                "{% endmacro %}{{ m(40) }}"
            )
        self.assertTrue(is_render_limit_error(ctx.exception))
        self.assertLess(time.monotonic() - started, 5)

    def test_loops_and_filters_behave_as_before(self):
        self.assertEqual(
            _render(
                "{% for i in range(3) %}{{ loop.index }}/{{ loop.length }}"
                "{% if loop.last %}!{% endif %} {% endfor %}"
            ),
            "1/3 2/3 3/3! ",
        )
        self.assertEqual(_render("{% for x in [] %}x{% else %}none{% endfor %}"), "none")
        self.assertEqual(
            _render("{% for k, v in d.items() %}{{ k }}={{ v }}{% endfor %}", d={"a": 1}),
            "a=1",
        )
        self.assertEqual(
            _render(
                "{{ ['a','b']|join(',') }} {{ 'ab'|center(6) }} {{ '%05d'|format(3) }} "
                "{{ '{:>4}'.format('x') }} {{ range(3)|list }} {{ [1,2,3]|batch(2)|list }} "
                "{{ 'a' ~ 'b' }} {{ 2 ** 10 }} {{ 'ab' * 2 }} {{ 'a\nb'|indent(2) }}"
            ),
            "a,b   ab   00003    x [0, 1, 2] [[1, 2], [3]] ab 1024 abab a\n  b",
        )
