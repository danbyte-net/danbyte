"""Saying that one can't be on call, and being back (oncall.stepaway)."""
from __future__ import annotations

import datetime as dt
from unittest import mock

from django.core import mail
from django.test import SimpleTestCase
from django.utils import timezone

from api.models import Contact
from monitoring.models import Alert, CheckTemplate, NotificationChannel

from . import schedule as sc
from . import steps, turns
from .models import AlertDelivery, OnCallAbsence, OnCallAlert, OnCallHandOver, OnCallMember
from .tests_api import A, T
from .tests_handover import VIEW, H, HandOverBase

HOUR, MIN = dt.timedelta(hours=1), dt.timedelta(minutes=1)
ALWAYS = {str(d): [["00:00", "24:00"]] for d in range(7)}


def _never():
    """Working hours that are neither today nor tomorrow."""
    today = timezone.now().weekday()
    return {str((today + 3) % 7): [["08:00", "16:00"]]}


class AwayBase(HandOverBase):
    """Carla is the standby of who is on call. Everybody works around the clock."""

    def setUp(self):
        super().setUp()
        self.carla = self.contact("Carla")
        self.net.self_away = True
        self.net.save()
        OnCallMember.objects.filter(contact=self.first).update(standby=self.carla)
        Contact.objects.update(business_hours=ALWAYS, business_hours_tz="UTC")

    def no_standby(self):
        OnCallMember.objects.update(standby=None)

    def form(self, **kw):
        q = "&".join(f"{k}={v:%Y-%m-%dT%H:%M:%SZ}" for k, v in kw.items())
        return self.get(f"{T}{self.net.pk}/my-turn/?{q}")

    def go(self, want=200, **data):
        return self.post(f"{T}{self.net.pk}/step-away/", want, **data)

    def back(self, row, want=200):
        return self.post(f"{H}{row['id']}/back/", want)

    def who(self, form):
        return [(r["contact"]["name"], r["role"], r["problem"]) for r in form["instead"]]

    def sent(self, after=0):
        return sorted(self.send(timezone.now() + after * MIN))


class StepAwayTests(AwayBase):
    def test_off_unless_the_team_has_it(self):
        self.net.self_away = False
        self.net.save()
        self.assertFalse(self.now()["can_step_away"])
        self.assertFalse(self.form()["can_step_away"])
        self.go(403)
        # Only who may change the team turns it on.
        self.assertEqual(self.client.patch(
            f"{T}{self.net.pk}/", {"self_away": True}, format="json").status_code, 403)
        self.assertFalse(OnCallAbsence.objects.exists())
        self.login(self.admin)
        self.assertTrue(self.patch(f"{T}{self.net.pk}/", self_away=True)["self_away"])

    def test_the_standby_has_it_at_once(self):
        self.assertTrue(self.now()["can_step_away"])
        self.assertEqual(self.who(self.form()), [("Carla", "standby", "")])
        row = self.go(note="Call me on Monday")
        self.assertEqual((row["state"], row["contact"]), ("away", None))
        self.assertEqual(dt.datetime.fromisoformat(row["end"]), self.end)
        now = self.now()
        self.assertEqual((now["state"], now["contact"]["name"], now["away"]["name"]),
                         ("on", "Carla", self.first.name))
        self.assertFalse(now["can_step_away"] or now["can_take_over"])
        absence = OnCallAbsence.objects.get()
        self.assertEqual((absence.team, absence.skip_next, absence.cover), (self.net, True, None))
        self.assertEqual([r["state"] for r in self.get(H)], ["away"])
        self.go(400)

    def test_without_a_standby_the_fallback_and_not_the_next(self):
        self.no_standby()
        self.assertEqual(self.who(self.form()), [("Boss", "fallback", "")])
        self.go()
        now = self.now()
        self.assertEqual((now["state"], now["reason"], now["away"]["name"]),
                         ("gap", "away", self.first.name))
        gap, = self.get("/api/oncall/gaps/?days=5")[:1]
        self.assertEqual(gap["fallback"]["name"], "Boss")

    def test_the_standby_is_away_too(self):
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.carla,
                                     start=timezone.now() - HOUR, end=self.end + HOUR)
        self.assertEqual(self.who(self.form()), [("Boss", "fallback", "")])
        self.go()
        self.assertEqual(self.now()["state"], "gap")

    def test_says_when_nobody_can_be_reached_and_still_does_it(self):
        self.no_standby()
        Contact.objects.filter(pk=self.boss.pk).update(email="")
        self.assertEqual(self.who(self.form()), [("Boss", "fallback", "no_email")])
        Contact.objects.filter(pk=self.boss.pk).update(email="boss@example.com")
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.boss,
                                     start=self.end - HOUR, end=self.end + HOUR)
        self.assertEqual(self.who(self.form()), [("Boss", "fallback", "away")])
        self.go()

    def test_the_one_who_covers_for_the_fallback_gets_the_alerts(self):
        self.no_standby()
        dora = self.contact("Dora")
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.boss, cover=dora,
                                     start=timezone.now() - HOUR, end=self.end + HOUR)
        self.assertEqual(self.who(self.form()), [("Dora", "fallback", "")])
        self.go()
        self.assertEqual(self.now()["fallback"]["name"], "Dora")

    def test_the_standby_is_who_to_call_when_the_person_on_call_has_no_email(self):
        self.assertFalse(self.now()["uses_standby"])
        Contact.objects.filter(pk=self.first.pk).update(email="")
        now = self.now()
        self.assertEqual((now["state"], now["uses_standby"], now["standby"]["name"]),
                         ("gap", True, "Carla"))

    def test_the_standby_can_step_away_as_well(self):
        self.go()
        user = self.person("carla", VIEW)
        Contact.objects.filter(pk=self.carla.pk).update(user=user)
        self.login(user)
        self.go()
        now = self.now()
        self.assertEqual((now["state"], now["away"]["name"]), ("gap", self.first.name))

    def test_only_this_team(self):
        other = self.team("Servers", members=[self.first])
        self.go()
        now = self.get(f"{T}{other.pk}/")["now"]
        self.assertEqual((now["contact"]["name"], now["away"]), (self.first.name, None))
        self.login(self.admin)
        self.assertEqual(self.get(A)["results"][0]["team"]["name"], "Network")

    def test_a_coming_turn_and_until_a_date(self):
        self.as_(self.then)
        at, until = self.end + HOUR, self.end + 24 * HOUR
        self.assertEqual(self.who(self.form(at=at, until=until)), [("Boss", "fallback", "")])
        row = self.go(at=at.isoformat(), until=until.isoformat())
        self.assertEqual([dt.datetime.fromisoformat(row[k]) for k in ("start", "end")],
                         [self.end, until])
        self.assertEqual(self.on_call(), self.first.name)
        self.assertEqual(self.on_call(until), self.then.name)
        self.go(400, at=at.isoformat())
        # Back before it began: as if it never was.
        self.back(row)
        self.assertFalse(OnCallAbsence.objects.exists())
        self.assertEqual(self.get(H), [])
        self.assertEqual(self.on_call(at), self.then.name)

    def test_until_must_make_sense(self):
        self.assertIn("until", self.go(400, until=(timezone.now() - HOUR).isoformat()))
        self.assertIn("until", self.go(
            400, until=(timezone.now() + dt.timedelta(days=200)).isoformat()))

    def test_only_your_own_turn(self):
        self.as_(self.then)
        self.go(400)
        self.login(self.person("stranger", VIEW))
        self.go(400)
        self.login(self.admin)
        self.go(400)
        self.login(self.person("nothing"))
        self.go(403)
        far = self.team("Far", tenant=self.other, members=[self.foreign], self_away=True)
        self.as_(self.first)
        self.post(f"{T}{far.pk}/step-away/", 404)

    def test_back_early(self):
        row = self.go()
        for who in (self.then, self.boss):
            self.as_(who)
            self.back(row, 404)
        self.as_(self.first)
        OnCallAbsence.objects.update(start=timezone.now() - HOUR)
        self.assertEqual(self.back(row)["state"], "back")
        self.assertEqual(self.on_call(), self.first.name)
        self.assertLessEqual(OnCallAbsence.objects.get().end, timezone.now())
        self.back(row, 400)

    def test_a_request_that_waits_is_withdrawn(self):
        asked = self.ask()
        self.go()
        self.as_(self.then)
        self.reply(asked, want=400)


class MailTests(AwayBase):
    def test_who_is_told(self):
        """Everybody is at work: one mail each, and none to who is away."""
        self.go(note="Call me on Monday")
        first = self.first.name
        got = self.sent()
        self.assertEqual(got, sorted([
            ("carla", "You get the alerts now: Network"),
            (self.then.name.lower(), f"{first} is away: Network"),
            ("boss", f"{first} is away: Network")]))
        body = next(m.body for m in mail.outbox if m.to[0].startswith("carla"))
        self.assertIn(f"{first} is away. You get the alerts of Network instead.", body)
        self.assertIn("Until", body)
        self.assertIn("Alerts go to: Carla", next(
            m.body for m in mail.outbox if m.to[0].startswith("boss")))
        self.assertEqual(self.sent(2), [])

    def test_at_night_only_who_gets_the_alerts(self):
        Contact.objects.update(business_hours=_never())
        self.go()
        self.assertEqual([to for to, _ in self.sent()], ["carla"])
        self.assertEqual(self.sent(2), [])
        Contact.objects.update(business_hours=ALWAYS)
        self.assertEqual([to for to, _ in self.sent(4)], sorted(["boss", self.then.name.lower()]))

    def test_no_other_mail_about_the_same_turn(self):
        self.mail_channel()
        self.go()
        turns.record(timezone.now() + MIN)
        self.assertEqual(len(self.sent(2)), 3)
        turns.record(timezone.now() + 4 * MIN)
        self.assertEqual(self.sent(5), [])

    def mail_channel(self):
        type(self.net).objects.filter(pk=self.net.pk).update(
            before_mail=True, handover_mail=True, end_mail=True)
        NotificationChannel.objects.create(
            tenant=self.tenant, name="NOC", kind="email", config={}).oncall_teams.set([self.net])

    def test_those_who_were_told_hear_that_they_are_back(self):
        hours = Contact.objects.exclude(pk=self.boss.pk)
        Contact.objects.filter(pk=self.boss.pk).update(business_hours=_never())
        row = self.go()
        self.assertEqual(hours.count(), 4)
        self.assertEqual(len(self.sent()), 2)
        self.back(row)
        # Boss never heard of it, so hears nothing now.
        Contact.objects.update(business_hours=ALWAYS)
        self.assertEqual(self.sent(2), sorted(
            (name, f"{self.first.name} is back: Network")
            for name in ("carla", self.then.name.lower())))
        self.assertEqual(self.sent(4), [])

    def test_back_before_anybody_was_told(self):
        self.back(self.go())
        self.assertEqual(self.sent(), [])

    def alert(self):
        self.mail_channel()
        check = CheckTemplate.objects.create(
            tenant=self.tenant, name="HTTPS", slug="https", kind="http")
        from monitoring.models import WatchedEndpoint

        one = Alert.objects.create(
            tenant=self.tenant, template=check, kind="http", severity="critical",
            check_status="down", dedup_key="k", opened_at=timezone.now(),
            watched_endpoint=WatchedEndpoint.objects.create(
                tenant=self.tenant, host="web.example.com"))
        with mock.patch.object(steps, "_stopped", return_value={}), \
                self.captureOnCommitCallbacks(execute=True):
            steps.begin(self.tenant.pk, [one])
        return one

    def test_an_open_alert_goes_to_the_new_one_once(self):
        self.alert()
        self.assertEqual([m.to[0].split("@")[0] for m in mail.outbox], [self.first.name.lower()])
        self.go()
        asked = AlertDelivery.objects.filter(step__isnull=False).order_by("created_at")
        self.sent(1)
        self.assertEqual([d.contact_name for d in asked.all()], [self.first.name, "Carla"])
        self.assertEqual(OnCallAlert.objects.get().step, 2)
        # Not a second time as the standby: after the usual time the next one.
        self.sent(3)
        self.assertEqual(asked.all().count(), 2)
        self.sent(20)
        self.assertEqual([d.contact_name for d in asked.all()].count("Carla"), 1)
        self.assertEqual(asked.all().count(), 3)

    def test_an_open_alert_without_a_standby(self):
        self.no_standby()
        self.alert()
        self.go()
        self.sent(1)
        self.assertEqual(list(AlertDelivery.objects.filter(step__isnull=False).order_by(
            "created_at").values_list("contact_name", "status")),
            [(self.first.name, "sent"), ("Boss", "sent")])

    def test_the_history_never_says_why(self):
        self.go()
        self.assertEqual(OnCallHandOver.objects.get().get_state_display(), "Away")
        self.assertNotIn("sick", str(self.sent()))


class RuleTests(SimpleTestCase):
    """Who stands in, by the rules alone."""

    def rules(self, *absences, standby="S"):
        at = dt.datetime(2027, 1, 4, tzinfo=dt.UTC)
        return at, sc.Rules(
            zone=dt.UTC, absences=tuple(
                sc.Absence(who, at, at + dt.timedelta(days=7), cover, skip_next=skip)
                for who, cover, skip in absences),
            rotations=(sc.Rotation(at.date(), dt.time(0), 7, ("A", "B", "C"),
                                   (standby, None, None)),))

    def who(self, *absences, **kw):
        at, rules = self.rules(*absences, **kw)
        span = rules.spans(at, at + HOUR)[0]
        return span.state, span.contact

    def test_who_stands_in(self):
        for absences, want in (
            ([("A", None, False)], ("on", "S")),
            ([("A", None, True)], ("on", "S")),
            ([("A", "C", True)], ("on", "C")),
            ([("A", None, False), ("S", None, False)], ("on", "B")),
            ([("A", None, True), ("S", None, False)], ("gap", "A")),
            # Whoever stood in steps away: the next still gets no turn from it.
            ([("A", None, False), ("S", None, True)], ("gap", "A")),
            ([("A", "C", False), ("C", None, True)], ("on", "S")),
        ):
            self.assertEqual(self.who(*absences), want, absences)
        self.assertEqual(self.who(("A", None, True), standby=None), ("gap", "A"))
        self.assertEqual(self.who(("A", None, False), standby=None), ("on", "B"))
