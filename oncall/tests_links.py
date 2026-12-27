"""The acknowledge link: what it does without signing in, and all it must not."""
from __future__ import annotations

import datetime as dt
import re
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from api.models import Contact
from audit.models import ChangeLogEntry
from core.models import Tenant
from monitoring.models import Alert

from . import links
from .models import AlertDelivery, OnCallAlert, OnCallShift
from .tests_steps import Alerts

LOOK = "/api/oncall/acknowledge/look/"
ACK = "/api/oncall/acknowledge/"
SAME = b'{"detail":"This link has ended."}'


class LinkTests(Alerts):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.one, self.two = self.alert(ack_note="secret note"), self.alert()
        self.begin(self.one, self.two)
        self.token = self.token_of(mail.outbox[0])
        # Nobody is signed in, and a real CSRF check would run.
        self.client = APIClient(enforce_csrf_checks=True)

    def token_of(self, message):
        return re.search(r"/acknowledge#([\w-]{43})", message.body)[1]

    def ask(self, url, token=None, **kw):
        return self.client.post(url, {"token": self.token if token is None else token},
                                format="json", **kw)

    def ended(self, token=None):
        for url in (LOOK, ACK):
            r = self.ask(url, token)
            self.assertEqual((r.status_code, r.content), (404, SAME), url)
            self.assertEqual(r["Cache-Control"], "no-store")

    # ── what it does ────────────────────────────────────────────────────
    def test_look_changes_nothing(self):
        def everything():
            return [list(m.objects.order_by("pk").values()) for m in (
                Alert, AlertDelivery, OnCallAlert, ChangeLogEntry, Contact)]

        before = everything()
        for _ in range(3):
            r = self.ask(LOOK)
            self.assertEqual(r.status_code, 200)
        self.assertEqual(everything(), before)
        self.assertEqual(r["Cache-Control"], "no-store")
        self.assertFalse(r.cookies)
        got = r.json()
        self.assertEqual(set(got), {"contact_name", "team_names", "alerts"})
        self.assertEqual((got["contact_name"], got["team_names"]), ("Anna", ["Network"]))
        self.assertEqual(set(got["alerts"][0]), {
            "title", "target", "severity", "opened_at", "state", "acknowledged_by",
            "acknowledged_at"})
        self.assertEqual({a["state"] for a in got["alerts"]}, {"open"})
        self.assertEqual(got["alerts"][0]["title"], "HTTPS is down")
        for never in ("secret note", "@example.com", str(self.one.pk), str(self.tenant.pk)):
            self.assertNotIn(never, r.content.decode())

    def test_acknowledge(self):
        r = self.ask(ACK)
        self.assertEqual(r.status_code, 200)
        self.assertEqual({(a["state"], a["acknowledged_by"]) for a in r.json()["alerts"]},
                         {("acknowledged", "Anna")})
        for a in Alert.objects.all():
            self.assertEqual((a.acknowledged_by_contact, a.acknowledged_by), (self.anna, None))
            self.assertIsNotNone(a.acknowledged_at)
        log = ChangeLogEntry.objects.filter(cause="From an on-call mail")
        self.assertEqual({(e.user_name, e.user_id, e.object_type) for e in log},
                         {("Anna", None, "api.ipaddress")})
        self.assertEqual(log.count(), 2)
        first = Alert.objects.get(pk=self.one.pk).acknowledged_at
        # Again: the same answer, and nothing is written twice.
        self.assertEqual(self.ask(ACK).json(), r.json())
        self.assertEqual(Alert.objects.get(pk=self.one.pk).acknowledged_at, first)
        self.assertEqual(log.count(), 2)
        self.to()
        self.later(16)
        self.assertEqual(self.to(), [])

    def test_only_what_is_still_open(self):
        self.resolve(self.one)
        self.two.acknowledged_at, self.two.acknowledged_by = self.now, self.admin
        self.two.save()
        got = self.ask(ACK).json()["alerts"]
        self.assertEqual({(a["state"], a["acknowledged_by"]) for a in got},
                         {("resolved", ""), ("acknowledged", "root")})
        self.assertFalse(Alert.objects.filter(acknowledged_by_contact__isnull=False).exists())

    def test_only_the_alerts_of_this_mail(self):
        other = self.alert()
        self.ask(ACK)
        other.refresh_from_db()
        self.assertIsNone(other.acknowledged_at)

    def test_a_user_name_that_is_an_address(self):
        who = User.objects.create_user("carla@corp.example", password="x")
        Alert.objects.update(acknowledged_at=self.now, acknowledged_by=who)
        body = self.ask(LOOK).content.decode()
        self.assertNotIn("corp.example", body)
        self.assertIn('"acknowledged_by":"carla"', body)

    def test_a_session_counts_for_nothing(self):
        self.client.force_login(User.objects.create_user("nobody", password="x"))
        self.assertEqual(self.ask(LOOK).status_code, 200)  # and no CSRF token was asked

    # ── all that is wrong gives one answer ──────────────────────────────
    def test_wrong_tokens(self):
        self.ended("A" * 43)
        for bad in ("", "x", self.token[:-1], self.token + "A", "\x00" * 43, "é" * 43,
                    links.digest(self.token)):
            self.ended(bad)
        for body in ({}, {"token": None}, {"token": 5}, {"token": [self.token]},
                     {"token": {"a": 1}}):
            for url in (LOOK, ACK):
                r = self.client.post(url, body, format="json")
                self.assertEqual((r.status_code, r.content), (404, SAME), body)
        self.assertFalse(Alert.objects.filter(acknowledged_at__isnull=False).exists())

    def test_a_token_in_the_address_is_not_read(self):
        r = self.client.post(f"{LOOK}?token={self.token}", {}, format="json")
        self.assertEqual((r.status_code, r.content), (404, SAME))
        self.assertEqual(self.client.get(f"{LOOK}?token={self.token}").status_code, 405)

    def test_all_resolved(self):
        self.resolve(self.one)
        self.assertEqual(self.ask(LOOK).status_code, 200)
        self.resolve(self.two)
        self.ended()

    def test_seven_days(self):
        AlertDelivery.objects.update(claimed_at=self.now - dt.timedelta(days=6, hours=23))
        self.assertEqual(self.ask(LOOK).status_code, 200)
        AlertDelivery.objects.update(claimed_at=self.now - dt.timedelta(days=7, minutes=1))
        self.ended()

    def test_the_person_left_the_team(self):
        OnCallShift.objects.filter(contact=self.anna).delete()
        self.assertEqual(self.ask(LOOK).status_code, 200)  # still in the rotation
        self.net.rotations.get().members.filter(contact=self.anna).delete()
        self.ended()
        self.net.second = self.anna
        self.net.save()
        self.assertEqual(self.ask(LOOK).status_code, 200)

    def test_an_old_rotation_does_not_count(self):
        OnCallShift.objects.filter(contact=self.anna).delete()
        self.rotation(self.net, self.bo, first=self.now.date() - dt.timedelta(days=2))
        self.ended()

    def test_the_account_is_off(self):
        user = User.objects.create_user("anna", email="anna@example.com")
        Contact.objects.filter(pk=self.anna.pk).update(user=user)
        self.assertEqual(self.ask(LOOK).status_code, 200)
        user.is_active = False
        user.save()
        self.ended()

    def test_the_address_changed(self):
        Contact.objects.filter(pk=self.anna.pk).update(email="new@example.com")
        self.ended()

    def test_the_contact_is_gone(self):
        AlertDelivery.objects.update(contact=None)
        self.ended()

    def test_the_tenant_is_off_or_being_deleted(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(is_active=False)
        self.ended()
        Tenant.objects.filter(pk=self.tenant.pk).update(is_active=True, deleting_at=self.now)
        self.ended()

    def test_the_last_person_does_not_reach_the_alerts_of_another_mail(self):
        self.to()
        self.later(16)
        theirs = self.token_of(mail.outbox[0])
        self.assertNotEqual(theirs, self.token)
        self.assertEqual(self.ask(LOOK, theirs).json()["contact_name"], "Bo")
        self.assertEqual(self.ask(LOOK).json()["contact_name"], "Anna")

    # ── throttle ────────────────────────────────────────────────────────
    def test_throttled_by_address(self):
        with mock.patch.object(links, "PER_MINUTE", 3):
            for _ in range(3):
                self.assertEqual(self.ask(LOOK, "x").status_code, 404)
            r = self.ask(LOOK)
            self.assertEqual((r.status_code, r["Retry-After"]), (429, "60"))
            self.assertEqual(self.ask(ACK).status_code, 429)
            self.assertEqual(self.ask(LOOK, REMOTE_ADDR="192.0.2.9").status_code, 200)
        self.assertFalse(Alert.objects.filter(acknowledged_at__isnull=False).exists())
