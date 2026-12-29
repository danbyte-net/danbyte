"""Two workers in the same minute, with real transactions."""
from __future__ import annotations

import datetime as dt
import threading
from collections import Counter

from django.core import mail
from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from api.models import Contact, IPAddress, Prefix
from api.test_utils import status_for
from core.models import DeploymentSettings, Organization, Tenant
from monitoring.models import Alert, CheckTemplate, NotificationChannel

from . import handover, links, steps
from .models import AlertDelivery, OnCallAlert, OnCallHandOver, OnCallShift, OnCallTeam

MIN = dt.timedelta(minutes=1)


class RaceTests(TransactionTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        # These tests empty the database, also of what the migrations put in.
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def setUp(self):
        dep = DeploymentSettings.load()
        dep.email_enabled, dep.public_base_url = True, "https://d.example"
        dep.save()
        self.now = timezone.now()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        self.anna, self.bo, self.boss = (Contact.objects.create(
            tenant=t, name=n, email=f"{n}@example.com") for n in ("anna", "bo", "boss"))
        self.net = OnCallTeam.objects.create(
            tenant=t, name="Network", fallback=self.boss, second=self.bo, handover_mail=False)
        OnCallShift.objects.create(tenant=t, team=self.net, contact=self.anna,
                                   start=self.now - 90 * MIN, end=self.now + 900 * MIN)
        NotificationChannel.objects.create(
            tenant=t, name="NOC", kind="email", config={}).oncall_teams.add(self.net)
        prefix = Prefix.objects.create(
            tenant=t, cidr="10.0.0.0/8", status=status_for(t, "container"))
        check = CheckTemplate.objects.create(tenant=t, name="HTTPS", slug="https", kind="http")
        self.alerts = [Alert.objects.create(
            tenant=t, template=check, kind="http", severity="critical", check_status="down",
            dedup_key=str(n), opened_at=self.now, target_ip=IPAddress.objects.create(
                tenant=t, ip_address=f"10.0.0.{n}", prefix=prefix)) for n in range(1, 4)]

    def together(self, work, n=4):
        barrier, errors = threading.Barrier(n), []

        def go():
            try:
                barrier.wait()
                work()
            except Exception as exc:  # noqa: BLE001 - shown by the test
                errors.append(exc)
            finally:
                connection.close()

        threads = [threading.Thread(target=go) for _ in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_a_step_goes_out_once(self):
        tid = self.tenant.pk
        self.together(lambda: steps.begin(tid, list(
            Alert.objects.select_related("target_ip"))))
        self.assertEqual(Counter(m.to[0] for m in mail.outbox), {"anna@example.com": 1})
        self.together(lambda: steps.run(tid, self.now + 16 * MIN))
        self.together(lambda: steps.run(tid, self.now + 32 * MIN))
        self.assertEqual(Counter(m.to[0] for m in mail.outbox), {
            "anna@example.com": 1, "bo@example.com": 1, "boss@example.com": 1})
        self.assertEqual(AlertDelivery.objects.filter(status="sent").count(), 9)

    def test_what_a_dead_process_left_is_sent_once(self):
        tid = self.tenant.pk
        with transaction.atomic():
            steps.begin(tid, self.alerts)
            transaction.on_commit(lambda: None)
            AlertDelivery.objects.update(status="sending", tries=1,
                                         claimed_at=self.now - 9 * MIN)
        self.assertEqual(mail.outbox, [])
        self.together(lambda: steps.run(tid, self.now + MIN))
        self.assertEqual(len(mail.outbox), 1)

    def test_the_database_refuses_a_second_mail_for_a_step(self):
        steps.begin(self.tenant.pk, self.alerts[:1])
        d = AlertDelivery.objects.get()
        with self.assertRaises(IntegrityError):
            AlertDelivery.objects.create(
                tenant=self.tenant, team=self.net, alert=d.alert, reason="on_call", step=1,
                round=d.round)
        self.assertEqual(OnCallAlert.objects.count(), 1)

    def test_nothing_is_held_while_a_mail_is_sent(self):
        """Another worker plans and claims while the mail server is slow."""
        seen = []

        def slow(*a, **kw):
            seen.append(connection.in_atomic_block)
            with connection.cursor() as cur:
                cur.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                            "AND pid = pg_backend_pid()")
                seen.append(cur.fetchone()[0])

        from unittest import mock

        with mock.patch("core.email.send_mail", side_effect=slow):
            steps.begin(self.tenant.pk, self.alerts)
        self.assertEqual(seen, [False, 0])

    def test_two_acknowledge_at_once(self):
        from audit.models import ChangeLogEntry

        steps.begin(self.tenant.pk, self.alerts)
        token = mail.outbox[0].body.split("/acknowledge#")[1][:43]

        def work():
            links._acknowledge(links._messages(token, timezone.now()))

        self.together(work)
        self.assertEqual(
            ChangeLogEntry.objects.filter(cause="From an on-call mail").count(), 3)

    def test_a_yes_and_a_no_at_once(self):
        """The first counts, and the others hear that it is over."""
        from rest_framework.exceptions import ValidationError

        turn = OnCallShift.objects.get()
        row = OnCallHandOver.objects.create(
            tenant=self.tenant, team=self.net, asker=self.anna, contact=self.bo,
            start=turn.start, end=turn.end)
        answers, told = iter([True, False] * 2), []

        def work():
            try:
                told.append(handover.answer(row.pk, next(answers)).state)
            except ValidationError:
                told.append("over")

        self.together(work)
        row.refresh_from_db()
        self.assertEqual(sorted(told), sorted(["over"] * 3 + [row.state]))
        self.assertEqual(OnCallShift.objects.filter(is_cover=True).count(),
                         int(row.state == "accepted"))
