"""Who gets a mail about an alert, when, and what happens when it can't be sent."""
from __future__ import annotations

import datetime as dt
import re
import smtplib
import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import Contact, Device, DeviceRole, IPAddress, Prefix, Site
from api.test_utils import status_for
from core.models import DeploymentSettings, Tenant, TenantSettings
from monitoring import notify
from monitoring.alerts import _dispatch_notifications, set_acknowledged
from monitoring.escalation import run_alert_maintenance
from monitoring.models import (
    Alert,
    CheckTemplate,
    MonitoringSettings,
    NotificationChannel,
    RootCauseIncident,
    Silence,
)

from . import schedule as sc
from . import steps
from .models import (
    AlertDelivery,
    OnCallAbsence,
    OnCallAlert,
    OnCallMember,
    OnCallShift,
    OnCallTeam,
    OnCallTurn,
)
from .tests_api import Base

MIN = dt.timedelta(minutes=1)
NIGHT = {str(d): [] for d in range(7)}  # no hours at all


class Alerts(Base):
    """A team with Anna on call, Bo after her and Boss as the fallback."""

    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.email_enabled, dep.public_base_url = True, "https://d.example"
        dep.save()
        self.now = timezone.now()
        self.site = Site.objects.create(tenant=self.tenant, name="South")
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.0.0.0/8", status=status_for(self.tenant, "container"))
        self.check = CheckTemplate.objects.create(
            tenant=self.tenant, name="HTTPS", slug="https", kind="http")
        self.net = self.team(members=[self.anna, self.bo], handover_mail=False)
        self.person_on(self.net, self.anna)
        self.channel = self.mail_channel("NOC", self.net)
        self.n = 0

    def person_on(self, team, contact, cover=False):
        """On call from before now until long after."""
        return self.shift(team, contact, start=-1, end=60, is_cover=cover)

    def mail_channel(self, name, *teams, tenant=None, **kw):
        kw.setdefault("config", {})
        c = NotificationChannel.objects.create(
            tenant=tenant or self.tenant, name=name, kind="email", **kw)
        c.oncall_teams.set(teams)
        return c

    def ip(self, **kw):
        self.n += 1
        return IPAddress.objects.create(
            tenant=self.tenant, ip_address=f"10.1.{self.n // 250}.{self.n % 250 + 1}",
            prefix=self.prefix, **kw)

    def alert(self, **kw):
        kw.setdefault("target_ip", self.ip() if "target_ip" not in kw else None)
        return Alert.objects.create(**{
            "tenant": self.tenant, "template": self.check, "kind": "http",
            "severity": "critical", "check_status": "down", "dedup_key": f"k{uuid.uuid4()}",
            "opened_at": self.now, **kw})

    def begin(self, *alerts):
        with self.captureOnCommitCallbacks(execute=True):
            steps.begin(self.tenant.pk, list(alerts))

    def later(self, minutes, tenant=None):
        """The job, so many minutes after the alert."""
        return steps.run((tenant or self.tenant).pk, self.now + minutes * MIN)

    def to(self):
        """Who got the mails so far, in order; and forget them."""
        out = [m.to[0].split("@")[0] for m in mail.outbox]
        mail.outbox.clear()
        return out

    def resolve(self, *alerts):
        for a in alerts:
            a.status, a.resolved_at = "resolved", timezone.now()
            a.save()

    def rows(self, **kw):
        return list(AlertDelivery.objects.filter(**kw).order_by("created_at", "step").values_list(
            "contact_name", "reason", "status"))


class StepTests(Alerts):
    def test_a_reader_who_sees_only_some_people_gets_the_mail(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "people_visibility": "site"})
        user = self.person("anna", (["site"], ["view"], [self.site]))
        Contact.objects.filter(pk=self.anna.pk).update(user=user)
        self.begin(self.alert())
        self.assertEqual(self.rows(), [("Anna", "on_call", "sent")])
        self.assertEqual(self.to(), ["anna"])

    def test_the_three_steps_and_then_nobody(self):
        self.begin(self.alert())
        self.assertIn("You are on call for Network.", mail.outbox[0].body)
        self.assertRegex(mail.outbox[0].body, r"https://d\.example/acknowledge#[\w-]{43}\b")
        self.assertEqual(self.to(), ["anna"])
        self.later(10)
        self.assertEqual(self.to(), [])
        self.later(16)
        self.assertIn("You are the second for Network", mail.outbox[0].body)
        self.assertEqual(self.to(), ["bo"])
        self.later(32)
        self.assertIn("You are the fallback for Network", mail.outbox[0].body)
        self.assertNotIn("the next person", mail.outbox[0].body)
        self.assertEqual(self.to(), ["boss"])
        for m in (33, 48, 600):
            self.later(m)
        self.assertEqual(self.to(), [])
        self.assertEqual(OnCallAlert.objects.get().state, "done")

    def test_the_chosen_second(self):
        carla = self.contact("Carla")
        self.net.second = carla
        self.net.save()
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "carla"])

    def test_after_a_handover_the_new_person_is_asked_second(self):
        carla = self.contact("Carla")
        self.begin(self.alert())
        self.shift(self.net, carla, start=0, end=9, is_cover=True)
        self.later(16)
        self.assertEqual(self.to(), ["anna", "carla"])

    def handover(self, minutes, *people):
        """Each is on call for so many minutes, Anna first."""
        self.net.shifts.all().delete()
        for n, who in enumerate(people):
            s = self.person_on(self.net, who)
            OnCallShift.objects.filter(pk=s.pk).update(
                start=self.now + (n * minutes - 90 * (not n)) * MIN,
                end=self.now + (n + 1) * minutes * MIN)

    def test_a_new_turn_starts_the_steps_again_once(self):
        carla, dora = self.contact("Carla"), self.contact("Dora")
        self.handover(120, self.anna, carla, dora)
        a = self.alert()
        self.begin(a)
        for m in (16, 32, 60, 119):
            self.later(m)
        self.assertEqual(self.to(), ["anna", "bo", "boss"])
        self.later(121)
        self.assertIn("You are on call for Network.", mail.outbox[0].body)
        self.assertIn("/acknowledge#", mail.outbox[0].body)
        self.assertEqual(self.to(), ["carla"])
        for m in (137, 153, 200, 239):
            self.later(m)
        self.assertEqual(self.to(), ["anna", "boss"])
        # Not at every handover.
        for m in (241, 257, 300):
            self.later(m)
        self.assertEqual(self.to(), [])

    def test_a_new_turn_and_an_alert_somebody_has(self):
        carla = self.contact("Carla")
        self.handover(120, self.anna, carla)
        a = self.alert()
        self.begin(a)
        set_acknowledged(a, True, actor=self.admin)
        self.later(121)
        self.assertEqual(self.to(), ["anna"])
        # Taken back in the new turn: Carla is asked for that, and only once.
        set_acknowledged(a, False, actor=self.admin)
        self.later(130)
        self.later(131)
        self.later(132)
        self.assertEqual(self.to(), ["carla"])

    def test_the_same_person_again_after_the_closed_hours(self):
        a = self.alert()
        self.begin(a)
        self.assertEqual(self.to(), ["anna"])
        row, day = OnCallAlert.objects.get(), 24 * 60
        spans = [sc.Span(self.now - MIN, self.now + 60 * MIN, sc.ON, self.anna.pk),
                 sc.Span(self.now + 60 * MIN, self.now + day * MIN, sc.OFF_HOURS),
                 sc.Span(self.now + day * MIN, self.now + 2 * day * MIN, sc.ON, self.anna.pk)]
        moment = self.now + (day + 1) * MIN
        real = steps.roster.spans

        def fake(teams, start, end, now):
            return real(teams, start, end, now)[0], {self.net.pk: spans}

        with mock.patch("oncall.steps.roster.spans", side_effect=fake):
            self.assertEqual(steps._new_turn([row], moment), [])
            # Somebody else on the next day.
            spans[2] = sc.Span(spans[2].start, spans[2].end, sc.ON, self.bo.pk)
            self.assertEqual(steps._new_turn([row], moment), [row])
        self.assertTrue(OnCallAlert.objects.get().handed_over)

    def test_somebody_away_is_not_the_second(self):
        from .models import OnCallAbsence

        carla = self.contact("Carla")
        self.net.rotations.all().delete()
        self.rotation(self.net, self.anna, self.bo, carla)
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.bo,
                                     start=self.now - 9 * MIN, end=self.now + 900 * MIN)
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "carla"])

    def away(self, contact, cover=None):
        from .models import OnCallAbsence

        return OnCallAbsence.objects.create(
            tenant=self.tenant, contact=contact, cover=cover,
            start=self.now - 9 * MIN, end=self.now + 900 * MIN)

    def test_a_chosen_second_who_is_away(self):
        carla, dora = self.contact("Carla"), self.contact("Dora")
        self.net.second = carla
        self.net.save()
        away = self.away(carla, dora)
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "dora"])
        # Without a cover the fallback comes right after.
        away.cover = None
        away.save()
        Alert.objects.all().delete()
        AlertDelivery.objects.all().delete()
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "boss"])

    def test_a_fallback_who_is_away(self):
        self.net.skip_second = True
        self.net.save()
        away = self.away(self.boss, self.bo)
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "bo"])
        self.assertEqual(
            self.get("/api/oncall/current/")["teams"][0]["fallback"]["name"], "Bo")
        # Nobody comes after them, so without a cover they are asked.
        away.cover = None
        away.save()
        Alert.objects.all().delete()
        AlertDelivery.objects.all().delete()
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "boss"])

    def test_acknowledged_stops_and_taken_back_starts_again(self):
        a = self.alert()
        self.begin(a)
        set_acknowledged(a, True, actor=self.admin)
        for m in (16, 32, 48):
            self.later(m)
        self.assertEqual(self.to(), ["anna"])
        set_acknowledged(a, False, actor=self.admin)
        self.later(50)
        self.later(66)
        self.assertEqual(self.to(), ["anna", "bo"])

    def test_resolved_tells_those_who_got_it(self):
        a = self.alert()
        self.begin(a)
        self.later(16)
        self.assertEqual(self.to(), ["anna", "bo"])
        self.resolve(a)
        self.later(18)
        self.assertEqual(self.to(), [])
        self.later(24)
        self.assertIn("This alert is over.", mail.outbox[0].body)
        self.assertNotIn("/acknowledge", mail.outbox[0].body)
        self.assertEqual(sorted(self.to()), ["anna", "bo"])
        self.later(40)
        self.assertEqual(self.to(), [])

    def test_the_end_of_several_alerts_is_one_mail(self):
        alerts = [self.alert() for _ in range(3)]
        self.begin(*alerts)
        self.assertEqual(self.to(), ["anna"])
        for n, a in enumerate(alerts):
            self.resolve(a)
            self.later(2 + n)
        self.assertEqual(self.to(), [])
        self.later(8)
        self.assertEqual(self.to(), ["anna"])
        self.later(20)
        self.assertEqual(self.to(), [])
        self.assertEqual(
            AlertDelivery.objects.filter(reason="resolved", status="sent").count(), 3)

    def test_the_end_of_an_alert_goes_along_with_a_new_one(self):
        a = self.alert()
        self.begin(a)
        self.resolve(a)
        self.later(2)
        self.assertEqual(self.to(), ["anna"])
        steps.begin(self.tenant.pk, [self.alert()])
        self.later(4)
        self.assertEqual(self.to(), ["anna"])
        self.later(12)
        self.assertEqual(self.to(), [])

    def test_resolved_does_not_go_to_who_is_off_duty(self):
        carla = self.contact("Carla")
        a, b = self.alert(), self.alert()
        self.begin(a, b)
        self.later(16)
        self.assertEqual(self.to(), ["anna", "bo"])
        self.shift(self.net, carla, start=0, end=9, is_cover=True)
        self.resolve(a)
        self.later(18)
        self.later(24)
        # Bo was asked as the second; the turn of Anna is over.
        self.assertEqual([m for m in self.to() if m != "carla"], ["bo"])
        # The hours of the team win.
        self.net.hours, self.net.outside_hours = NIGHT, "wait"
        self.net.save()
        self.resolve(b)
        self.later(30)
        self.later(60)
        self.assertEqual(self.to(), [])

    def test_resolved_before_the_mail_went_out_tells_nobody(self):
        a = self.alert()
        steps.begin(self.tenant.pk, [a])  # the transaction isn't through
        self.resolve(a)
        self.later(1)
        self.assertEqual(self.to(), [])
        self.assertEqual(self.rows(), [("Anna", "on_call", "skipped")])

    def test_a_silence_stops_and_its_end_starts_at_step_one(self):
        a = self.alert()
        self.begin(a)
        s = Silence.objects.create(
            tenant=self.tenant, reason="Work", match_ip=a.target_ip,
            starts_at=self.now, ends_at=self.now + 60 * MIN)
        for m in (16, 32, 59):
            self.later(m)
        self.assertEqual(self.to(), ["anna"])
        self.assertEqual(OnCallAlert.objects.get().state, "stopped")
        self.assertGreater(s.ends_at, self.now)
        self.later(61)
        self.later(77)
        self.assertEqual(self.to(), ["anna", "bo"])

    def test_an_alert_that_begins_silenced_goes_out_when_the_silence_ends(self):
        a = self.alert()
        Silence.objects.create(tenant=self.tenant, reason="Work", match_ip=a.target_ip,
                               starts_at=self.now - MIN, ends_at=self.now + 10 * MIN)
        with self.captureOnCommitCallbacks(execute=True):
            notify.notify_alert(a, "firing")
        self.assertEqual(self.to(), [])
        self.later(11)
        self.assertEqual(self.to(), ["anna"])

    def test_flapping_and_a_root_cause_stop_the_steps(self):
        flap, behind = self.alert(), self.alert()
        self.begin(flap, behind)
        flap.flapping = True
        flap.save()
        behind.notify_state = Alert.NOTIFY_EXPLAINED
        behind.save()
        self.later(16)
        self.assertEqual(self.to(), ["anna"])
        flap.flapping = False
        flap.save()
        self.later(20)
        self.assertEqual(self.to(), ["anna"])
        self.assertEqual(AlertDelivery.objects.filter(alert=behind).count(), 1)

    def test_a_gap_starts_at_the_fallback(self):
        self.net.shifts.all().delete()
        self.net.rotations.all().delete()
        self.begin(self.alert())
        self.assertIn("Nobody is on call for Network now.", mail.outbox[0].body)
        self.assertEqual(self.to(), ["boss"])
        self.later(40)
        self.assertEqual(self.to(), [])

    def test_no_address_is_skipped_with_the_reason(self):
        Contact.objects.filter(pk=self.anna.pk).update(email="")
        self.begin(self.alert())
        self.assertEqual(self.to(), ["boss"])
        self.assertEqual(AlertDelivery.objects.get(step=1).error, "No email address.")
        self.assertEqual(self.rows(), [("Anna", "on_call", "skipped"), ("Boss", "gap", "sent")])

    def test_an_account_that_is_off_is_skipped(self):
        off = User.objects.create_user("bo", email="bo@example.com", is_active=False)
        Contact.objects.filter(pk=self.bo.pk).update(user=off)
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), ["anna", "boss"])

    def test_an_account_that_lost_the_tenant(self):
        user = self.person("anna")
        Contact.objects.filter(pk=self.anna.pk).update(user=user)
        self.begin(self.alert())
        self.assertEqual(self.to(), ["anna"])
        user.profile.tenants.clear()
        self.begin(self.alert())
        self.assertEqual(self.to(), ["boss"])
        self.assertEqual(AlertDelivery.objects.get(status="skipped").error,
                         "The account may not open this tenant.")
        self.assertEqual(self.get("/api/oncall/gaps/")[0]["reason"], "no_access")

    def test_outside_the_hours(self):
        self.net.hours, self.net.outside_hours = NIGHT, "fallback"
        self.net.save()
        self.begin(self.alert())
        self.assertEqual(self.to(), ["boss"])

    def test_outside_the_hours_the_alert_waits(self):
        day = (self.now + dt.timedelta(days=1)).strftime("%w")
        day = str((int(day) - 1) % 7)
        self.net.hours = {**NIGHT, day: [["00:00", "23:59"]]}
        self.net.timezone = "UTC"
        self.net.save()
        self.begin(self.alert())
        self.assertEqual(self.to(), [])
        row = OnCallAlert.objects.get()
        self.assertEqual((row.state, row.step), ("waiting", 0))
        start = (self.now.astimezone(dt.UTC) + dt.timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        self.assertEqual(row.next_at, start)
        steps.run(self.tenant.pk, start + MIN)
        self.assertEqual(self.to(), ["anna"])


class ManyTests(Alerts):
    def test_one_mail_for_two_teams_and_many_alerts(self):
        servers = self.team("Servers", handover_mail=False)
        self.person_on(servers, self.anna)
        self.channel.oncall_teams.add(servers)
        self.begin(self.alert(), self.alert())
        self.assertIn("You are on call for Network.", mail.outbox[0].body)
        self.assertIn("You are on call for Servers.", mail.outbox[0].body)
        self.assertEqual(self.to(), ["anna"])
        self.assertEqual(len(self.rows()), 4)

    def test_two_teams_with_other_times_ask_the_same_person_once_for_a_step(self):
        servers = self.team("Servers", step_minutes=20, handover_mail=False, second=self.bo)
        self.person_on(servers, self.anna)
        self.channel.oncall_teams.add(servers)
        self.begin(self.alert())
        self.later(16)
        self.later(21)
        self.assertEqual(self.to(), ["anna", "bo"])
        self.assertEqual(AlertDelivery.objects.get(team=servers, step=3).error, steps.ALREADY)

    def test_two_hundred_alerts_in_a_minute(self):
        carla = self.contact("Carla")
        servers = self.team("Servers", handover_mail=False)
        self.person_on(servers, carla)
        self.channel.oncall_teams.add(servers)
        site = {"site": self.site}
        self.channel.match_sites.set([self.site])
        few = [self.alert(target_ip=self.ip(**site)) for _ in range(4)]
        many = [self.alert(target_ip=self.ip(**site)) for _ in range(200)]

        def work(alerts):
            # Fresh rows, as the engine has them.
            rows = list(Alert.objects.filter(pk__in=[a.pk for a in alerts]))
            with CaptureQueriesContext(connection) as q, \
                    self.captureOnCommitCallbacks(execute=True):
                steps.begin(self.tenant.pk, rows)
            got = self.to()
            AlertDelivery.objects.update(claimed_at=self.now - 9 * MIN)
            return got, len(q)

        got, n_few = work(few)
        self.assertEqual(sorted(got), ["anna", "carla"])
        got, n_many = work(many)
        self.assertEqual(sorted(got), ["anna", "carla"])
        self.assertLessEqual(n_many, n_few + 8)
        self.assertEqual(AlertDelivery.objects.count(), 408)
        with CaptureQueriesContext(connection) as q:
            self.later(20)
        self.assertEqual(sorted(self.to()), ["bo", "boss"])
        self.assertLess(len(q), 105)

    def test_the_engine_asks_once_for_a_batch(self):
        with mock.patch.object(steps, "_begin", wraps=steps._begin) as begin, \
                self.captureOnCommitCallbacks(execute=True):
            _dispatch_notifications({self.tenant.pk: [self.alert() for _ in range(5)]}, [])
        self.assertEqual(begin.call_count, 1)
        self.assertEqual(self.to(), ["anna"])

    def test_one_mail_a_minute(self):
        self.begin(self.alert())
        self.begin(self.alert(), self.alert())
        self.begin(self.alert())
        self.assertEqual(self.to(), ["anna"])
        self.later(1)
        self.assertIn("3 alerts", mail.outbox[0].subject)
        self.assertEqual(self.to(), ["anna"])

    def test_the_same_alert_twice_is_one_step(self):
        a = self.alert()
        for _ in range(3):
            self.begin(a)
            self.later(2)
        self.assertEqual(self.to(), ["anna"])


class ChannelTests(Alerts):
    def notify(self, a, event="firing"):
        with self.captureOnCommitCallbacks(execute=True):
            notify.notify_alert(a, event)

    def test_a_channel_with_no_team_keeps_no_rows(self):
        self.channel.oncall_teams.clear()
        self.channel.config = {"recipients": ["noc@example.com"]}
        self.channel.save()
        self.notify(self.alert())
        self.assertEqual(self.to(), ["noc"])
        self.assertFalse(OnCallAlert.objects.exists() or AlertDelivery.objects.exists())

    def test_what_the_channel_leaves_out_has_no_steps(self):
        self.channel.min_severity = "critical"
        self.channel.save()
        self.notify(self.alert(severity="warning"))
        self.channel.min_severity = ""
        self.channel.match_sites.set([self.site])
        self.channel.save()
        self.notify(self.alert())
        self.assertEqual(self.to(), [])
        self.notify(self.alert(target_ip=self.ip(site=self.site)))
        self.assertEqual(self.to(), ["anna"])

    def test_the_other_recipients_get_theirs_and_nobody_two(self):
        self.channel.config = {"recipients": ["noc@example.com", "Anna@example.com"]}
        self.channel.save()
        a = self.alert()
        self.notify(a)
        self.assertEqual(sorted(m.to[0] for m in mail.outbox),
                         ["anna@example.com", "noc@example.com"])
        self.assertEqual(len(mail.outbox), 2)
        mail.outbox.clear()
        self.notify(a, "reminder")
        # The reminder of the subscription; none from on-call.
        self.assertEqual({t.lower() for m in mail.outbox for t in m.to},
                         {"anna@example.com", "noc@example.com"})
        self.assertEqual(len(mail.outbox), 1)

    def test_reminders_never_reach_the_person_on_call(self):
        MonitoringSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"renotify_interval_minutes": 5})
        a = self.alert()
        self.notify(a)
        self.to()
        Alert.objects.update(last_notified_at=self.now - 30 * MIN)
        with self.captureOnCommitCallbacks(execute=True):
            run_alert_maintenance()
        self.assertEqual(self.to(), [])

    def test_a_channel_that_is_turned_off_stops_the_steps(self):
        self.notify(self.alert())
        self.channel.enabled = False
        self.channel.save()
        self.later(16)
        self.assertEqual(self.to(), ["anna"])
        self.assertEqual(OnCallAlert.objects.get().state, "stopped")

    def test_nothing_of_another_tenant(self):
        theirs = self.team("Theirs", tenant=self.other, handover_mail=False)
        self.shift(theirs, self.foreign, start=-1, end=9)
        self.mail_channel("X", theirs, tenant=self.other)
        self.notify(self.alert())
        self.assertEqual(self.to(), ["anna"])
        self.assertFalse(AlertDelivery.objects.filter(tenant=self.other).exists())

    def test_a_tenant_that_is_off_sends_nothing(self):
        self.notify(self.alert())
        Tenant.objects.filter(pk=self.tenant.pk).update(is_active=False)
        self.assertEqual(self.later(16), 0)
        self.assertEqual(self.to(), ["anna"])
        self.notify(self.alert())
        self.assertEqual(self.to(), [])

    def test_mail_that_is_off_keeps_the_steps_for_later(self):
        DeploymentSettings.objects.update(email_enabled=False)
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        self.notify(self.alert())
        self.assertEqual(self.to(), [])
        dep.email_enabled = True
        dep.save()
        self.later(3)
        self.assertEqual(self.to(), ["anna"])

    def test_the_person_whose_mail_is_in_between_is_not_sent_the_token_again(self):
        self.notify(self.alert())
        self.later(16)
        tokens = [re.search(r"#([\w-]{43})", m.body)[1] for m in mail.outbox]
        self.assertEqual(len(set(tokens)), 2)
        stored = set(AlertDelivery.objects.values_list("link_hash", flat=True))
        self.assertTrue(stored.isdisjoint(tokens))


class FailureTests(Alerts):
    def failing(self, exc, only=None):
        from core.email import send_mail as real

        def send(composed, to, **kw):
            if only is None or to[0].startswith(only):
                raise exc
            return real(composed, to, **kw)

        return mock.patch("core.email.send_mail", side_effect=send)

    def test_refused_for_good_goes_to_the_next_at_once(self):
        no = smtplib.SMTPRecipientsRefused({"a": (550, b"no such user")})
        with self.failing(no, "anna"):
            self.begin(self.alert())
        self.assertEqual(self.to(), ["bo"])
        row = AlertDelivery.objects.get(step=1)
        self.assertEqual(row.status, "failed")
        self.assertIn("no such user", row.error)

    def test_everybody_refused_starts_again_after_an_hour(self):
        with self.failing(smtplib.SMTPRecipientsRefused({"a": (550, b"relay denied")})):
            self.begin(self.alert())
            self.assertEqual(self.rows(), [
                ("Anna", "on_call", "failed"), ("Bo", "second", "failed"),
                ("Boss", "fallback", "failed")])
            self.later(50)
        self.assertEqual(AlertDelivery.objects.count(), 3)
        self.later(62)
        self.assertEqual(self.to(), ["anna"])

    def test_nobody_there_is_looked_at_again(self):
        """Nobody has an address, and then somebody gets one."""
        Contact.objects.update(email="")
        self.begin(self.alert())
        self.later(16)
        self.assertEqual(self.to(), [])
        Contact.objects.filter(pk=self.anna.pk).update(email="anna@example.com")
        self.later(30)
        self.assertEqual(self.to(), [])
        self.later(62)
        self.assertEqual(self.to(), ["anna"])

    def test_once_somebody_has_it_the_last_failure_ends_it(self):
        no = smtplib.SMTPRecipientsRefused({"a": (550, b"no such user")})
        with self.failing(no, "boss"):
            self.begin(self.alert())
            for m in (16, 32, 95, 200):
                self.later(m)
        self.assertEqual(self.to(), ["anna", "bo"])
        self.assertEqual(OnCallAlert.objects.get().state, "done")

    def test_what_the_server_does_not_support_is_not_the_persons_fault(self):
        for text, whose in (("STARTTLS extension not supported by server.", steps.THE_SERVER),
                            ("SMTP AUTH extension not supported by server.", steps.THE_SERVER),
                            ("SMTPUTF8 not supported by server", steps.FOR_GOOD)):
            self.assertEqual(steps.failure(smtplib.SMTPNotSupportedError(text)), whose, text)

    def test_refused_for_now_is_tried_three_times(self):
        later = smtplib.SMTPRecipientsRefused({"a": (451, b"try later")})
        with self.failing(later, "anna"):
            self.begin(self.alert())
            self.later(1)
            self.assertEqual(self.to(), [])
            self.later(2)
        self.assertEqual(self.to(), ["bo"])

    def test_a_server_that_is_away_is_tried_until_it_answers(self):
        with self.failing(ConnectionRefusedError("refused")):
            self.begin(self.alert())
            for m in range(1, 8):
                self.later(m)
            d = AlertDelivery.objects.get()
            self.assertEqual((d.status, d.tries), ("queued", 0))
            self.assertTrue(d.error)
        self.later(9)
        self.assertEqual(self.to(), ["anna"])
        # Its step counts from the mail, not from the first try.
        self.later(16)
        self.assertEqual(self.to(), [])
        self.later(25)
        self.assertEqual(self.to(), ["bo"])

    def test_after_an_outage_the_one_on_call_by_then_is_asked(self):
        carla, a = self.contact("Carla"), self.alert()
        with self.failing(ConnectionRefusedError("refused")):
            self.begin(a)
            for m in (16, 32, 48):
                self.later(m)
        self.assertEqual(self.rows(), [
            ("Anna", "on_call", "queued"), ("Bo", "second", "queued"),
            ("Boss", "fallback", "queued")])
        self.person_on(self.net, carla, cover=True)
        self.later(60)
        self.assertEqual(self.to(), ["carla"])
        self.assertEqual(
            set(AlertDelivery.objects.filter(status="skipped").values_list("error", flat=True)),
            {"Not sent: no longer on call.", "Not sent: asked again."})
        # From there as always, and each once.
        for m in (61, 62, 76, 92, 108, 200):
            self.later(m)
        self.assertEqual(self.to(), ["anna", "boss"])

    def test_after_an_outage_the_hours_of_the_team_win(self):
        with self.failing(ConnectionRefusedError("refused")):
            self.begin(self.alert())
            self.later(16)
        self.net.hours, self.net.outside_hours = NIGHT, "wait"
        self.net.save()
        for m in (20, 21, 40):
            self.later(m)
        self.assertEqual(self.to(), [])
        self.net.hours = {}
        self.net.save()
        OnCallAlert.objects.update(next_at=self.now + 50 * MIN)
        self.later(50)
        self.later(51)
        self.assertEqual(self.to(), ["anna"])

    def test_who_has_it_is_not_asked_again_after_an_outage(self):
        carla = self.contact("Carla")
        OnCallMember.objects.update(standby=carla)
        self.net.shifts.all().delete()
        self.begin(self.alert())
        [on_call] = self.to()
        with self.failing(ConnectionRefusedError("refused")):
            self.later(16)
        self.assertEqual(self.rows()[-1], ("Carla", "standby", "queued"))
        OnCallMember.objects.update(standby=None)
        self.later(20)
        self.later(21)
        self.assertNotIn("carla", got := self.to())
        self.assertNotIn(on_call, got)
        self.assertEqual(len(got), 1)

    def test_a_resolved_mail_that_waited_does_not_go_outside_the_hours(self):
        a = self.alert()
        self.begin(a)
        self.assertEqual(self.to(), ["anna"])
        self.resolve(a)
        with self.failing(ConnectionRefusedError("refused")):
            self.later(5)
            self.later(12)
        self.net.hours, self.net.outside_hours = NIGHT, "wait"
        self.net.save()
        self.later(20)
        self.assertEqual(self.to(), [])
        self.assertEqual(AlertDelivery.objects.get(reason="resolved").error,
                         "Not sent: outside the hours of the team.")

    def test_a_stop_between_the_claim_and_the_mail_loses_nothing(self):
        a = self.alert()
        steps.begin(self.tenant.pk, [a])
        # Claimed, and the process is gone.
        self.assertTrue(steps._claim(self.tenant.pk, self.now))
        self.assertEqual(self.to(), [])
        self.later(3)
        self.assertEqual(self.to(), [])
        self.later(6)
        self.assertEqual(self.to(), ["anna"])
        self.assertEqual(AlertDelivery.objects.get().status, "sent")

    def test_it_dies_every_time_then_the_next_person(self):
        steps.begin(self.tenant.pk, [self.alert()])
        for n in range(3):
            self.assertIsInstance(steps._claim(self.tenant.pk, self.now + 6 * n * MIN), steps.Mail)
            if n < 2:
                steps._recover(self.tenant.pk, self.now + (6 * n + 6) * MIN)
        self.later(18)
        self.assertEqual(self.to(), ["bo"])
        self.assertEqual(AlertDelivery.objects.get(step=1).status, "failed")

    def test_one_tenant_that_fails_does_not_stop_the_others(self):
        theirs = self.team("Theirs", tenant=self.other, handover_mail=False)
        self.mail_channel("X", theirs, tenant=self.other)
        steps.begin(self.tenant.pk, [self.alert()])
        real, bad = steps.run, self.other.pk
        OnCallAlert.objects.create(tenant=self.other, alert=self.alert(), team=theirs)

        def run(tenant_id, now=None):
            if tenant_id == bad:
                raise RuntimeError("boom")
            return real(tenant_id, now)

        with mock.patch.object(steps, "run", side_effect=run):
            self.assertEqual(steps.run_all(), {"mails": 1, "failed": 1})
        self.assertEqual(self.to(), ["anna"])

    def test_no_mail_is_sent_inside_a_transaction(self):
        depth = []

        def send(*a, **kw):
            depth.append(len(connection.savepoint_ids))

        before = len(connection.savepoint_ids)
        with mock.patch("core.email.send_mail", side_effect=send):
            self.begin(self.alert())
            self.later(16)
        self.assertEqual(depth, [before, before])


class RootCauseTests(Alerts):
    def incident(self):
        core = Device.objects.create(tenant=self.tenant, name="core-1", site=self.site)
        return RootCauseIncident.objects.create(
            tenant=self.tenant, device=core, opened_at=self.now, explained_count=3)

    def tell(self, incident, event):
        with self.captureOnCommitCallbacks(execute=True):
            steps.root_cause(incident, event, {self.net.pk})

    def test_it_reaches_the_person_on_call_and_its_end_the_same(self):
        inc = self.incident()
        self.tell(inc, "opened")
        self.assertIn("core-1 is down.", mail.outbox[0].body)
        self.assertNotIn("/acknowledge", mail.outbox[0].body)
        self.assertEqual(self.to(), ["anna"])
        self.tell(inc, "resolved")
        self.assertEqual(self.to(), [])  # within the same minute
        self.later(6)
        self.assertIn("core-1 is up again.", mail.outbox[0].body)
        self.assertEqual(self.to(), ["anna"])

    def test_its_end_does_not_go_to_who_is_off_duty(self):
        inc = self.incident()
        self.tell(inc, "opened")
        self.assertEqual(self.to(), ["anna"])
        self.net.shifts.all().delete()
        self.person_on(self.net, self.bo)
        self.tell(inc, "resolved")
        self.later(9)
        self.assertEqual(self.to(), [])

    def test_the_end_of_one_nobody_heard_of(self):
        self.tell(self.incident(), "resolved")
        self.assertEqual(self.to(), [])

    def test_it_comes_through_the_channel(self):
        inc = self.incident()
        root = self.ip(assigned_device=inc.device)
        self.alert(target_ip=root)
        with self.captureOnCommitCallbacks(execute=True):
            notify.notify_root_cause(inc, "opened")
        self.assertEqual(self.to(), ["anna"])


class HandoverTests(Alerts):
    def setUp(self):
        super().setUp()
        self.net.handover_mail = True
        self.net.save()

    def turn(self, contact, start, end, state="on"):
        return OnCallTurn.objects.create(
            tenant=self.tenant, team=self.net, contact=contact, state=state,
            contact_name=contact.name if contact else "",
            start=self.now + start * MIN, end=self.now + end * MIN)

    def test_the_person_whose_turn_begins(self):
        self.turn(self.bo, -900, -5)
        self.turn(self.anna, -5, 0)
        self.later(0)
        self.assertEqual(mail.outbox[0].subject, "You are on call now: Network")
        self.assertEqual(self.to(), ["anna"])
        self.later(2)
        self.assertEqual(self.to(), [])

    def test_not_when_the_same_person_goes_on(self):
        self.turn(self.anna, -900, -60)
        self.turn(None, -60, -5, "off_hours")
        self.turn(self.anna, -5, 0)
        self.later(0)
        self.assertEqual(self.to(), [])

    def test_not_for_a_turn_that_is_an_hour_old_or_over(self):
        self.turn(self.bo, -900, -70)
        self.turn(self.anna, -70, 0)
        self.later(0)
        OnCallTurn.objects.all().delete()
        self.turn(self.anna, -900, -5)
        self.turn(self.bo, -5, 0)  # Anna is on call by the rules now
        self.later(0)
        self.assertEqual(self.to(), [])

    def test_a_new_team_in_the_middle_of_a_turn(self):
        self.turn(self.anna, -1, 0)
        self.later(0)
        self.assertEqual(self.to(), [])

    def test_turned_off_or_without_a_channel(self):
        self.turn(self.bo, -900, -5)
        self.turn(self.anna, -5, 0)
        self.net.handover_mail = False
        self.net.save()
        self.later(0)
        self.net.handover_mail = True
        self.net.save()
        self.channel.oncall_teams.clear()
        self.later(0)
        self.assertEqual(self.to(), [])


class FilterTests(Alerts):
    """The site, role and tag of a channel (monitoring.channel_filters)."""

    def setUp(self):
        super().setUp()
        self.channel.delete()
        self.channel = NotificationChannel.objects.create(
            tenant=self.tenant, name="F", kind="webhook", config={"url": "https://x.example/"},
            send_status_changes=True)
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        self.other_role = DeviceRole.objects.create(tenant=self.tenant, name="Edge", slug="edge")

    def device(self, role=None, site=None):
        self.n += 1
        return Device.objects.create(tenant=self.tenant, name=f"d{self.n}", role=role,
                                     site=site or self.site)

    def takes(self, *alerts):
        with mock.patch("monitoring.notify._dispatch_to_channel") as one:
            for a in alerts:
                notify.notify_alert(Alert.objects.get(pk=a.pk), "firing")
        single = [c.args[1].pk for c in one.call_args_list]
        with mock.patch("monitoring.notify._dispatch_group_to_channel") as many:
            notify.notify_alert_group(self.tenant.pk, list(alerts), "firing")
        group = [a.pk for c in many.call_args_list for a in c.args[1]]
        self.assertEqual(single, group)
        return [n for n, a in enumerate(alerts) if a.pk in single]

    def test_kinds_must_all_match_and_values_any(self):
        north = Site.objects.create(tenant=self.tenant, name="North")
        alerts = [self.alert(target_ip=self.ip(assigned_device=d)) for d in (
            self.device(self.role), self.device(self.other_role),
            self.device(self.role, north), self.device())]
        alerts.append(self.alert(target_ip=self.ip(site=self.site)))
        alerts.append(self.alert())
        self.assertEqual(self.takes(*alerts), [0, 1, 2, 3, 4, 5])
        self.channel.match_sites.set([self.site])
        self.assertEqual(self.takes(*alerts), [0, 1, 3, 4])
        self.channel.match_roles.set([self.role])
        self.assertEqual(self.takes(*alerts), [0])
        self.channel.match_sites.add(north)
        self.assertEqual(self.takes(*alerts), [0, 2])
        self.channel.match_sites.clear()
        self.channel.match_roles.add(self.other_role)
        self.assertEqual(self.takes(*alerts), [0, 1, 2])

    def test_a_tag_on_the_address_or_its_device(self):
        from core.models import Tag

        tag = Tag.objects.create(tenant=self.tenant, name="vip", slug="vip")
        dev, plain, tagged = self.device(), self.ip(), self.ip()
        dev.tags.add(tag)
        tagged.tags.add(tag)
        self.channel.match_tags.set([tag])
        alerts = [self.alert(target_ip=i) for i in (
            self.ip(assigned_device=dev), plain, tagged)]
        self.assertEqual(self.takes(*alerts), [0, 2])

    def test_the_site_of_the_prefix(self):
        self.prefix.site = self.site
        self.prefix.save()
        self.channel.match_sites.set([self.site])
        self.assertEqual(self.takes(self.alert()), [0])

    def test_an_event_without_a_place_or_of_another_site(self):
        self.channel.match_sites.set([self.site])
        north = Site.objects.create(tenant=self.tenant, name="North")
        with mock.patch("monitoring.notify.safe_post") as post:
            post.return_value.status_code = 200
            notify.notify_event(self.tenant.pk, "s", "b", {})
            notify.notify_event(self.tenant.pk, "s", "b", {}, site_id=north.pk)
            self.assertEqual(post.call_count, 0)
            notify.notify_event(self.tenant.pk, "s", "b", {}, site_id=str(self.site.pk))
            notify.notify_event(self.tenant.pk, "s", "b", {}, target=self.device())
            self.assertEqual(post.call_count, 2)
            self.channel.match_roles.set([self.role])
            notify.notify_event(self.tenant.pk, "s", "b", {}, target=self.device())
            self.assertEqual(post.call_count, 2)
            notify.notify_event(self.tenant.pk, "s", "b", {}, target=self.device(self.role))
            self.assertEqual(post.call_count, 3)


class StandbyTests(Alerts):
    """Anna on call with Carla on standby, then Bo, then Boss."""

    def setUp(self):
        super().setUp()
        self.carla = self.contact("Carla")
        OnCallMember.objects.filter(rotation__team=self.net).update(standby=self.carla)

    def asked(self):
        """Who gets one alert, up to an hour later."""
        self.begin(self.alert())
        out = self.to()
        for minutes in (16, 32, 48, 64):
            self.later(minutes)
            out += self.to()
        return out

    def test_the_standby_comes_before_the_next_in_the_rotation(self):
        self.assertEqual(self.asked(), ["anna", "carla", "bo", "boss"])
        self.assertEqual([r[1] for r in self.rows()], ["on_call", "standby", "second", "fallback"])

    def test_the_mail_says_standby(self):
        self.begin(self.alert())
        mail.outbox.clear()
        self.later(16)
        self.assertIn("Nobody acknowledged yet. You are on standby for Network.",
                      mail.outbox[0].body)

    def test_after_the_standby_straight_to_the_fallback(self):
        OnCallTeam.objects.update(skip_second=True)
        self.assertEqual(self.asked(), ["anna", "carla", "boss"])

    def test_after_the_standby_a_person(self):
        OnCallTeam.objects.update(second=self.contact("Dora"))
        self.assertEqual(self.asked(), ["anna", "carla", "dora", "boss"])

    def test_without_a_standby_straight_to_the_fallback(self):
        OnCallMember.objects.update(standby=None)
        OnCallTeam.objects.update(skip_second=True)
        self.assertEqual(self.asked(), ["anna", "boss"])

    def test_a_standby_without_an_address_is_passed_over(self):
        Contact.objects.filter(pk=self.carla.pk).update(email="")
        self.assertEqual(self.asked(), ["anna", "bo", "boss"])
        self.assertIn(("Carla", "standby", "skipped"), self.rows())

    def test_the_standby_is_asked_when_the_person_on_call_has_no_address(self):
        Contact.objects.filter(pk=self.anna.pk).update(email="")
        self.assertEqual(self.asked(), ["carla", "boss"])

    def first(self):
        """The mail about a new alert, in one line."""
        mail.outbox.clear()
        self.begin(self.alert())
        return " ".join(mail.outbox[0].body.split())

    def test_the_standby_is_the_first_to_hear_of_it(self):
        Contact.objects.filter(pk=self.anna.pk).update(email="")
        said = self.first()
        self.assertEqual(self.to(), ["carla"])
        self.assertIn(
            "The person on call for Network can't be reached. You are on standby.", said)
        self.assertNotIn("Nobody acknowledged", said)

    def test_the_second_is_the_first_to_hear_of_it(self):
        """The mail to the person on call fails, and there is no standby."""
        OnCallMember.objects.update(standby=None)
        a = self.alert()
        self.begin(a)
        AlertDelivery.objects.filter(contact=self.anna).update(status="failed")
        mail.outbox.clear()
        self.later(16)
        said = " ".join(mail.outbox[0].body.split())
        self.assertIn("The person on call for Network can't be reached. You are the second.", said)

    def alerts_to(self):
        """The calendar and the list of gaps, which say the same."""
        day = timezone.now().date()
        spans = self.get(f"/api/oncall/schedule/?from={day}&to={day + dt.timedelta(days=1)}")["spans"]
        gaps = [s for s in spans if s["state"] == "gap" and s["alerts_to"]]
        said = [[(r["contact"]["name"], r["role"], r["problem"]) for r in s["alerts_to"]] for s in gaps]
        listed = [[(r["contact"]["name"], r["role"], r["problem"]) for r in g["alerts_to"]]
                  for g in self.get("/api/oncall/gaps/?days=1")]
        self.assertEqual(said[0], listed[0])
        return said[0]

    def test_the_calendar_says_who_gets_the_alerts_of_a_gap(self):
        Contact.objects.filter(pk=self.anna.pk).update(email="")
        self.assertEqual(self.alerts_to(), [("Carla", "standby", "")])
        Contact.objects.filter(pk=self.carla.pk).update(email="")
        self.assertEqual(self.alerts_to(), [("Boss", "fallback", "")])
        Contact.objects.filter(pk=self.boss.pk).update(email="")
        self.assertEqual(self.alerts_to(), [("Boss", "fallback", "no_email")])

    def test_the_calendar_when_the_standby_goes_away_in_the_gap(self):
        Contact.objects.filter(pk=self.anna.pk).update(email="")
        OnCallAbsence.objects.create(
            tenant=self.tenant, contact=self.carla, start=self.now + 60 * MIN,
            end=self.now + 9 * 1440 * MIN)
        self.assertEqual(
            self.alerts_to(), [("Carla", "standby", ""), ("Boss", "fallback", "")])

    def test_acknowledged_by_the_standby(self):
        a = self.alert()
        self.begin(a)
        self.later(16)
        self.to()
        set_acknowledged(a, True, actor=self.admin)
        self.later(40)
        self.assertEqual(self.to(), [])
