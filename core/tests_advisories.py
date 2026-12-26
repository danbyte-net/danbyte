"""Danbyte's own advisories: which a version has, and how they get out."""
from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase

from core import advisories
from core.update_check import refresh


def raw(ghsa="GHSA-aaaa-bbbb-cccc", rng=">= 0.10.0, < 0.18.1", fixed="0.18.1", **more):
    return {"ghsa_id": ghsa, "cve_id": None, "summary": "A  problem", "severity": "high",
            "state": "published", "withdrawn_at": None, "cvss": {"vector_string": None},
            "cwe_ids": ["CWE-287"], "published_at": "2026-10-25T19:48:01Z",
            "updated_at": "2026-12-26T15:55:00Z",
            "html_url": f"https://github.com/danbyte-net/danbyte/security/advisories/{ghsa}",
            "vulnerabilities": [{"package": {"ecosystem": "other", "name": "Danbyte"},
                                 "vulnerable_version_range": rng, "patched_versions": fixed}],
            **more}


class RangeTests(SimpleTestCase):
    def has(self, version, *rows):
        return [a["id"] for a in advisories.affecting(
            version, [advisories.normalise(r) for r in rows])]

    def test_both_ends_of_a_range(self):
        for version, hit in (("0.9.9", False), ("0.10.0", True), ("0.18.0", True),
                             ("0.18.1-dev1", True), ("0.18.1", False), ("0.22.0-dev6", False)):
            self.assertEqual(bool(self.has(version, raw())), hit, version)

    def test_a_single_version_and_one_no_longer_known(self):
        self.assertTrue(self.has("0.18.0", raw(rng="0.18.0")))
        self.assertTrue(self.has("0.18.0", raw(rng="= 0.18.0")))
        self.assertFalse(self.has("0.18.1", raw(rng="0.18.0")))
        # Not understood is not guessed.
        self.assertFalse(self.has("0.18.0", raw(rng="all versions")))
        self.assertFalse(self.has("", raw()))

    def test_drafts_and_withdrawn_ones_are_never_taken(self):
        for more in ({"state": "draft"}, {"state": "triage"},
                     {"withdrawn_at": "2026-12-01T00:00:00Z"}, {"ghsa_id": "x"}):
            self.assertIsNone(advisories.normalise(raw(**more)), more)

    def test_worst_first_with_its_fix(self):
        low = raw("GHSA-aaaa-bbbb-dddd", severity="low", rng="< 0.19.0", fixed="")
        got = advisories.affecting("0.18.0", [advisories.normalise(r) for r in (low, raw())])
        self.assertEqual([(a["severity"], a["fixed_in"], a["title"]) for a in got],
                         [("high", "0.18.1", "A problem"), ("low", "", "A problem")])

    def test_only_a_link_to_github_is_kept(self):
        self.assertEqual(advisories.normalise(raw(html_url="javascript:alert(1)"))["url"], "")


class UpdatesPageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client.force_login(get_user_model().objects.create_superuser("a", "a@x.com", "pw"))

    def updates(self, version):
        with patch("core.version.system_version", return_value={"version": version}):
            return self.client.get("/api/system/updates/").json()

    def test_the_page_names_those_the_running_version_has(self):
        with patch("core.github.list_releases", return_value=[]), \
             patch("core.advisories.fetch", return_value=[advisories.normalise(raw())]):
            refresh()
        self.assertEqual([a["id"] for a in self.updates("0.18.0")["advisories"]],
                         ["GHSA-aaaa-bbbb-cccc"])
        self.assertEqual(self.updates("0.18.1")["advisories"], [])

    def test_the_release_list_does_not_depend_on_them(self):
        found = [advisories.normalise(raw())]
        with patch("core.github.list_releases", return_value=[]), \
             patch("core.advisories.fetch", return_value=found):
            refresh()
        with patch("core.github.list_releases", return_value=[]), \
             patch("core.advisories.fetch", side_effect=OSError("403")):
            entry = refresh()
        self.assertEqual(entry["error"], "")
        self.assertEqual(entry["advisories"], found)
        with patch("core.github.list_releases", side_effect=OSError("down")), \
             patch("core.advisories.fetch") as ask:
            self.assertEqual(refresh()["advisories"], found)
        ask.assert_not_called()

    def test_no_internet_access_asks_nobody(self):
        from core.models import DeploymentSettings

        dep = DeploymentSettings.load()
        dep.disable_update_check = True
        dep.save()
        with patch("core.advisories.fetch") as ask:
            self.assertIsNone(refresh())
        ask.assert_not_called()
        self.assertNotIn("advisories", self.updates("0.18.0"))
