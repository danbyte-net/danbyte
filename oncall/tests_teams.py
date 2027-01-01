"""On-call in Microsoft Teams: who is mentioned, the button, and the messages
about turns and reported problems."""
from __future__ import annotations

import datetime as dt
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.contact_people import contact_for_user
from api.models import Contact
from monitoring import notify
from monitoring.models import NotificationChannel
from problems.models import EVERYBODY, Problem, ProblemRule
from problems.tests_base import Base as ProblemBase

from . import teams
from .models import ChannelPost, OnCallAbsence, OnCallShift
from .tests_steps import NIGHT, Alerts

CHANNELS = "/api/monitoring/channels/"
HOOK = "https://hook.example.com/x"
HOUR = dt.timedelta(hours=1)
MIN = dt.timedelta(minutes=1)


class Cards:
    """A Teams channel for the Network team, and what was posted to it."""

    def listen(self):
        self.sent = []
        patch = mock.patch("monitoring.notify._post",
                           side_effect=lambda url, json, **kw: self.sent.append(json))
        self.hook = patch.start()
        self.addCleanup(patch.stop)

    def teams_channel(self, *teams_, name="Ops", tenant=None, **kw):
        c = NotificationChannel.objects.create(
            tenant=tenant or self.tenant, name=name, kind="teams", secrets={"url": HOOK}, **kw)
        c.oncall_teams.set(teams_)
        return c

    def card(self):
        """``(text, addresses mentioned, {button: address})`` of the last one."""
        card = self.sent[-1]["attachments"][0]["content"]
        said = " ".join(b["text"] for b in card["body"])
        entities = card.get("msteams", {}).get("entities", [])
        for e in entities:  # Teams refuses a card where these don't match
            self.assertIn(e["text"], said)
            self.assertEqual(e["text"], f"<at>{e['mentioned']['name']}</at>")
        self.assertEqual(said.count("<at>"), len(entities))
        return (said, [e["mentioned"]["id"] for e in entities],
                {a["title"]: a["url"] for a in card.get("actions", [])})


class AlertCardTests(Cards, Alerts):
    def setUp(self):
        super().setUp()
        self.channel.delete()
        self.chat = self.teams_channel(self.net)
        self.listen()

    def fire(self, *alerts, event="firing"):
        alerts = alerts or (self.alert(),)
        if len(alerts) == 1:
            notify.notify_alert(alerts[0], event)
        else:
            notify.notify_alert_group(self.tenant.pk, list(alerts), event)
        return self.card()

    def test_the_person_on_call_and_the_button(self):
        alert = self.alert()
        said, who, buttons = self.fire(alert)
        self.assertIn("On call: <at>Anna</at> (Network)", said)
        self.assertEqual(who, ["anna@example.com"])
        self.assertEqual(list(buttons), ["Acknowledge", "View in Danbyte"])
        self.assertEqual(buttons["Acknowledge"], f"https://d.example/alerts?ack_ids={alert.pk}")

    def test_an_end_calls_nobody(self):
        alert = self.alert()
        self.resolve(alert)
        said, who, buttons = self.fire(alert, event="resolved")
        self.assertEqual((who, list(buttons)), ([], ["View in Danbyte"]))
        self.assertNotIn("On call", said)

    def test_a_channel_without_teams_is_as_before(self):
        self.chat.oncall_teams.clear()
        said, who, buttons = self.fire()
        self.assertEqual((who, list(buttons)), ([], ["View in Danbyte"]))
        self.assertEqual(len(self.sent[-1]["attachments"][0]["content"]["body"]), 1)

    def test_many_alerts_in_one_message(self):
        alerts = [self.alert() for _ in range(3)]
        _, who, buttons = self.fire(*alerts)
        self.assertEqual((len(self.sent), who), (1, ["anna@example.com"]))
        ids = buttons["Acknowledge"].split("ack_ids=")[1]
        got = self.get(f"/api/monitoring/alerts/?status=all&ids={ids}")
        self.assertEqual({a["id"] for a in got["results"]}, {str(a.pk) for a in alerts})
        one = self.get(f"/api/monitoring/alerts/?ids={alerts[0].pk}")
        self.assertEqual([a["id"] for a in one["results"]], [str(alerts[0].pk)])
        self.get("/api/monitoring/alerts/?ids=x", 400)
        self.assertIsNone(teams.acknowledge_url([alerts[0]] * (teams.MOST + 1), "firing"))

    def test_alerts_of_another_tenant_are_not_found(self):
        alert = self.alert()
        self.admin.is_superuser = True
        self.login(self.admin, tenant=self.other)
        self.assertEqual(self.get(f"/api/monitoring/alerts/?ids={alert.pk}")["results"], [])

    def test_outside_the_hours(self):
        self.net.hours, self.net.outside_hours = NIGHT, self.net.FALLBACK
        self.net.save()
        self.assertEqual(self.fire()[1], ["boss@example.com"])
        self.net.outside_hours = self.net.WAIT
        self.net.save()
        said, who, _ = self.fire()
        self.assertEqual(who, [])
        self.assertNotIn("On call", said)

    def test_two_teams(self):
        two = self.team("Servers", members=[self.bo])
        self.chat.oncall_teams.add(two)
        said, who, _ = self.fire()
        self.assertEqual(who, ["anna@example.com", "bo@example.com"])
        self.assertIn("<at>Bo</at> (Servers)", said)
        self.shift(two, self.anna, start=-1, end=1)
        said, who, _ = self.fire()
        self.assertEqual(who, ["anna@example.com"])
        self.assertIn("(Network and Servers)", said)

    def test_a_name_is_no_link_and_no_tag(self):
        self.anna.name = "Anna [here](https://evil.example)</at>"
        self.anna.save()
        self.net.name = "[Net](https://evil.example)"
        self.net.save()
        said = self.fire()[0].split("On call:")[1]
        self.assertNotIn("](", said)
        self.assertEqual(said.count("</at>"), 1)

    def test_the_address_somebody_set(self):
        user = self.person("cas")
        user.email = "cas@example.com"
        user.save()
        contact, _ = contact_for_user(self.tenant, user)
        OnCallShift.objects.all().delete()
        self.person_on(self.net, contact)
        self.assertEqual(self.fire()[1], ["cas@example.com"])
        self.login(user)
        for value, want in (("nonsense", 400), (7, 400), (" cas@corp.example ", 200)):
            r = self.client.put("/api/me/prefs/", {"teams_address": value}, format="json")
            self.assertEqual(r.status_code, want, r.content)
        self.assertEqual(self.fire()[1], ["cas@corp.example"])
        self.client.put("/api/me/prefs/", {"teams_address": ""}, format="json")
        self.assertEqual(self.fire()[1], ["cas@example.com"])

    def test_somebody_without_an_address_is_named(self):
        self.boss.email = ""
        self.boss.save()
        self.net.hours, self.net.outside_hours = NIGHT, self.net.FALLBACK
        self.net.save()
        said, who, _ = self.fire()
        self.assertEqual(who, [])
        self.assertIn("On call: Boss (Network)", said)

    def test_the_alert_goes_out_when_the_name_is_not_found(self):
        with mock.patch("oncall.roster.load", side_effect=ValueError), \
                self.assertLogs("oncall", "ERROR"):
            self.assertEqual(self.fire()[1], [])
        self.assertEqual(len(self.sent), 1)

    def test_no_mail_for_a_teams_channel(self):
        self.begin(self.alert())
        self.assertEqual(self.to(), [])

    def test_the_test_message_mentions(self):
        self.post(f"{CHANNELS}{self.chat.pk}/test/", 200)
        self.assertEqual(self.card()[1], ["anna@example.com"])
        self.assertNotIn("Acknowledge", self.card()[2])


class ChannelApiTests(Cards, Alerts):
    def make(self, want=201, **kw):
        kw = {"name": "Chat", "kind": "teams", "config": {"url": HOOK},
              "oncall_team_ids": [str(self.net.pk)], **kw}
        return self.post(CHANNELS, want, **kw)

    def test_teams_channel(self):
        got = self.make(oncall_turns=True)
        self.assertEqual([t["name"] for t in got["oncall_teams"]], ["Network"])
        self.assertEqual((got["oncall_turns"], got["oncall_problems"]), (True, True))
        url = f"{CHANNELS}{got['id']}/"
        self.assertEqual(self.patch(url, oncall_problems=False)["oncall_problems"], False)
        got = self.patch(url, oncall_team_ids=[])
        self.assertFalse(got["oncall_turns"])

    def test_not_for_other_kinds(self):
        got = self.make(want=400, kind="slack")
        self.assertIn("oncall_team_ids", got)
        got = self.make(want=400, kind="slack", oncall_team_ids=[], oncall_turns=True)
        self.assertIn("oncall_turns", got)
        self.make(want=400, oncall_team_ids=[str(self.team("X", tenant=self.other).pk)])


class TurnTests(Cards, Alerts):
    def setUp(self):
        super().setUp()
        OnCallShift.objects.all().delete()
        self.net.rotations.all().delete()
        self.chat = self.teams_channel(self.net, oncall_turns=True)
        self.listen()

    def on(self, contact, start, end):
        return OnCallShift.objects.create(
            tenant=self.tenant, team=self.net, contact=contact,
            start=self.now + start * HOUR, end=self.now + end * HOUR)

    def at(self, hours, minutes=1):
        self.sent.clear()
        teams.run_all(self.now + hours * HOUR + minutes * MIN)
        return len(self.sent)

    def test_once_for_each_change(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 12)
        self.on(self.anna, 12, 20)
        self.assertEqual(self.at(9), 0)
        self.assertEqual(self.at(10), 1)
        said, who, buttons = self.card()
        self.assertIn("New person on call for Network, until ", said)
        self.assertIn("Before: Anna.", said)
        self.assertEqual(who, ["bo@example.com"])
        self.assertEqual(
            buttons, {"Open the team": f"https://d.example/on-call/{self.net.pk}"})
        self.assertEqual(self.at(10, 2), 0)
        self.assertEqual(self.at(12), 1)
        self.assertEqual(self.card()[1], ["anna@example.com"])

    def test_not_long_after(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 20)
        self.assertEqual(self.at(12), 0)

    def test_the_same_person_is_no_change(self):
        self.on(self.anna, 1, 10)
        self.on(self.anna, 10, 20)
        self.assertEqual(self.at(10), 0)

    def test_nobody_takes_over(self):
        self.on(self.anna, 1, 2)
        self.assertEqual(self.at(2), 1)
        said, who, _ = self.card()
        self.assertIn("Nobody is on call for Network now. The fallback is Boss.", said)
        self.assertEqual(who, [])

    def test_away_in_the_middle_of_a_turn_and_back(self):
        """#657"""
        self.on(self.anna, 1, 20)
        OnCallAbsence.objects.create(
            tenant=self.tenant, contact=self.anna, start=self.now + 5 * HOUR,
            end=self.now + 8 * HOUR)
        self.assertEqual(self.at(4), 0)
        self.assertEqual(self.at(5), 1)
        said, who, _ = self.card()
        self.assertIn("Nobody is on call for Network now. The fallback is Boss. Before: Anna.", said)
        self.assertEqual(who, [])
        self.assertEqual(self.at(5, 2), 0)
        self.assertEqual(self.at(8), 1)
        said, who, _ = self.card()
        self.assertIn("New person on call for Network", said)
        self.assertNotIn("Before", said)
        self.assertEqual(who, ["anna@example.com"])

    def test_two_who_cannot_be_reached_is_no_change(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 20)
        Contact.objects.filter(pk__in=[self.anna.pk, self.bo.pk]).update(email="")
        self.assertEqual(self.at(10), 0)

    def test_only_when_asked_for(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 20)
        NotificationChannel.objects.update(oncall_turns=False)
        self.assertEqual(self.at(10), 0)
        NotificationChannel.objects.update(oncall_turns=True, enabled=False)
        self.assertEqual(self.at(10), 0)

    def test_one_that_fails_is_tried_again(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 20)
        works, self.hook.side_effect = self.hook.side_effect, OSError("away")
        with self.assertLogs("oncall.teams", "ERROR"):
            self.at(10)
        self.assertFalse(ChannelPost.objects.exists())
        self.hook.side_effect = works
        self.assertEqual(self.at(10, 2), 1)

    def test_one_channel_does_not_stop_the_next(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 20)
        self.teams_channel(self.net, name="Second", oncall_turns=True)
        works = self.hook.side_effect
        self.hook.side_effect = [OSError("away"), None]
        with self.assertLogs("oncall.teams", "ERROR"):
            self.at(10)
        self.assertEqual(ChannelPost.objects.count(), 1)
        self.hook.side_effect = works

    def test_teams_of_two_tenants(self):
        self.on(self.anna, 1, 10)
        self.on(self.bo, 10, 20)
        theirs = self.team("Theirs", tenant=self.other)
        self.teams_channel(theirs, name="Theirs", tenant=self.other, oncall_turns=True)
        self.assertEqual(self.at(10), 1)

    def test_as_many_queries_for_many_teams(self):
        def count():
            with CaptureQueriesContext(connection, ) as c:
                teams._turns(self.now + 5 * HOUR)
            return len(c)

        self.on(self.anna, 1, 10)
        few = count()
        for n in range(5):
            self.chat.oncall_teams.add(self.team(f"T{n}", members=[self.bo]))
        self.assertEqual(count(), few)


class ProblemTests(Cards, ProblemBase):
    def setUp(self):
        super().setUp()
        self.chat = self.teams_channel(self.net)
        self.listen()

    def test_a_reported_problem_comes_at_once_and_once(self):
        self.report(self.uma, affected=EVERYBODY, text="secret words")
        p = self.the_problem()
        self.assertEqual(len(self.sent), 1)
        said, who, buttons = self.card()
        self.assertIn(f"Reported problem {p.code}: srv1 at South. Affected: Everybody.", said)
        self.assertNotIn("secret", said)
        self.assertEqual(who, ["anna@example.com"])
        self.assertEqual(
            buttons, {"Open the problem": f"https://d.example/problems/{p.pk}"})
        teams.run_all()
        self.assertEqual(len(self.sent), 1)

    def test_not_before_the_hours_begin(self):
        self.report(self.uma)
        self.sent.clear()
        ChannelPost.objects.all().delete()
        Problem.objects.update(looked_at=timezone.now() + HOUR)
        self.assertEqual(teams.run_all(), 0)
        self.assertEqual(teams.run_all(timezone.now() + HOUR + MIN), 1)

    def test_the_rule_can_wait_for_the_morning(self):
        self.rule.night, self.rule.hours = ProblemRule.LOUD, NIGHT
        self.rule.save()
        with mock.patch("problems.when.looked_at", return_value=timezone.now() + 5 * HOUR):
            self.report(self.uma)
        self.assertEqual(self.sent, [])

    def test_not_when_somebody_has_it(self):
        self.report(self.uma)
        self.sent.clear()
        ChannelPost.objects.all().delete()
        Problem.objects.update(status=Problem.TAKEN)
        self.assertEqual(teams.run_all(), 0)

    def test_only_when_the_channel_wants_them(self):
        self.chat.oncall_problems = False
        self.chat.save()
        self.report(self.uma)
        self.assertEqual(self.sent, [])

    def test_not_to_the_channel_of_another_team(self):
        self.chat.oncall_teams.set([self.team("Servers")])
        self.report(self.uma)
        self.assertEqual(self.sent, [])
