"""What's new: the shipped release files, the per-user rules, the endpoints,
and when a release's first run is recorded."""
from __future__ import annotations

import json
import re
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from auth_api.models import UserProfile
from core import whats_new as wn
from core.models import DeploymentSettings

User = get_user_model()
ROOT = Path(settings.BASE_DIR)


def _routes() -> set[str]:
    """Every path the SPA can navigate to, from the generated route tree."""
    text = (ROOT / "frontend" / "src" / "routeTree.gen.ts").read_text(encoding="utf-8")
    block = text.split("export interface FileRoutesByTo {", 1)[1].split("}", 1)[0]
    return set(re.findall(r"^\s*'([^']+)':", block, re.M))


def _route_exists(path: str, routes: set[str]) -> bool:
    path = path.split("?", 1)[0].split("#", 1)[0].rstrip("/") or "/"
    for route in routes:
        pattern = "^" + re.sub(r"\\\$[A-Za-z_]+", "[^/]+", re.escape(route)) + "$"
        if re.match(pattern, path):
            return True
    return False


class ShippedContentTests(SimpleTestCase):
    def test_every_file_parses_and_versions_are_unique(self):
        releases = wn.load_strict()
        self.assertTrue(releases)
        versions = [r.version for r in releases]
        self.assertEqual(len(versions), len(set(versions)))
        self.assertEqual(sorted(p.stem for p in wn.CONTENT_DIR.glob("*.json")),
                         sorted(versions))

    def test_every_link_is_a_real_route(self):
        routes = _routes()
        self.assertIn("/floorplans", routes)
        for rel in wn.load_strict():
            for item in rel.items:
                if item.to:
                    self.assertTrue(_route_exists(item.to, routes),
                                    f"{rel.version}: {item.title} → {item.to}")

    def test_every_image_exists(self):
        for rel in wn.load_strict():
            for item in rel.items:
                if item.image:
                    path = ROOT / wn.IMAGE_ROOT / rel.version / item.image
                    self.assertTrue(path.is_file(), f"{rel.version}: {path}")

    def test_every_docs_link_has_a_page(self):
        for rel in wn.load_strict():
            for item in rel.items:
                if item.docs:
                    page = item.docs.split("#", 1)[0].rstrip("/")
                    self.assertTrue((ROOT / "docs" / f"{page}.md").is_file()
                                    or (ROOT / "docs" / page / "index.md").is_file(),
                                    f"{rel.version}: {item.docs}")

    def test_newest_first(self):
        versions = [r.version for r in wn.load_strict()]
        self.assertEqual(versions, sorted(
            versions, key=lambda v: tuple(int(n) for n in v.split(".")), reverse=True))


def _release(version, *items, title=""):
    return {"version": version, "date": "2026-12-01", "title": title,
            "items": list(items) or [{"title": "T", "body": "B"}]}


class ParserTests(SimpleTestCase):
    def _bad(self, raw, name=""):
        with self.assertRaises(wn.WhatsNewError):
            wn.parse_release(raw, name)

    def test_a_good_release(self):
        rel = wn.parse_release(_release("1.2.0", {"title": "A", "body": "b", "to": "/x",
                                                  "image": "a.webp", "audience": "admin"}),
                               "1.2.0.json")
        self.assertEqual(rel.items[0].audience, "admin")
        d = rel.as_dict(admin=True, release_url=None)
        self.assertEqual(d["items"][0]["image"], "/whats-new/1.2.0/a.webp")
        self.assertEqual(rel.as_dict(admin=False, release_url=None)["items"], [])

    def test_rejects_what_does_not_follow_the_format(self):
        self._bad(_release("1.2.0-dev1"))
        self._bad(_release("1.2.0"), "1.3.0.json")
        self._bad({**_release("1.2.0"), "date": "soon"})
        self._bad({**_release("1.2.0"), "items": []})
        self._bad({**_release("1.2.0"), "extra": 1})
        self._bad(_release("1.2.0", {"title": "A", "body": "b", "audience": "ops"}))
        self._bad(_release("1.2.0", {"title": "A", "body": "b", "to": "https://x"}))
        self._bad(_release("1.2.0", {"title": "A", "body": "b", "image": "a.png"}))
        self._bad(_release("1.2.0", {"title": "A", "body": "b", "image": "../a.webp"}))
        self._bad(_release("1.2.0", {"title": "", "body": "b"}))
        self._bad(_release("1.2.0", *[{"title": f"{n}", "body": "b", "image": f"{n}.webp"}
                                      for n in range(7)]))

    def test_a_version_shipped_twice_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("1.0.0.json", "1.1.0.json"):
                (Path(tmp) / name).write_text(json.dumps(_release("1.0.0")))
            with self.assertRaises(wn.WhatsNewError):
                wn.load_strict(Path(tmp))


class VersionTests(SimpleTestCase):
    def test_dev_builds_count_as_their_release(self):
        self.assertEqual(wn.current_release("0.21.0-dev3"), "0.21.0")
        self.assertEqual(wn.current_release("0.21.0-rc1"), "0.21.0")
        self.assertEqual(wn.current_release("0.21.1"), "0.21.1")
        self.assertTrue(wn.is_after("0.21.0", "0.20.9"))
        self.assertTrue(wn.is_after("0.21.10", "0.21.9"))
        self.assertFalse(wn.is_after("0.21.0", "0.21.0-dev3"))
        self.assertTrue(wn.is_after("0.21.0", None))


R20 = wn.parse_release(_release("0.20.0", {"title": "Twenty", "body": "b"}))
R21 = wn.parse_release(_release("0.21.0", {"title": "Maps", "body": "b", "to": "/floorplans"},
                                {"title": "Admins only", "body": "b", "audience": "admin"}))
R22 = wn.parse_release(_release("0.22.0", {"title": "Next", "body": "b"}))
R23_ADMIN = wn.parse_release(_release("0.23.0", {"title": "Ops", "body": "b",
                                                 "audience": "admin"}))


class _Rules(APITestCase):
    releases = (R22, R21, R20)
    version = "0.21.0-dev3"

    def setUp(self):
        for target, value in (("core.whats_new.releases", self.releases),
                              ("core.whats_new.system_version",
                               {"version": self.version, "commit": "", "tag": ""})):
            p = patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.t0 = timezone.now() - timedelta(days=30)
        dep = DeploymentSettings.load()
        dep.version_first_seen = {}
        dep.disable_update_check = False
        dep.release_repo_url = ""
        dep.whats_new_enabled = True
        dep.save()

    def first_ran(self, **releases):
        dep = DeploymentSettings.load()
        dep.version_first_seen = {k.replace("_", "."): v.isoformat()
                                  for k, v in releases.items()}
        dep.save()

    def user(self, name="u", joined=None, superuser=False, prefs=None, profile=True):
        make = User.objects.create_superuser if superuser else User.objects.create_user
        u = make(name, f"{name}@e.com", "x")
        if joined is not None:
            User.objects.filter(pk=u.pk).update(date_joined=joined)
            u.refresh_from_db()
        if profile:
            UserProfile.objects.create(user=u, prefs=prefs or {})
        return u

    def get(self, user):
        self.client.force_login(user)
        r = self.client.get("/api/whats-new/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def seen(self, user, body=None):
        self.client.force_login(user)
        r = self.client.post("/api/whats-new/seen/", body or {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def stored(self, user):
        return UserProfile.objects.get(user=user).prefs.get("whats_new", {})


class RuleTests(_Rules):
    def test_joined_before_the_release_first_ran_sees_it(self):
        self.first_ran(**{"0_21_0": self.t0 + timedelta(days=10)})
        u = self.user(joined=self.t0)
        d = self.get(u)
        self.assertEqual(d["current"], "0.21.0")
        # 0.22.0 is newer than the running build, 0.20.0 has no record: they
        # joined before every record, so everything up to now is new to them.
        self.assertEqual([r["version"] for r in d["pending"]], ["0.21.0", "0.20.0"])
        self.assertIsNone(d["seen"])
        self.assertEqual(self.stored(u), {})

    def test_joined_after_the_release_first_ran_sees_nothing_and_is_marked_seen(self):
        self.first_ran(**{"0_21_0": self.t0})
        u = self.user(joined=self.t0 + timedelta(days=1))
        d = self.get(u)
        self.assertEqual(d["pending"], [])
        self.assertEqual(d["seen"], "0.21.0")
        self.assertEqual(self.stored(u)["seen"], "0.21.0")
        self.assertEqual([r["version"] for r in d["history"]], ["0.21.0", "0.20.0"])

    def test_joined_between_two_releases_sees_only_the_later_one(self):
        self.first_ran(**{"0_20_0": self.t0, "0_21_0": self.t0 + timedelta(days=10)})
        u = self.user(joined=self.t0 + timedelta(days=5))
        self.assertEqual([r["version"] for r in self.get(u)["pending"]], ["0.21.0"])

    def test_several_missed_releases_newest_first(self):
        u = self.user(prefs={"whats_new": {"seen": "0.19.0"}})
        with patch("core.whats_new.system_version",
                   return_value={"version": "0.22.0", "commit": "", "tag": ""}):
            d = self.get(u)
        self.assertEqual([r["version"] for r in d["pending"]], ["0.22.0", "0.21.0", "0.20.0"])

    def test_seen_moves_forward_and_is_idempotent(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        self.assertEqual([r["version"] for r in self.get(u)["pending"]], ["0.21.0"])
        d = self.seen(u)
        self.assertEqual(d["pending"], [])
        self.assertEqual(d["seen"], "0.21.0")
        self.seen(u)
        self.assertEqual(self.stored(u), {"seen": "0.21.0"})

    def test_muted_user_still_gets_the_content(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0", "muted": True}})
        d = self.get(u)
        self.assertTrue(d["muted"])
        self.assertEqual([r["version"] for r in d["pending"]], ["0.21.0"])
        self.assertTrue(d["history"])

    def test_mute_without_marking_seen(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        d = self.seen(u, {"muted": True, "advance": False})
        self.assertTrue(d["muted"])
        self.assertEqual(self.stored(u), {"seen": "0.20.0", "muted": True})
        d = self.seen(u, {"muted": False})
        self.assertEqual(self.stored(u), {"seen": "0.21.0", "muted": False})

    def test_bad_body_is_400(self):
        u = self.user()
        self.client.force_login(u)
        self.assertEqual(self.client.post("/api/whats-new/seen/", {"muted": "yes"},
                                          format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/whats-new/seen/", {"advance": 1},
                                          format="json").status_code, 400)

    def test_deployment_switch_off_is_reported_and_content_stays(self):
        dep = DeploymentSettings.load()
        dep.whats_new_enabled = False
        dep.save()
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        d = self.get(u)
        self.assertFalse(d["enabled"])
        self.assertEqual([r["version"] for r in d["pending"]], ["0.21.0"])

    def test_admin_items_are_hidden_from_others(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        items = [i["title"] for i in self.get(u)["pending"][0]["items"]]
        self.assertEqual(items, ["Maps"])
        admin = self.user("root", superuser=True, prefs={"whats_new": {"seen": "0.20.0"}})
        items = [i["title"] for i in self.get(admin)["pending"][0]["items"]]
        self.assertEqual(items, ["Maps", "Admins only"])

    def test_downgrade_shows_nothing_and_keeps_seen(self):
        u = self.user(prefs={"whats_new": {"seen": "0.22.0"}})
        d = self.get(u)
        self.assertEqual(d["pending"], [])
        self.seen(u)
        self.assertEqual(self.stored(u)["seen"], "0.22.0")

    def test_sso_user_made_on_first_login_has_no_profile_yet(self):
        self.first_ran(**{"0_21_0": self.t0})
        u = self.user("sso-person", profile=False)
        d = self.get(u)
        self.assertEqual(d["pending"], [])
        self.assertEqual(self.stored(u)["seen"], "0.21.0")

    def test_release_url_follows_the_repo_and_hides_offline(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        url = self.get(u)["pending"][0]["release_url"]
        self.assertEqual(url, "https://github.com/danbyte-net/danbyte/releases/tag/v0.21.0")
        dep = DeploymentSettings.load()
        dep.disable_update_check = True
        dep.save()
        self.assertIsNone(self.get(u)["pending"][0]["release_url"])

    def test_get_records_a_release_migrate_did_not(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        self.get(u)
        self.assertIn("0.21.0", DeploymentSettings.load().version_first_seen)


class NoFileTests(_Rules):
    releases = (R23_ADMIN, R21, R20)
    version = "0.21.1"

    def test_a_release_without_a_file_opens_nothing_and_seen_advances(self):
        u = self.user(prefs={"whats_new": {"seen": "0.21.0"}})
        d = self.get(u)
        self.assertEqual(d["pending"], [])
        self.assertEqual(self.stored(u)["seen"], "0.21.1")

    def test_a_release_with_only_admin_items_is_skipped_for_others(self):
        u = self.user(prefs={"whats_new": {"seen": "0.21.0"}})
        with patch("core.whats_new.system_version",
                   return_value={"version": "0.23.0", "commit": "", "tag": ""}):
            d = self.get(u)
        self.assertEqual(d["pending"], [])
        self.assertEqual([r["version"] for r in d["history"]], ["0.21.0", "0.20.0"])


class AccessTests(_Rules):
    def test_signed_out_is_refused(self):
        self.assertIn(self.client.get("/api/whats-new/").status_code, (401, 403))
        self.assertIn(self.client.post("/api/whats-new/seen/").status_code, (401, 403))

    def test_upgrade_steps_only_for_deployment_admins(self):
        u = self.user(prefs={"whats_new": {"seen": "0.20.0"}})
        self.assertNotIn("pending_upgrade_notes", self.get(u))
        admin = self.user("root", superuser=True)
        self.assertIsInstance(self.get(admin)["pending_upgrade_notes"], int)

    def test_one_user_marking_seen_leaves_another_alone(self):
        a = self.user("a", prefs={"whats_new": {"seen": "0.20.0"}})
        b = self.user("b", prefs={"whats_new": {"seen": "0.20.0"}})
        self.seen(a)
        self.assertEqual(self.stored(b), {"seen": "0.20.0"})


class FirstRunTests(TestCase):
    def setUp(self):
        p = patch("core.whats_new.system_version",
                  return_value={"version": "0.21.0-dev3", "commit": "", "tag": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_recorded_once_per_release(self):
        dep = DeploymentSettings.load()
        dep.version_first_seen = {}
        dep.save()
        self.assertTrue(wn.record_first_run())
        first = DeploymentSettings.load().version_first_seen
        self.assertEqual(list(first), ["0.21.0"])
        self.assertFalse(wn.record_first_run())
        self.assertFalse(wn.record_first_run("0.21.0"))
        self.assertEqual(DeploymentSettings.load().version_first_seen, first)
        self.assertTrue(wn.record_first_run("0.22.0-dev1"))
        self.assertEqual(sorted(DeploymentSettings.load().version_first_seen),
                         ["0.21.0", "0.22.0"])

    def test_a_fresh_row_records_the_release_it_starts_on(self):
        DeploymentSettings.objects.all().delete()
        with patch("core.version.system_version",
                   return_value={"version": "0.21.0-dev3", "commit": "", "tag": ""}):
            self.assertTrue(wn.record_first_run())
        self.assertEqual(list(DeploymentSettings.load().version_first_seen), ["0.21.0"])

    def test_post_migrate_records(self):
        from django.apps import apps

        dep = DeploymentSettings.load()
        dep.version_first_seen = {}
        dep.save()
        wn.record_after_migrate(sender=apps.get_app_config("core"), apps=apps)
        self.assertIn("0.21.0", DeploymentSettings.load().version_first_seen)


BEFORE = ("core", "0071_deploymentsettings_vault_allow_http")
AFTER = ("core", "0072_deploymentsettings_whats_new")


class MigrationTests(TestCase):
    """The migration on an upgraded and on a fresh database, then the
    post_migrate record: an install upgrading to 0.21 shows its highlights to
    the people who were there, a fresh install shows them to nobody."""

    def setUp(self):
        for target in ("core.whats_new.system_version", "core.version.system_version"):
            p = patch(target, return_value={"version": "0.21.0-dev3", "commit": "", "tag": ""})
            p.start()
            self.addCleanup(p.stop)
        p = patch("core.whats_new.releases", return_value=(R21,))
        p.start()
        self.addCleanup(p.stop)

    def _migrate(self, target):
        ex = MigrationExecutor(connection)
        ex.migrate([target])
        return ex.loader.project_state([target]).apps

    def _forward_then_record(self):
        from django.apps import apps

        state = self._migrate(AFTER)
        wn.record_after_migrate(sender=apps.get_app_config("core"), apps=state)

    def test_upgrade_shows_the_highlights_to_existing_users(self):
        old = self._migrate(BEFORE).get_model("core", "DeploymentSettings")
        old.objects.all().delete()
        old.objects.create(pk=1)
        existing = User.objects.create_user("old", "o@e.com", "x")
        User.objects.filter(pk=existing.pk).update(
            date_joined=timezone.now() - timedelta(days=200))
        existing.refresh_from_db()
        self._forward_then_record()
        dep = DeploymentSettings.load()
        self.assertTrue(dep.whats_new_enabled)
        self.assertEqual(list(dep.version_first_seen), ["0.21.0"])
        state = wn.state_for(existing)
        self.assertEqual([r["version"] for r in state["pending"]], ["0.21.0"])

    def test_fresh_install_shows_nothing(self):
        old = self._migrate(BEFORE).get_model("core", "DeploymentSettings")
        old.objects.all().delete()
        self._forward_then_record()
        self.assertEqual(list(DeploymentSettings.load().version_first_seen), ["0.21.0"])
        admin = User.objects.create_superuser("first", "f@e.com", "x")
        state = wn.state_for(admin, admin=True)
        self.assertEqual(state["pending"], [])
        self.assertEqual(state["seen"], "0.21.0")
