"""Cases a review of reported problems found: who is asked, and who learns what."""
from __future__ import annotations

import datetime as dt
import json
import re
from unittest import mock

from django.core import mail
from django.utils import timezone

from core.models import TenantSettings
from integrations.models import Webhook
from monitoring.models import Alert, NotificationChannel
from oncall import roster, steps
from oncall.models import AlertDelivery, OnCallAlert

from .models import Problem, ProblemRule, ProblemSettings
from .tests_base import RULES, Base, P

LINK = "/api/oncall/acknowledge/"
HOUR = dt.timedelta(hours=1)
EVENING = {str(d): [["18:00", "22:00"]] for d in range(7)}
WORKDAYS = {str(d): [["08:00", "16:00"]] for d in range(5)}


class Review(Base):
    def aged(self, **by):
        """What was sent is ``by`` older, or old enough for the next mail."""
        for d in AlertDelivery.objects.all():
            for name in ("claimed_at", "created_at", "sent_at"):
                at = getattr(d, name)
                setattr(d, name, at and at - dt.timedelta(**(by or {"minutes": 5})))
            d.save()

    def token(self):
        return re.search(r"/acknowledge#([\w-]{43})", mail.outbox[0].body)[1]

    def separate(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})

    def act(self, name, want=200, problem=None, **data):
        self.login(self.admin)
        return self.do(f"{P}{(problem or self.the_problem()).pk}/{name}/", want, **data)


class AskedTests(Review):
    def waits(self, hours):
        self.net.hours, self.net.outside_hours = hours, "wait"
        self.net.save()

    def test_hours_that_never_meet(self):
        self.waits(EVENING)
        ProblemRule.objects.update(hours=WORKDAYS)
        self.login(self.uma)
        self.assertFalse(self.about(self.dev)["can_report"])
        self.report(self.uma, want=400)
        self.login(self.admin)
        self.assertEqual(self.get(f"{RULES}{self.rule.pk}/")["problem"], "never_open")
        ProblemRule.objects.update(night="always")
        self.assertEqual(self.get(f"{RULES}{self.rule.pk}/")["problem"], "")

    def reopened_at(self, hour, minute):
        """A problem whose rule changed, solved and open again at this time
        tomorrow. The team works from 18 to 22."""
        self.waits(EVENING)
        zone = roster.load([self.net], self.now, self.now).rules[self.net.pk].zone
        real = timezone.now
        ahead = (real() + dt.timedelta(days=1)).astimezone(zone).replace(
            hour=hour, minute=minute, second=0) - real()
        clock = mock.patch("django.utils.timezone.now", lambda: real() + ahead)
        clock.start()
        self.addCleanup(clock.stop)
        self.report(self.uma)
        self.to()
        ProblemRule.objects.update(hours=WORKDAYS)
        self.act("solve")
        self.act("reopen")
        self.aged()
        self.to()
        return self.the_problem()

    def test_a_rule_that_changes_leaves_no_problem_behind(self):
        """The hours of the team alone count then."""
        p = self.reopened_at(12, 0)
        now = timezone.now()
        begins = steps.Book([self.net], now).span(self.net, now)
        self.assertEqual((begins.state, p.looked_at), ("off_hours", begins.end))
        steps.run(self.tenant.pk, p.looked_at + dt.timedelta(minutes=1))
        self.assertEqual(self.to(), ["anna"])

    def test_opened_again_in_the_evening(self):
        p = self.reopened_at(19, 30)
        steps.run(self.tenant.pk, p.looked_at + dt.timedelta(minutes=1))
        self.assertEqual(self.to(), ["anna"])

    def test_opened_again_in_the_last_minute(self):
        """Nobody is asked at night, and Anna is asked the next evening."""
        p = self.reopened_at(21, 59)
        for wait, asked in ((dt.timedelta(minutes=2), []), (12 * HOUR, []),
                            (20 * HOUR + dt.timedelta(minutes=2), ["anna"])):
            steps.run(self.tenant.pk, p.looked_at + wait)
            self.assertEqual(self.to(), asked)

    def test_the_first_moment_in_both(self):
        """The rule opens at 8 and the team at 14: nobody at 8, Anna at 14."""
        day = (timezone.now().weekday() + 2) % 7
        self.waits({str(day): [["14:00", "20:00"]]})
        ProblemRule.objects.update(hours={str(day): [["08:00", "16:00"]]})
        got = self.report(self.uma)
        at = dt.datetime.fromisoformat(str(got["looked_at"]))
        self.assertEqual(at, steps.Book([self.net], self.now).span(self.net, self.now).end)
        steps.run(self.tenant.pk, at - 2 * HOUR)
        self.assertEqual(self.to(), [])
        steps.run(self.tenant.pk, at + dt.timedelta(minutes=1))
        self.assertEqual(self.to(), ["anna"])

    def test_a_new_rule_for_a_team_that_waits_has_no_hours(self):
        self.login(self.admin)
        said = {"team_id": str(self.net.pk), "object_types": ["device"]}
        self.assertEqual(self.post(RULES, 201, name="a", **said)["hours"], WORKDAYS)
        self.waits(EVENING)
        self.assertEqual(self.post(RULES, 201, name="b", **said)["hours"], {})
        self.assertEqual(self.post(RULES, 201, name="c", hours=WORKDAYS, **said)["problem"],
                         "never_open")

    def test_a_new_report_wakes_a_problem_nobody_took(self):
        self.report(self.uma)
        for minutes in (16, 32, 48, 64):
            self.later(minutes)
        self.assertEqual(OnCallAlert.objects.get().state, "done")
        self.aged(hours=3)
        self.to()
        self.report(self.user("a"))
        self.assertEqual(self.to(), [])
        self.aged(hours=2)
        self.report(self.user("b"))
        self.assertEqual(self.to(), ["anna"])
        self.aged()
        self.report(self.user("c"))
        self.assertEqual(self.to(), [])

    def test_a_new_report_moves_a_problem_whose_team_is_gone(self):
        web = self.team("Web", members=[self.bo], handover_mail=False, fallback=self.bo)
        self.report(self.uma)
        self.to()
        self.anna.email = self.boss.email = ""
        self.anna.save()
        self.boss.save()
        self.net.rotations.all().delete()
        self.rule.team = web
        self.rule.save()
        got = self.report(self.user("bob"), affected="everybody")
        self.assertEqual((got["joined"], got["looked_at"]), (True, "now"))
        self.assertEqual(self.to(), ["bo"])
        self.assertEqual(self.the_problem().team, web)

    def test_works_again_and_reopen_in_turn(self):
        got = self.report(self.uma)
        row, codes = f"{P}mine/{got['id']}/", []
        for _ in range(25):
            self.aged()
            self.do(f"{row}works/", 200)
            with self.captureOnCommitCallbacks(execute=True):
                codes.append(self.client.post(f"{row}reopen/", {}, format="json").status_code)
            if codes[-1] != 200:
                break
        self.assertEqual((codes[-1], len(codes)), (429, 20))
        self.assertLessEqual(self.to().count("anna"), 4)

    def test_opened_twice_asks_an_hour_later(self):
        got = self.report(self.uma)
        for _ in range(2):
            self.do(f"{P}mine/{got['id']}/works/", 200)
            self.do(f"{P}mine/{got['id']}/reopen/", 200)
        self.assertGreater(self.the_problem().looked_at, timezone.now() + 50 * dt.timedelta(minutes=1))
        self.to()
        self.later(30)
        self.assertNotIn("Problem reported: srv1", [m.subject for m in mail.outbox])
        self.to()
        self.later(62)
        self.assertEqual(self.to(), ["anna"])

    def test_handed_to_a_team_with_the_same_person(self):
        self.report(self.uma)
        self.to()
        # The minute between two mails is over; when she was asked stays.
        AlertDelivery.objects.update(claimed_at=timezone.now() - dt.timedelta(minutes=5))
        web = self.team("Web", members=[self.anna], handover_mail=False)
        self.act("hand-over", team_id=str(web.pk))
        self.assertEqual(self.to(), ["anna"])

    def test_an_alert_doesnt_wait_for_a_problem(self):
        NotificationChannel.objects.create(
            tenant=self.tenant, name="N", kind="email", config={}).oncall_teams.add(self.net)

        def alert(key):
            a = Alert.objects.create(
                tenant=self.tenant, kind="http", severity="critical", check_status="down",
                dedup_key=key, opened_at=self.now, target_ip=self.ip(f"10.0.0.{key}"))
            with self.captureOnCommitCallbacks(execute=True):
                steps.begin(self.tenant.pk, [a])

        self.report(self.uma)
        self.assertEqual(self.to(), ["anna"])
        self.report(self.uma, self.device("two"))
        self.assertEqual(self.to(), [])  # problems keep their distance
        alert("1")
        self.assertEqual(self.to(), ["anna"])
        alert("2")
        self.assertEqual(self.to(), [])  # and so do alerts

    def test_the_link_of_a_team_that_handed_it_over(self):
        self.report(self.uma, text="for the first team")
        token = self.token()
        web = self.team("Web", members=[self.bo], handover_mail=False, fallback=self.bo)
        self.act("hand-over", team_id=str(web.pk))
        self.client.logout()
        self.do(f"{LINK}look/", 404, token=token)
        self.do(LINK, 404, token=token)
        p = self.the_problem()
        self.assertEqual((p.status, p.team), ("new", web))

    def test_the_mail_leads_to_each_problem(self):
        self.report(self.uma)
        p = self.the_problem()
        body = mail.outbox[0].body
        self.assertIn(f"Open the problem: https://d.example/problems/{p.pk}", body)
        self.assertIn("Take: ", body)
        self.client.logout()
        got = self.do(LINK, 200, token=self.token())
        self.assertEqual(got["problems"][0]["id"], str(p.pk))
        self.to()
        for n in range(3):
            self.report(self.uma, self.device(f"d{n}"))
        self.aged()
        mail.outbox.clear()
        self.later(0)
        body = mail.outbox[0].body
        self.assertIn("Take all 3 problems: ", body)
        self.assertEqual(body.count("Open the problem: "), 3)


class KnownTests(Review):
    def test_the_manager_of_one_site(self):
        self.a_rule("North", object_types=["device"])
        self.report(self.uma, self.device("far", site=self.north))
        south = self.user("s", types=["user", "device", "problem"], sites=[self.south],
                          actions=("view", "change"))
        self.login(south)
        self.assertEqual(self.get(P)["count"], 0)
        self.assertFalse(self.get(f"{P}access/")["settings"])
        self.get(f"{P}settings/", 403)
        self.login(self.user("t", types=["user"], actions=("view", "change")))
        self.assertEqual(self.get(P)["count"], 1)
        self.get(f"{P}settings/")

    def test_the_team_name_tells_no_hand_over(self):
        ProblemSettings.objects.create(tenant=self.tenant, visible="some")
        web = self.team("Web", members=[self.bo], handover_mail=False)
        self.report(self.uma)
        self.act("hand-over", team_id=str(web.pk))
        bob, clean = self.user("bob"), self.device("clean")
        for obj in (self.dev, clean):
            self.report(bob, obj)
            self.assertEqual(self.about(obj)["problems"][0]["team_name"], "Network")
        self.assertEqual({r["team_name"] for r in self.get(f"{P}mine/")["results"]}, {"Network"})
        self.to()
        self.act("take", problem=Problem.objects.get(object_name="srv1"))
        for m in mail.outbox:
            if m.to == ["bob@example.com"]:
                self.assertNotIn("Web", m.body)
        # What happens after their own report they may know.
        self.act("hand-over", problem=Problem.objects.get(object_name="clean"),
                 team_id=str(web.pk))
        self.login(bob)
        self.assertEqual(self.about(clean)["problems"][0]["team_name"], "Web")

    def test_a_merge_shows_nothing_more(self):
        cam = self.device("camera")
        self.a_rule("Cameras", picks=[cam], visible="some", position=0)
        self.report(self.uma, cam)
        self.report(self.uma)
        hidden, open_ = (Problem.objects.get(object_name=n) for n in ("camera", "srv1"))
        self.act("merge", problem=hidden, into=str(open_.pk))
        self.login(self.user("bob"))
        self.assertEqual(self.about(cam)["problems"], [])
        self.assertEqual(set(self.get(f"{P}open/?object_type=device")["ids"]), {str(self.dev.pk)})
        self.assertFalse(self.report(self.user("carl"), cam)["joined"])
        self.assertEqual(self.about(self.dev)["problems"][0]["reports"], 1)

    def test_a_merge_into_a_hidden_one(self):
        cam = self.device("camera")
        self.a_rule("Cameras", picks=[cam], visible="some", position=0)
        self.report(self.uma, cam)
        self.report(self.uma)
        hidden, open_ = (Problem.objects.get(object_name=n) for n in ("camera", "srv1"))
        self.act("merge", problem=open_, into=str(hidden.pk))
        self.login(self.user("bob"))
        self.assertEqual((self.about(cam)["problems"], self.about(self.dev)["problems"]), ([], []))

    def test_questions_after_a_merge(self):
        two, bob = self.device("two"), self.user("bob")
        self.report(self.uma)
        self.report(bob, two)
        p, q = (Problem.objects.get(object_name=n) for n in ("srv1", "two"))
        self.act("ask", problem=p, text="for uma")
        self.act("ask", problem=q, text="for bob")
        self.act("merge", problem=q, into=str(p.pk))

        def asked(user):
            self.login(user)
            return [t["text"] for t in self.get(f"{P}mine/")["results"][0]["talk"]]

        self.assertEqual((asked(self.uma), asked(bob)), (["for uma"], ["for bob"]))
        self.act("ask", problem=p, text="for both")
        self.assertEqual((asked(self.uma), asked(bob)),
                         (["for uma", "for both"], ["for bob", "for both"]))

    def test_teams_of_another_site(self):
        self.separate()
        north = self.team("North", owning_site=self.north, members=[self.bo], handover_mail=False)
        south = self.user("s", types=["device", "problem", "oncallteam"], sites=[self.south],
                          actions=("view", "change"))
        self.report(self.uma)
        url = f"{P}{self.the_problem().pk}/hand-over/"
        self.login(south)
        self.assertEqual([t["name"] for t in self.get(f"{P}access/")["teams"]], ["Network"])
        self.do(url, 400, team_id=str(north.pk))
        self.bo.user = south
        self.bo.save()
        self.do(url, 200, team_id=str(north.pk))

    def test_no_webhook_hears_of_a_problem(self):
        Webhook.objects.create(tenant=self.tenant, name="w", object_types=["*"],
                               payload_url="https://example.invalid/")
        Webhook.objects.create(tenant=self.tenant, name="x", object_types=["problem"],
                               payload_url="https://example.invalid/")
        with mock.patch("integrations.webhooks._enqueue") as sent:
            self.report(self.uma)
            self.assertNotIn("problem", [c.args[2] for c in sent.call_args_list])
            self.device("other")
            with self.captureOnCommitCallbacks(execute=True):
                self.device("heard")
            self.assertTrue(sent.called)
        self.login(self.admin)
        self.post("/api/webhooks/", 400, name="y", object_types=["device", "problem"],
                  payload_url="https://example.com/")
        self.assertEqual(self.get("/api/rbac/object-types/")["not_announced"], ["problem"])

    def test_the_change_log_needs_the_object_too(self):
        self.report(self.uma)
        self.act("message", text="the message")
        url = "/api/changelog/?object_type=problems.problem"
        self.login(self.user("blind", types=["problem"]))
        got = self.get(url)
        self.assertEqual((got["count"], "the message" in json.dumps(got)), (0, False))
        self.login(self.user("sees", types=["problem", "device"]))
        self.assertGreater(self.get(url)["count"], 0)

    def test_deleting_a_team_names_no_problem(self):
        ProblemSettings.objects.create(tenant=self.tenant, visible="some")
        self.report(self.uma)
        number = self.the_problem().code
        ProblemRule.objects.all().delete()
        self.login(self.user("d", types=["oncallteam"], actions=("view", "delete")))
        r = self.client.delete(f"/api/oncall/teams/{self.net.pk}/")
        self.assertEqual(r.status_code, 409)
        self.assertNotIn(number, r.json()["detail"])

    def test_digits_that_are_none(self):
        self.login(self.admin)
        self.get(f"{P}?taken_by=²", 400)
        self.assertEqual(self.get(f"{P}?search=²")["count"], 0)
