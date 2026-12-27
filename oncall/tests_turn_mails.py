"""Mails about turns (oncall.steps, oncall.workday): the day before, when a turn
begins and when it is over, at once or in the working hours of the person."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest import mock

from django.core import mail
from django.test import SimpleTestCase

from . import schedule as sc
from . import steps, workday
from .models import AlertDelivery, OnCallShift
from .tests_steps import Alerts

UTC = dt.UTC
HOUR = dt.timedelta(hours=1)
CPH = "Europe/Copenhagen"
WEEK = {str(d): [["08:00", "16:00"]] for d in range(5)}


def at(day, hour=0, minute=0):
    """January 2027: the 4th is a Monday. UTC."""
    return dt.datetime(2027, 1, day, hour, minute, tzinfo=UTC)


class WorkdayTests(SimpleTestCase):
    def test_at_work_or_when_it_next_begins(self):
        hours = (WEEK, "UTC")
        self.assertEqual(workday.at_work(hours, at(4, 9)), at(4, 9))
        self.assertEqual(workday.at_work(hours, at(4, 6)), at(4, 8))
        self.assertEqual(workday.at_work(hours, at(8, 16)), at(11, 8))

    def test_always_at_work_waits_for_nothing(self):
        always = ({str(d): [["00:00", "24:00"]] for d in range(7)}, "UTC")
        self.assertEqual(workday.at_work(always, at(9, 3)), at(9, 3))

    def test_the_last_workday_before(self):
        hours = (WEEK, "UTC")
        for start, want in (
            (at(6, 8), at(5, 8)),    # Wednesday: Tuesday
            (at(6, 0), at(5, 8)),    # at midnight: still the day before
            (at(9, 8), at(8, 8)),    # Saturday: Friday
            (at(11, 8), at(8, 8)),   # Monday: Friday
        ):
            self.assertEqual(workday.day_before(hours, start), want, start)

    def test_the_day_is_that_of_the_person(self):
        # 23:30 UTC on Tuesday is Wednesday in Copenhagen.
        self.assertEqual(workday.day_before((WEEK, CPH), at(5, 23, 30)), at(5, 7))

    def test_a_week_that_begins_on_sunday(self):
        gulf = {str(d): [["08:00", "16:00"]] for d in (6, 0, 1, 2, 3)}
        self.assertEqual(workday.day_before((gulf, "UTC"), at(10, 8)), at(7, 8))
        self.assertEqual(workday.at_work((gulf, "UTC"), at(10, 9)), at(10, 9))

    def test_night_work_begins_the_evening_before(self):
        nights = {"0": [["22:00", "24:00"]], "1": [["00:00", "06:00"], ["22:00", "24:00"]],
                  "2": [["00:00", "06:00"]]}
        self.assertEqual(workday.day_before((nights, "UTC"), at(7, 8)), at(5, 22))

    def test_whose_hours_count(self):
        profile = SimpleNamespace(working_hours=WEEK, working_hours_tz="UTC")
        user = SimpleNamespace(profile=profile)
        c = SimpleNamespace(business_hours={"6": [["10:00", "12:00"]]}, business_hours_tz=CPH,
                            user_id=1, user=user)
        self.assertEqual(workday.hours_of(c, "UTC"), (c.business_hours, CPH))
        c.business_hours = {}
        self.assertEqual(workday.hours_of(c, CPH), (WEEK, "UTC"))
        c.user_id = None
        self.assertEqual(workday.hours_of(c, CPH), (workday.USUAL, CPH))
        c.business_hours, c.business_hours_tz = {"0": "nonsense"}, "UTC"
        self.assertEqual(workday.hours_of(c, CPH), (workday.USUAL, CPH))


class DueTests(SimpleTestCase):
    """Which mails are due, minute by minute."""

    def sent(self, *turns, hours=(WEEK, "UTC"), first=at(1), last=at(16), **team):
        """``[(when, reason, who)]``: each mail at the first minute it is due."""
        team = SimpleNamespace(**{"before_mail": True, "handover_mail": True, "end_mail": True,
                                  "workday_mails": False, **team})
        turns = [steps.Turn(None, at(1) - 30 * sc.DAY, turns[0][1]),
                 *(steps.Turn(*t) for t in turns)]
        out, seen, now = [], set(), first
        while now < last:
            for reason, turn, moment in steps._due(team, turns, lambda _: hours, now):
                if (reason, moment) not in seen:
                    seen.add((reason, moment))
                    out.append((now, reason, turn.contact))
            now += dt.timedelta(minutes=10)
        return out

    def test_at_once(self):
        got = self.sent(("anna", at(5, 8), at(9, 20)), ("bo", at(9, 20), at(20)))
        soon = dt.timedelta(minutes=10)
        self.assertEqual(got, [
            (at(4, 8), "before", "anna"), (at(5, 8) + soon, "handover", "anna"),
            (at(8, 20), "before", "bo"), (at(9, 20) + soon, "ended", "anna"),
            (at(9, 20) + soon, "handover", "bo")])

    def test_at_work_only(self):
        """A turn from Saturday evening: Friday morning before it, and Monday
        morning for what happened in the weekend."""
        got = self.sent(("anna", at(5, 8), at(9, 20)), ("bo", at(9, 20), at(20)),
                        workday_mails=True)
        self.assertEqual(got, [
            (at(4, 8), "before", "anna"), (at(5, 8, 10), "handover", "anna"),
            (at(8, 8), "before", "bo"), (at(11, 8), "ended", "anna"),
            (at(11, 8), "handover", "bo")])

    def test_never_outside_the_hours(self):
        turns = [(who, at(2 + n, 3 * n), at(3 + n, 3 * n + 3))
                 for n, who in enumerate(["anna", "bo", "carla"] * 2)]
        for when, *_ in self.sent(*turns, workday_mails=True):
            self.assertEqual(workday.at_work((WEEK, "UTC"), when), when)

    def test_a_turn_that_is_over_by_monday_has_not_begun_then(self):
        got = self.sent(("anna", at(9, 8), at(10, 8)), ("bo", at(10, 8), at(20)),
                        workday_mails=True)
        self.assertEqual([(r, w) for _, r, w in got], [
            ("before", "anna"), ("before", "bo"), ("ended", "anna"), ("handover", "bo")])

    def test_only_what_is_chosen(self):
        turns = [("anna", at(5, 8), at(6, 8)), ("bo", at(6, 8), at(7, 8))]
        for name, reason in (("before_mail", "before"), ("handover_mail", "handover"),
                             ("end_mail", "ended")):
            off = {"before_mail": False, "handover_mail": False, "end_mail": False, name: True}
            self.assertEqual({r for _, r, _ in self.sent(*turns, **off)}, {reason})

    def test_added_late(self):
        turn = ("anna", at(5, 8), at(6, 8))
        self.assertEqual(self.sent(turn, first=at(4, 15), last=at(5, 8)),
                         [(at(4, 15), "before", "anna")])
        # Less than an hour before: the mail when it begins says it.
        self.assertEqual(self.sent(turn, first=at(5, 7), last=at(5, 8)), [])
        # On Saturday for Sunday: it is not a workday.
        turn = ("anna", at(10, 8), at(11, 8))
        self.assertEqual(self.sent(turn, first=at(9, 9), last=at(10, 8), workday_mails=True), [])

    def test_hours_of_the_team_are_no_end(self):
        def span(state, who, a, b):
            return sc.Span(a, b, state, who)

        turns = steps.turns_in([
            span(sc.ON, "anna", at(4, 8), at(4, 16)), span(sc.OFF_HOURS, None, at(4, 16), at(5, 8)),
            span(sc.ON, "anna", at(5, 8), at(5, 16)), span(sc.GAP, "bo", at(5, 16), at(6, 8)),
            span(sc.ON, "anna", at(6, 8), at(6, 16))])
        self.assertEqual([(t.contact, t.start, t.end) for t in turns], [
            ("anna", at(4, 8), at(5, 16)), (None, at(5, 16), at(6, 8)),
            ("anna", at(6, 8), at(6, 16))])


class SendTests(Alerts):
    def setUp(self):
        super().setUp()
        self.net.rotations.all().delete()
        OnCallShift.objects.all().delete()

    def choose(self, **kw):
        type(self.net).objects.filter(pk=self.net.pk).update(**kw)

    def plan(self, contact, start, end):
        """From and to in hours from now."""
        return OnCallShift.objects.create(
            tenant=self.tenant, team=self.net, contact=contact,
            start=self.now + start * HOUR, end=self.now + end * HOUR)

    def run_at(self, now):
        # The mail reads the clock itself.
        with mock.patch("oncall.steps.timezone.now", return_value=now):
            steps.run(self.tenant.pk, now)

    def reasons(self):
        return sorted(AlertDelivery.objects.values_list("contact_name", "reason"))

    def test_the_day_before_goes_out_once(self):
        self.choose(before_mail=True)
        s = self.plan(self.anna, 20, 40)
        self.later(0)
        sent = mail.outbox[0]
        self.assertTrue(sent.subject.startswith("On call from "), sent.subject)
        self.assertIn("You are on call for Network from ", sent.body)
        self.assertEqual(self.to(), ["anna"])
        AlertDelivery.objects.update(claimed_at=None)
        self.later(5)
        self.assertEqual(self.to(), [])
        # Moved to another time: that is news.
        OnCallShift.objects.filter(pk=s.pk).update(start=s.start + 2 * HOUR)
        self.later(10)
        self.assertEqual(self.to(), ["anna"])

    def test_a_shift_taken_off_the_plan_is_not_announced(self):
        self.choose(before_mail=True)
        self.plan(self.anna, 30, 40).delete()
        self.later(0)
        self.assertEqual(self.to(), [])

    def test_over_and_who_comes_next(self):
        self.choose(end_mail=True)
        self.plan(self.anna, -20, 0)
        self.plan(self.bo, 0, 40)
        self.run_at(self.now + dt.timedelta(minutes=5))
        self.assertEqual(mail.outbox[0].subject, "Your on-call turn is over: Network")
        self.assertIn("You are no longer on call for Network. Bo is on call now.",
                      " ".join(mail.outbox[0].body.split()))
        self.assertEqual(self.to(), ["anna"])
        self.run_at(self.now + dt.timedelta(minutes=9))
        self.assertEqual(self.reasons(), [("Anna", "ended")])

    def test_over_and_nobody_next(self):
        self.choose(end_mail=True)
        self.plan(self.anna, -20, 0)
        self.run_at(self.now + dt.timedelta(minutes=5))
        self.assertIn("Nobody is on call after you.", " ".join(mail.outbox[0].body.split()))

    def test_waits_for_the_workday_but_alerts_do_not(self):
        """Nobody works now: no mail about the turn, the alert at once."""
        self.choose(before_mail=True, handover_mail=True, end_mail=True, workday_mails=True)
        off = (self.now.weekday() + 3) % 7
        for c in (self.anna, self.bo):
            c.business_hours, c.business_hours_tz = {str(off): [["08:00", "16:00"]]}, "UTC"
            c.save()
        self.plan(self.bo, -20, 0)
        self.plan(self.anna, 0, 20)
        self.run_at(self.now + dt.timedelta(minutes=5))
        self.assertEqual(self.to(), [])
        self.begin(self.alert())
        self.assertEqual(self.to(), ["anna"])

    def test_not_after_it_began_when_the_mail_server_was_away(self):
        self.choose(before_mail=True)
        self.plan(self.anna, 20, 40)
        with mock.patch("oncall.mail.send", side_effect=OSError("away")):
            self.later(0)
        self.run_at(self.now + 21 * HOUR)
        self.assertEqual(self.to(), [])
        self.assertEqual(AlertDelivery.objects.get(reason="before").status, "skipped")

    def test_off_unless_chosen(self):
        self.assertEqual((self.net.before_mail, self.net.end_mail, self.net.workday_mails),
                         (False, False, False))
        self.plan(self.anna, -20, 0)
        self.plan(self.bo, 20, 40)
        self.run_at(self.now + dt.timedelta(minutes=5))
        self.assertEqual(self.to(), [])

    def test_the_job_looks_at_teams_with_any_of_them(self):
        self.choose(before_mail=True)
        self.plan(self.anna, 20, 40)
        self.assertEqual(steps.run_all(self.now), {"mails": 1, "failed": 0})
