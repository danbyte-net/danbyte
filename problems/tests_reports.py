"""Reporting a problem, what others may know of it, and what a reporter hears."""
from __future__ import annotations

import datetime as dt
import uuid

from django.contrib.auth.models import Group
from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import InstalledSoftware
from core.models import DeploymentSettings, Notification

from . import work
from .models import Problem, ProblemReport, ProblemRule, ProblemSettings
from .tests_base import Base, P


class ReportTests(Base):
    def test_what_the_button_says_is_what_happens(self):
        self.login(self.uma)
        got = self.about(self.dev)
        self.assertTrue(got["can_report"])
        self.assertEqual(got["rule"]["team"]["name"], "Network")
        self.assertEqual((got["problems"], got["looked_at"]["me"]), ([], "now"))
        made = self.report(self.uma, affected="several")
        self.assertEqual((made["joined"], made["looked_at"]), (False, "now"))
        p = self.the_problem()
        self.assertEqual((p.object_name, p.site, p.team_name, p.affected, p.status),
                         ("srv1", self.south, "Network", "several", "new"))
        self.assertEqual(made["number"], p.code)
        said = self.about(self.dev)["problems"][0]
        self.assertEqual((said["number"], said["mine"], said["joined"], said["reports"],
                          said["state"], said["can_open"]),
                         (p.code, True, False, 1, "reported", False))

    def test_no_button_and_no_report_without_a_receiver(self):
        def neither():
            self.login(self.uma)
            self.assertFalse(self.about(self.dev)["can_report"])
            self.report(self.uma, want=400)

        self.rule.enabled = False
        self.rule.save()
        neither()
        self.rule.enabled = True
        self.rule.save()
        for c in (self.anna, self.bo, self.boss):
            c.email = ""
            c.save()
        neither()
        self.anna.email = "anna@example.com"
        self.anna.save()
        self.assertTrue(self.about(self.dev)["can_report"])
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        neither()
        self.assertFalse(Problem.objects.exists())

    def test_what_the_user_may_not_view_is_not_there(self):
        theirs = self.device("x", tenant=self.other)
        only = self.user("only", types=["device"], sites=[self.north])
        self.login(only)
        texts = set()
        for obj in (self.dev, theirs, self.app("ERP")):
            r = self.client.get(f"{P}for/?object_type={obj._meta.model_name}&object_id={obj.pk}")
            texts.add((r.status_code, r.content))
            self.report(only, obj, want=404)
        r = self.client.get(f"{P}for/?object_type=device&object_id={uuid.uuid4()}")
        texts.add((r.status_code, r.content))
        self.assertEqual({s for s, _ in texts}, {404})
        self.assertEqual(len(texts), 1)
        self.get(f"{P}for/?object_type=tenant&object_id={self.tenant.pk}", 404)
        self.get(f"{P}for/?object_type=device&object_id=x", 404)
        self.get(f"{P}open/?object_type=x", 400)

    def test_refused(self):
        for bad in ({"text": " "}, {"text": "x" * 10001}, {"affected": "x"},
                    {"since": (timezone.now() + dt.timedelta(days=1)).isoformat()}):
            with self.subTest(bad):
                self.report(self.uma, want=400, **bad)

    def test_a_second_report_joins_and_other_does_not(self):
        self.report(self.uma)
        bob = self.user("bob")
        got = self.report(bob, text="Me too")
        self.assertTrue(got["joined"])
        self.assertEqual(self.the_problem().reports.count(), 2)
        self.assertFalse(self.report(bob, other=True)["joined"])
        self.assertEqual(Problem.objects.count(), 2)

    def test_i_have_this_too(self):
        self.report(self.uma)
        p, bob = self.the_problem(), self.user("bob")
        self.login(bob)
        got = self.do(f"{P}{p.pk}/join/", affected="several")
        self.assertTrue(got["joined"])
        self.do(f"{P}{p.pk}/join/", 400, affected="me")
        self.do(f"{P}{uuid.uuid4()}/join/", 404, affected="me")
        self.login(self.user("only", types=["device"], sites=[self.north]))
        self.do(f"{P}{p.pk}/join/", 404, affected="me")
        p.refresh_from_db()
        self.assertEqual(p.affected, "several")

    def test_at_most_twenty_an_hour(self):
        for _ in range(work.PER_HOUR):
            self.report(self.uma)
        got = self.report(self.uma, want=429)
        self.assertIn("20 reports an hour", got["detail"])
        ProblemReport.objects.update(created_at=timezone.now() - dt.timedelta(hours=2))
        self.report(self.uma)

    def test_application_hosts(self):
        app = self.app("ERP")
        InstalledSoftware.objects.create(tenant=self.tenant, application=app, device=self.dev)
        self.report(self.admin)
        uma = self.user("uma2", types=["device", "application", "installedsoftware"])
        self.login(uma)
        got = self.about(app)
        self.assertFalse(got["can_report"])
        self.assertEqual(got["problems"][0]["via"],
                         {"object_type": "device", "id": str(self.dev.pk), "name": "srv1"})
        ids = self.get(f"{P}open/?object_type=application")["ids"]
        self.assertEqual(ids[str(app.pk)]["count"], 1)
        # Not from a host they may not view.
        self.login(self.user("only", types=["application", "installedsoftware"]))
        self.assertEqual(self.about(app)["problems"], [])
        self.assertEqual(self.get(f"{P}open/?object_type=application")["ids"], {})

    def test_deleting_the_account_forgets_the_name(self):
        self.report(self.uma)
        self.uma.delete()
        r = ProblemReport.objects.get()
        self.assertEqual((r.reporter, r.reporter_name, r.reporter_email), (None, "", ""))
        self.assertFalse(self.the_problem().events.filter(actor_name__gt="").exists())


class HiddenTests(Base):
    """Only the team and chosen groups know. Whatever somebody else asks, the
    answer is the one they would get if nobody had reported anything."""

    def setUp(self):
        super().setUp()
        ProblemSettings.objects.create(tenant=self.tenant, visible="some")
        self.bob = self.user("bob")

    def blank(self, got, **more):
        return {k: v for k, v in got.items() if k not in ("id", "number", *more)}

    def test_nothing_tells_of_it(self):
        self.login(self.bob)
        before = (self.about(self.dev), self.get(f"{P}open/?object_type=device"))
        self.report(self.uma, affected="everybody")
        p = self.the_problem()
        work.take(p, work.Actor(self.admin))
        work.message(p, work.Actor(self.admin), "We know")
        self.login(self.bob)
        self.assertEqual(before, (self.about(self.dev), self.get(f"{P}open/?object_type=device")))
        self.get(f"{P}{p.pk}/", 404)
        self.do(f"{P}{p.pk}/join/", 404, affected="me")
        self.assertEqual(self.get(f"{P}mine/")["count"], 0)
        self.assertFalse(self.get(f"{P}access/")["problems"])
        for text in (self.get(f"{P}?search=srv1"), self.get(f"{P}")):
            self.assertEqual(text["count"], 0)

        got = self.report(self.bob)
        clean = self.device("clean")
        other = self.report(self.bob, clean)
        self.assertEqual(self.blank(got), self.blank(other))
        self.assertEqual(set(got), set(other))
        self.assertNotEqual((got["id"], got["number"]), (str(p.pk), p.code))
        self.assertEqual(p.reports.count(), 2)

        a, b = (self.about(o)["problems"][0] for o in (self.dev, clean))
        for said in (a, b):
            self.assertEqual((said["reports"], said["state"], said["joined"], said["mine"],
                              said["public_message"], said["can_open"]),
                             (1, "reported", False, True, "", False))
        self.assertEqual((a["id"], a["number"]), (got["id"], got["number"]))
        rows = self.get(f"{P}mine/")["results"]
        keys = ("status", "public_message", "solved_at", "talk", "waiting", "can", "problem_id")
        self.assertEqual({str([r[k] for k in keys]) for r in rows}.__len__(), 1)
        ids = self.get(f"{P}open/?object_type=device")["ids"]
        self.assertEqual({(v["state"], v["count"]) for v in ids.values()}, {("reported", 1)})

    def test_works_again_reads_the_same_with_and_without_others(self):
        clean, answers = self.device("clean"), []
        self.report(self.uma)
        for obj in (self.dev, clean):
            mine = self.report(self.bob, obj)
            got = self.do(f"{P}mine/{mine['id']}/works/", 200)
            answers.append((got["status"], got["solved_text"], got["can"],
                            got["solved_at"] is None))
            self.assertEqual(self.about(obj)["problems"], [])
        self.assertEqual(answers[0], answers[1])
        self.assertEqual(answers[0][0], "solved")
        self.assertEqual({p.object_name: p.status for p in Problem.objects.all()},
                         {"srv1": "new", "clean": "solved"})

    def test_who_may_know(self):
        self.report(self.uma)
        desk = Group.objects.create(name="Desk")
        self.bob.groups.add(desk)
        self.anna.user = self.user("anna2")
        self.anna.save()

        def knows(user):
            self.login(user)
            return bool(self.about(self.dev)["problems"])

        self.assertEqual([knows(u) for u in (self.uma, self.bob, self.anna.user, self.admin)],
                         [True, False, True, True])
        ProblemSettings.objects.get().visible_groups.add(desk)
        self.assertTrue(knows(self.bob))
        # The rule has a say of its own.
        self.rule.visible = "some"
        self.rule.save()
        self.assertFalse(knows(self.bob))
        self.rule.visible_groups.add(desk)
        self.assertTrue(knows(self.bob))
        self.rule.visible = "all"
        self.rule.save()
        self.assertTrue(knows(self.user("carl")))
        self.rule.delete()
        self.assertFalse(knows(self.bob))

    def test_all_that_can_view_everything_cant_read_reports(self):
        self.report(self.uma)
        reader = self.user("reader", types=["*"])
        self.login(reader)
        self.assertEqual(self.about(self.dev)["problems"], [])
        self.assertEqual(self.get(P)["count"], 0)
        self.assertEqual(self.get("/api/changelog/?object_type=problems.problem")["count"], 0)


class ReporterMailTests(Base):
    def test_one_mail_per_event_and_person(self):
        self.report(self.uma)
        self.report(self.uma, text="Still")
        self.report(self.user("bob"))
        p = self.the_problem()
        self.assertEqual(self.to(), ["anna"])
        self.login(self.admin)
        self.do(f"{P}{p.pk}/take/", 200)
        self.assertEqual(sorted(self.to()), ["bob", "uma"])
        self.do(f"{P}{p.pk}/ask/", 200, text="Which port?",
                report_id=str(p.reports.get(reporter__username="bob").pk))
        self.assertIn("Which port?", mail.outbox[0].body)
        self.assertIn("Network wrote to you about the problem you reported.", mail.outbox[0].body)
        self.assertTrue(mail.outbox[0].subject.startswith("Message about P-"))
        self.assertEqual(self.to(), ["bob"])
        self.do(f"{P}{p.pk}/solve/", 200, text="New cable")
        self.assertIn("New cable", mail.outbox[0].body)
        self.assertIn("tab=mine&report=", mail.outbox[0].body)
        self.assertEqual(sorted(self.to()), ["bob", "uma"])
        self.assertEqual(Notification.objects.filter(user=self.uma).count(), 2)

    def test_turned_off_and_gone(self):
        from auth_api import user_prefs

        self.report(self.uma)
        self.to()
        self.assertTrue(user_prefs.get(self.uma, "notify_problems"))
        self.login(self.uma)
        r = self.client.put("/api/me/prefs/", {"notify_problems": False}, format="json")
        self.assertEqual(r.status_code, 200)
        p = self.the_problem()
        self.login(self.admin)
        self.do(f"{P}{p.pk}/take/", 200)
        self.assertEqual((self.to(), Notification.objects.filter(user=self.uma).count()), ([], 1))
        self.uma.profile.tenants.clear()
        self.uma.object_permissions.clear()
        self.do(f"{P}{p.pk}/solve/", 200)
        self.assertEqual(Notification.objects.filter(user=self.uma).count(), 1)

    def test_text_stays_text(self):
        self.dev.name = "srv\r\nBcc: all@example.com"
        self.dev.save()
        self.report(self.uma, text="<script>alert(1)</script>")
        p = self.the_problem()
        self.login(self.admin)
        self.do(f"{P}{p.pk}/ask/", 200, text="<b>really?</b>")
        self.assertEqual(len(mail.outbox), 2)
        for m in mail.outbox:
            self.assertNotIn("\n", m.subject)
            self.assertEqual((m.cc, m.bcc), ([], []))
            html = m.alternatives[0][0]
            self.assertNotIn("<script>alert", html)
            self.assertNotIn("<b>really", html)


class QueryTests(Base):
    def cost(self, url):
        self.get(url)
        with CaptureQueriesContext(connection) as q:
            self.get(url)
        return len(q)

    def test_dont_grow_with_rows(self):
        self.report(self.uma)
        ProblemRule.objects.update(visible="some")
        bob = self.user("bob", types=["device", "application", "problem"])
        self.report(bob, self.device("one"))
        self.report(bob, self.dev)
        lead = self.user("lead", types=["device", "problem"], actions=["view", "change"])
        urls = [f"{P}for/?object_type=device&object_id={self.dev.pk}",
                f"{P}open/?object_type=device", f"{P}open/?object_type=application"]
        self.login(bob)
        before = [self.cost(u) for u in urls]
        mine = self.cost(f"{P}mine/")
        self.login(lead)
        rows = self.cost(P)
        ProblemReport.objects.update(created_at=timezone.now() - dt.timedelta(hours=2))
        for n in range(12):
            dev = self.device(f"m{n}")
            self.report(bob, dev)
            self.report(bob, self.dev, other=True)
            ProblemReport.objects.update(created_at=timezone.now() - dt.timedelta(hours=2))
        self.login(bob)
        self.assertEqual(before, [self.cost(u) for u in urls])
        self.assertEqual(mine, self.cost(f"{P}mine/"))
        self.login(lead)
        self.assertEqual(rows, self.cost(P))
