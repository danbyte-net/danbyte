"""Stale counts as down in SLAs: new ones from the start, existing ones with
their next period, and nothing that is closed changes (monitoring.sla_stale)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import User

from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile

from . import sla, sla_stale
from .models import SlaAgreement, SlaPeriodResult, SlaTemplate
from .sla_template import differs
from .tests_sla import _Base

NOV = datetime(2026, 11, 1, tzinfo=UTC)
UPGRADE = datetime(2026, 12, 4, 12, tzinfo=UTC)
JAN = datetime(2027, 1, 1, tzinfo=UTC)
plan = import_module("monitoring.migrations.0141_sla_switch_with_next_period").plan


def frozen_bytes(**which):
    """Everything a period keeps, as it is stored."""
    return {r.period_key: json.dumps([
        r.figures, r.units, r.incidents, r.days, r.revision, str(r.period_start),
        str(r.period_end), str(r.closed_at)], sort_keys=False)
        for r in SlaPeriodResult.objects.filter(**which)}


class _Old(_Base):
    """An agreement as the release before left it, with a host that has been
    down for long since 20 October."""

    def setUp(self):
        super().setUp()
        self.old = self.agreement
        SlaAgreement.objects.update(
            count_stale_as="unmeasured", period="month", credit_tiers=[
                {"below": 99, "credit_pct": 10}], period_fee=Decimal("1000"))
        self.old.refresh_from_db()
        self.dev, self.ip = self.device("dead", 1)
        self.member(self.dev)
        down = datetime(2026, 10, 20, tzinfo=UTC)
        self.tr(self.ip, self.ping, down, "down")
        self.tr(self.ip, self.ping, down + timedelta(hours=1), "stale")

    def refresh(self, now):
        self.old.refresh_from_db()
        with mock.patch("monitoring.sla_notify.after_refresh"):
            sla.refresh_agreement(self.old, now)
        self.old.refresh_from_db()

    def upgrade(self):
        plan(apps, None)
        self.old.refresh_from_db()

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()

    def page(self):
        r = self.client.get(f"/api/monitoring/sla-agreements/{self.old.pk}/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()


class SwitchTests(_Old):
    def setUp(self):
        super().setUp()
        # October is computed in November and frozen; November closed; December runs.
        self.refresh(datetime(2026, 10, 25, tzinfo=UTC))
        self.refresh(datetime(2026, 11, 15, tzinfo=UTC))
        self.refresh(datetime(2026, 12, 2, tzinfo=UTC))
        self.assertEqual(
            dict(SlaPeriodResult.objects.values_list("period_key", "state")),
            {"2026-09": "frozen", "2026-10": "frozen", "2026-11": "closed",
             "2026-12": "open"})

    def result(self, key):
        return SlaPeriodResult.objects.get(period_key=key)

    def test_what_is_frozen_or_closed_stays_byte_for_byte(self):
        before = frozen_bytes(state__in=["frozen", "closed"])
        self.assertEqual(self.result("2026-10").figures["credit"]["pct"], 0.0)
        self.upgrade()
        for now in (UPGRADE, UPGRADE + timedelta(days=10), JAN + timedelta(hours=1),
                    JAN + timedelta(days=20)):
            self.refresh(now)
            self.assertEqual(
                frozen_bytes(period_key__lt="2026-12"), before, now)
        # Frozen by now, under the rule it ran with.
        self.assertEqual(self.result("2026-11").state, "frozen")

    def test_the_running_period_ends_under_its_own_rule(self):
        self.upgrade()
        self.assertEqual(self.old.stale_down_from, JAN)
        self.refresh(UPGRADE)
        december = self.result("2026-12").figures
        self.assertIsNone(december["availability"])  # nothing else was measured
        self.assertEqual(december["stale_down"], {"availability": 0.0, "state": "breached"})
        self.assertEqual((self.old.count_stale_as, self.old.revision), ("unmeasured", 1))

        self.refresh(JAN + timedelta(hours=2))
        self.assertEqual(
            (self.old.count_stale_as, self.old.stale_down_from, self.old.revision),
            ("down", None, 2))
        january, december = self.result("2027-01"), self.result("2026-12")
        self.assertEqual((january.revision, january.figures["availability"]), (2, 0.0))
        self.assertEqual((december.state, december.revision, december.figures["availability"]),
                         ("closed", 1, None))
        self.assertNotIn("stale_down", december.figures)
        self.assertEqual(december.figures["credit"], None)
        rules = {r.number: r.rules["count_stale_as"] for r in self.old.revisions.all()}
        self.assertEqual(rules, {1: "unmeasured", 2: "down"})
        entry = ChangeLogEntry.objects.filter(
            object_type="monitoring.slaagreement", action="update",
            changes__has_key="count_stale_as").get()
        self.assertEqual(entry.changes["count_stale_as"]["new"], "down")
        # Once.
        self.refresh(JAN + timedelta(days=40))
        self.assertEqual(self.old.revision, 2)

    def test_a_server_that_was_off_over_the_turn(self):
        self.upgrade()
        self.refresh(JAN + timedelta(days=3))
        self.assertIsNone(self.result("2026-12").figures["availability"])
        self.assertEqual(self.result("2027-01").figures["availability"], 0.0)

    def test_one_that_chose_down_before(self):
        SlaAgreement.objects.update(count_stale_as="down")
        self.refresh(UPGRADE)
        before = frozen_bytes()
        self.upgrade()
        self.assertIsNone(self.old.stale_down_from)
        self.refresh(UPGRADE)
        self.assertEqual(frozen_bytes(), before)
        self.assertEqual(self.old.revision, 1)

    def test_what_the_page_and_the_note_say(self):
        self.tr(self.ip, self.ping, datetime(2026, 12, 3, tzinfo=UTC), "up")
        self.upgrade()
        self.refresh(UPGRADE)
        self.login(User.objects.create_superuser("chief", "r@a.c", "x"))
        with mock.patch("django.utils.timezone.now", return_value=UPGRADE):
            said = self.page()["stale_change"]
            (link,) = sla_stale.differing()
        self.assertEqual((said["now"], said["done"]), (100.0, False))
        self.assertAlmostEqual(said["then"], 42.86, places=1)
        self.assertIn("100.00% this period, 42.8", link["label"])
        self.assertEqual(link["page"], f"/monitoring/sla/{self.old.pk}")
        # Who sees no member gets the date and no figure.
        user = User.objects.create_user("limited", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="sla", object_types=["slaagreement"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        with mock.patch("django.utils.timezone.now", return_value=UPGRADE):
            page = self.page()
        self.assertEqual((page["stale_change"]["now"], page["stale_change"]["then"]), (None, None))
        self.assertIsNone(page["current"]["figures"]["stale_down"])


class RollingTests(_Old):
    def test_it_changes_with_the_upgrade_and_says_from_what(self):
        SlaAgreement.objects.update(period="rolling_30")
        self.tr(self.ip, self.ping, UPGRADE - timedelta(days=3), "up")
        self.upgrade()
        self.refresh(UPGRADE + timedelta(days=30))  # whenever it is computed next
        self.assertEqual(self.old.count_stale_as, "down")
        self.assertEqual((self.old.stale_switched["before"], self.old.revision), (100.0, 2))
        said = sla_stale.told(self.old, None, True)
        with mock.patch("monitoring.sla_stale.timezone.now",
                        return_value=UPGRADE + timedelta(days=31)):
            said = sla_stale.told(self.old, None, True)
            self.assertTrue(said["done"])
        with mock.patch("monitoring.sla_stale.timezone.now",
                        return_value=UPGRADE + timedelta(days=70)):
            self.assertIsNone(sla_stale.told(self.old, None, True))


class ChoosingTests(_Old):
    def setUp(self):
        super().setUp()
        self.refresh(datetime(2026, 12, 2, tzinfo=UTC))
        self.upgrade()
        self.login(User.objects.create_superuser("chief", "r@a.c", "x"))

    def patch(self, **body):
        r = self.client.patch(f"/api/monitoring/sla-agreements/{self.old.pk}/", body,
                              content_type="application/json")
        self.old.refresh_from_db()
        return r

    def test_another_edit_leaves_it_waiting(self):
        self.assertEqual(self.patch(name="Silver", count_stale_as="unmeasured").status_code, 200)
        self.assertEqual(self.old.stale_down_from, JAN)

    def test_keeping_not_measured_is_a_choice_that_stays(self):
        self.patch(count_stale_as="unmeasured", stale_down_from=None)
        self.refresh(JAN + timedelta(days=40))
        self.assertEqual((self.old.count_stale_as, self.old.revision), ("unmeasured", 1))

    def test_down_right_away(self):
        self.patch(count_stale_as="down")
        self.assertEqual((self.old.stale_down_from, self.old.revision), (None, 2))

    def test_the_date_cannot_be_set(self):
        self.assertEqual(self.patch(stale_down_from="2030-01-01T00:00:00Z").status_code, 400)

    def test_new_ones_and_templates(self):
        r = self.client.post("/api/monitoring/sla-agreements/", {
            "name": "New", "target_pct": "99"}, content_type="application/json")
        self.assertEqual((r.status_code, r.json()["count_stale_as"], r.json()["stale_change"]),
                         (201, "down", None))
        template = SlaTemplate.objects.create(
            tenant=self.tenant, name="T", target_pct=Decimal("99"), count_stale_as="unmeasured")
        plan(apps, None)
        template.refresh_from_db()
        self.assertEqual(template.count_stale_as, "down")
        # It changes by itself: not something to sync.
        self.assertNotIn("count_stale_as", differs(self.old, template))
