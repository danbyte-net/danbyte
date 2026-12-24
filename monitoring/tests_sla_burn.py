"""Multi-window burn-rate alerts: a sharp outage pages, a slow leak tickets,
recovery resolves, a flap inside the hour stays quiet."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.core import mail
from rest_framework.test import APITestCase

from . import sla_burn
from .models import CheckState, MonitoringEngine, MonitoringGap, SlaAgreement
from .tests_sla import NOW
from .tests_sla_notify import A, _Alerting

M = timedelta(minutes=1)


class BurnAlertTests(_Alerting):
    # Gold's target is 99 %: a 1 % budget, so 14.4x is 14.4 % down.

    def run_at(self, when):
        self.agreement.refresh_from_db()
        return sla_burn.evaluate(self.agreement, when)

    def test_a_sharp_outage_pages_fast_not_slow(self):
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        state = self.run_at(NOW)
        self.assertTrue(state["fast"]["firing"])
        self.assertFalse(state["slow"]["firing"])  # 10 min of 6 h is 2.8x
        self.assertEqual(self.subjects(), ["SLA budget burning fast: Gold"])
        self.assertIn("1 h at 16.67x", mail.outbox[0].body)

    def test_a_slow_leak_tickets_but_does_not_page(self):
        # Three minutes down every half hour: 10 % over 1 h and over 6 h.
        for k in range(12):
            start = NOW - 10 * M - k * 30 * M
            self.tr(self.ip, self.ping, start, "down")
            self.tr(self.ip, self.ping, start + 3 * M, "up")
        state = self.run_at(NOW)
        self.assertFalse(state["fast"]["firing"])
        self.assertTrue(state["slow"]["firing"])
        self.assertEqual(len(mail.outbox), 1)

    def test_recovery_resolves_once(self):
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        self.run_at(NOW)
        self.tr(self.ip, self.ping, NOW, "up")
        state = self.run_at(NOW + 10 * M)  # the 5-minute window is clean
        self.assertFalse(state["fast"]["firing"])
        self.assertEqual(self.subjects()[-1], "SLA budget burn resolved: Gold")
        n = len(mail.outbox)
        self.run_at(NOW + 11 * M)
        self.assertEqual(len(mail.outbox), n)

    def test_no_end_while_a_member_is_down_for_long(self):
        """With the rule that leaves out what is down for long."""
        SlaAgreement.objects.update(count_stale_as="unmeasured")
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        self.run_at(NOW)
        self.tr(self.ip, self.ping, NOW, "stale")
        state = self.run_at(NOW + 90 * M)
        self.assertIsNone(state["fast"]["short"])
        self.assertTrue(state["fast"]["firing"])
        self.assertEqual(len(self.subjects()), 1)
        self.tr(self.ip, self.ping, NOW + 100 * M, "up")
        self.run_at(NOW + 110 * M)
        self.assertEqual(self.subjects()[-1], "SLA budget burn resolved: Gold")

    def test_no_end_while_nobody_can_look(self):
        engine = MonitoringEngine.objects.create(
            tenant=self.tenant, name="Edge", slug="edge", kind="remote")
        CheckState.objects.update(engine=engine, interval_seconds=300)
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        self.run_at(NOW)
        MonitoringGap.objects.create(
            kind="engine", tenant=self.tenant, engine=engine, name="Edge", starts_at=NOW)
        self.assertTrue(self.run_at(NOW + 90 * M)["fast"]["firing"])
        self.assertEqual(len(self.subjects()), 1)

    def test_down_that_goes_on_as_stale_keeps_burning(self):
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        self.run_at(NOW)
        self.tr(self.ip, self.ping, NOW, "stale")
        state = self.run_at(NOW + 90 * M)
        self.assertEqual((state["fast"]["firing"], state["fast"]["short"]), (True, 100.0))
        self.assertNotIn("SLA budget burn resolved: Gold", self.subjects())

    def test_a_flap_inside_the_hour_is_silent(self):
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        self.run_at(NOW)
        self.tr(self.ip, self.ping, NOW, "up")
        self.run_at(NOW + 10 * M)
        n = len(mail.outbox)
        self.tr(self.ip, self.ping, NOW + 12 * M, "down")
        state = self.run_at(NOW + 20 * M)
        self.assertTrue(state["fast"]["firing"])
        self.assertFalse(state["fast"]["notified"])
        self.assertEqual(len(mail.outbox), n)
        # ...and an unannounced firing ends without a "resolved".
        self.tr(self.ip, self.ping, NOW + 20 * M, "up")
        self.run_at(NOW + 30 * M)
        self.assertEqual(len(mail.outbox), n)

    def test_still_firing_does_not_repeat(self):
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        self.run_at(NOW)
        self.run_at(NOW + M)
        self.assertEqual(len(mail.outbox), 1)

    def test_a_rule_switched_off_is_not_computed(self):
        rules = self.agreement.burn_alerts
        for r in rules:
            r["on"] = False
        self.agreement.burn_alerts = rules
        self.agreement.save()
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        sla_burn.run(NOW)
        self.assertEqual(SlaAgreement.objects.get(pk=self.agreement.pk).burn_state, {})
        self.assertEqual(mail.outbox, [])

    def test_state_is_kept_without_channels(self):
        self.agreement.notify_channels.clear()
        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        sla_burn.run(NOW)
        state = SlaAgreement.objects.get(pk=self.agreement.pk).burn_state
        self.assertTrue(state["fast"]["firing"])
        self.assertEqual(mail.outbox, [])


class BurnRuleValidationTests(_Alerting):
    def test_rules_are_checked(self):
        ok = sla_burn.validate_rules(
            [{"name": "fast", "long_min": 60, "short_min": 5, "burn": "14.4"}]
        )
        self.assertEqual(ok[0]["burn"], 14.4)
        self.assertTrue(ok[0]["on"])
        for bad in (
            [{"name": "x", "long_min": 5, "short_min": 60, "burn": 2}],
            [{"name": "x", "long_min": 60, "short_min": 5, "burn": 0}],
            [{"name": "x", "long_min": 60, "short_min": 5, "burn": 2}] * 2,
            [{"name": "", "long_min": 60, "short_min": 5, "burn": 2}],
            "nope",
            # Not finite: NaN and infinity pass "above 0" (#274).
            [{"name": "x", "long_min": 60, "short_min": 5, "burn": "nan"}],
            [{"name": "x", "long_min": 60, "short_min": 5, "burn": "inf"}],
            [{"name": "x", "long_min": float("inf"), "short_min": 5, "burn": 2}],
            [{"name": "x", "long_min": 60, "short_min": float("-inf"), "burn": 2}],
        ):
            with self.assertRaises(ValueError):
                sla_burn.validate_rules(bad)


class BurnApiTests(_Alerting, APITestCase):
    def setUp(self):
        super().setUp()
        admin = User.objects.create_superuser("admin", "a@b.c", "pw")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_rules_save_and_are_validated(self):
        url = f"{A}{self.agreement.id}/"
        r = self.client.patch(url, {"burn_alerts": [
            {"name": "fast", "long_min": 30, "short_min": 2, "burn": 20, "on": True},
        ]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["burn_alerts"][0]["long_min"], 30)
        bad = self.client.patch(url, {"burn_alerts": [
            {"name": "fast", "long_min": 5, "short_min": 30, "burn": 20},
        ]}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("burn_alerts", bad.json())

    def test_numbers_that_are_not_finite_are_a_400(self):
        """NaN or infinity reached the jsonb column or int() as a 500 (#274)."""
        url = f"{A}{self.agreement.id}/"
        for burn in ("nan", "inf", "Infinity"):
            r = self.client.patch(url, {"burn_alerts": [
                {"name": "fast", "long_min": 60, "short_min": 5, "burn": burn},
            ]}, format="json")
            self.assertEqual(r.status_code, 400, burn)
            self.assertEqual(r.json(), {"burn_alerts": ["fast: burn must be a number above 0."]})
        # A JSON number this large parses as infinity.
        for body in ('{"burn_alerts": [{"name": "fast", "long_min": 1e999, '
                     '"short_min": 5, "burn": 2}]}',
                     '{"burn_alerts": [{"name": "fast", "long_min": 60, '
                     '"short_min": 5, "burn": 1e999}]}',
                     '{"alert_burn_rate": 1e999}'):
            r = self.client.patch(url, body, content_type="application/json")
            self.assertEqual(r.status_code, 400, body)
        # The period-long pace: NaN would be saved, then fail every render.
        before = SlaAgreement.objects.get(pk=self.agreement.pk).alert_burn_rate
        for rate in ("nan", "inf"):
            r = self.client.patch(url, {"alert_burn_rate": rate}, format="json")
            self.assertEqual(r.status_code, 400, rate)
        self.assertEqual(SlaAgreement.objects.get(pk=self.agreement.pk).alert_burn_rate, before)

    def test_current_carries_the_burn(self):
        from . import sla

        self.tr(self.ip, self.ping, NOW - 10 * M, "down")
        sla.refresh_agreement(self.agreement, now=NOW)
        sla_burn.evaluate(self.agreement, NOW, send=False)
        row = next(x for x in self.client.get(A).json()["results"]
                   if x["id"] == str(self.agreement.id))
        self.assertTrue(row["current"]["burn"]["fast"]["firing"])
