"""A problem and the people on call: who gets a mail, when, and when it stops."""
from __future__ import annotations

import datetime as dt
import re
import threading
import uuid

from django.contrib.auth.models import User
from django.core import mail
from django.db import IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TransactionTestCase
from django.utils import timezone

from api.models import Contact, Device
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Notification, Organization, Tenant
from monitoring.models import Alert
from oncall import steps
from oncall.models import AlertDelivery, OnCallAlert, OnCallShift, OnCallTeam

from . import when
from .models import Problem, ProblemReport, ProblemRule
from .tests_base import MIN, Base, P

NEVER = {"0": [["00:00", "00:01"]]}
LINK = "/api/oncall/acknowledge/"


def closed_now() -> dict:
    """Hours that begin in a day or two."""
    day = (timezone.now().weekday() + 2) % 7
    return {str(day): [["08:00", "16:00"]]}


class StepTests(Base):
    def test_the_steps_without_a_mail_channel(self):
        self.report(self.uma, text="No answer")
        self.assertEqual(mail.outbox[0].subject, "Problem reported: srv1")
        body = mail.outbox[0].body
        for said in ("You are on call for Network.", "No answer", "South", "One person",
                     "If nobody takes it"):
            self.assertIn(said, body)
        self.assertEqual(self.to(), ["anna"])
        self.later(16)
        self.assertIn("Nobody took it yet. You are the second for Network.", mail.outbox[0].body)
        self.assertEqual(self.to(), ["bo"])
        self.later(32)
        self.assertEqual(self.to(), ["boss"])
        self.later(300)
        self.assertEqual(self.to(), [])
        self.login(self.admin)
        got = self.get(f"{P}{self.the_problem().pk}/")
        self.assertEqual([e["kind"] for e in got["events"]],
                         ["reported", "mailed", "mailed", "mailed"])

    def test_fifty_reports_are_one_problem_and_one_mail(self):
        for n in range(50):
            self.report(self.user(f"u{n}"))
        self.assertEqual(Problem.objects.count(), 1)
        self.assertEqual(self.to(), ["anna"])

    def test_everybody_for_the_first_time_asks_again(self):
        self.report(self.uma)
        self.report(self.user("a"), affected="several")
        self.assertEqual(self.to(), ["anna"])
        with_time = timezone.now() - dt.timedelta(minutes=5)
        AlertDelivery.objects.update(claimed_at=with_time, sent_at=with_time)
        self.report(self.user("b"), affected="everybody")
        self.assertEqual(self.to(), ["anna"])
        self.report(self.user("c"), affected="everybody")
        self.assertEqual(self.to(), [])

    def test_taken_stops_and_solved_tells_only_who_wasnt_told(self):
        self.report(self.uma)
        p = self.the_problem()
        self.login(self.admin)
        self.assertEqual(self.get(f"{P}{p.pk}/")["oncall"]["state"], "waiting")
        got = self.do(f"{P}{p.pk}/take/", 200)
        self.assertEqual((got["status"], got["taken_by"]["name"], got["oncall"]["state"]),
                         ("taken", "root", "acknowledged"))
        self.to()
        self.later(60)
        self.do(f"{P}{p.pk}/solve/", 200)
        self.assertEqual(self.to(), ["uma"])

    def test_solved_without_being_taken_reaches_who_was_asked(self):
        self.report(self.uma)
        self.to()
        AlertDelivery.objects.update(claimed_at=timezone.now() - dt.timedelta(minutes=5))
        self.login(self.admin)
        self.do(f"{P}{self.the_problem().pk}/solve/", 200, text="By itself")
        self.assertEqual(sorted(self.to()), ["anna", "uma"])

    def test_only_me_wakes_nobody_and_everybody_does(self):
        ProblemRule.objects.update(hours=closed_now())
        got = self.report(self.uma)
        self.assertNotEqual(got["looked_at"], "now")
        self.later(60)
        self.later(600)
        self.assertEqual(self.to(), [])
        p = self.the_problem()
        self.login(self.admin)
        self.assertEqual(self.get(f"{P}{p.pk}/")["oncall"]["state"], "waiting")
        steps.run(self.tenant.pk, p.looked_at + dt.timedelta(minutes=1))
        self.assertEqual(self.to(), ["anna"])

        other = self.device("two")
        self.login(self.uma)
        self.assertEqual(self.about(other)["looked_at"]["everybody"], "now")
        AlertDelivery.objects.update(claimed_at=timezone.now() - dt.timedelta(minutes=5))
        self.report(self.uma, other, affected="everybody")
        self.assertEqual(self.to(), ["anna"])

    def test_the_other_choices_for_the_night(self):
        hours = closed_now()
        for night, affected, asked in (("always", "me", True), ("never", "everybody", False),
                                       ("everybody", "several", False)):
            with self.subTest(night):
                self.rule.night, self.rule.hours = night, hours
                quiet = when.quiet_until(self.rule, self.net, affected, when.zone_of(self.net),
                                         timezone.now())
                self.assertEqual(quiet is None, asked)

    def test_joined_by_everybody_at_night_answers_now(self):
        ProblemRule.objects.update(hours=closed_now())
        self.report(self.uma)
        self.login(self.user("a"))
        url = f"{P}{self.the_problem().pk}/join/"
        self.assertEqual(self.do(url, affected="everybody")["looked_at"], "now")
        self.assertEqual(self.to(), ["anna"])

    def test_a_team_that_waits_for_its_hours_is_never_woken(self):
        """Not when everybody is affected, and not when the rule says always."""
        self.net.hours, self.net.outside_hours = closed_now(), "wait"
        self.net.save()
        begins = steps.Book([self.net], self.now).span(self.net, self.now).end
        for night in ("everybody", "always"):
            with self.subTest(night):
                Problem.objects.all().delete()
                mail.outbox.clear()
                ProblemRule.objects.update(night=night, hours={})
                self.login(self.uma)
                said = self.about(self.dev)["looked_at"]
                self.assertEqual({dt.datetime.fromisoformat(str(at)) for at in said.values()},
                                 {begins})
                # One person first, then everybody, by a report and by joining.
                answers = [self.report(self.uma)]
                p = self.the_problem()
                self.login(self.user(f"{night}-a"))
                answers.append(self.do(f"{P}{p.pk}/join/", affected="everybody"))
                answers.append(self.report(self.user(f"{night}-b"), affected="everybody"))
                for got in answers:
                    self.assertEqual(dt.datetime.fromisoformat(str(got["looked_at"])), begins)
                p.refresh_from_db()
                self.assertEqual((p.affected, p.looked_at), ("everybody", begins))
                self.assertIn("raised", p.events.values_list("kind", flat=True))
                self.later(60)
                self.later(600)
                steps.run(self.tenant.pk, begins - MIN)
                self.assertEqual(self.to(), [])
                steps.run(self.tenant.pk, begins + MIN)
                self.assertEqual(self.to(), ["anna"])

    def test_raised_while_taken_mails_nobody_at_night(self):
        self.net.hours, self.net.outside_hours = closed_now(), "wait"
        self.net.save()
        self.report(self.uma)
        self.login(self.admin)
        self.do(f"{P}{self.the_problem().pk}/take/", 200)
        self.to()
        self.report(self.user("a"), affected="everybody")
        self.later(60)
        self.assertEqual(self.to(), [])
        self.assertTrue(Notification.objects.filter(
            user=self.admin, kind="problem").exists())

    def test_a_step_doesnt_run_on_into_the_night(self):
        self.report(self.uma)
        self.assertEqual(self.to(), ["anna"])
        ProblemRule.objects.update(hours=closed_now())
        self.later(16)
        self.later(60)
        self.assertEqual(self.to(), [])
        row = OnCallAlert.objects.get()
        self.assertEqual((row.state, row.step, row.round), ("waiting", 0, 2))

    def test_handed_over(self):
        self.report(self.uma)
        self.to()
        p, web = self.the_problem(), self.team("Web", members=[self.bo], handover_mail=False)
        self.login(self.admin)
        self.do(f"{P}{p.pk}/hand-over/", 400, team_id=str(self.net.pk))
        self.do(f"{P}{p.pk}/hand-over/", 400, team_id=str(self.team("X", self.other).pk))
        empty = self.team("Empty", fallback=self.contact("Nobody", email=""))
        self.do(f"{P}{p.pk}/hand-over/", 400, team_id=str(empty.pk))
        got = self.do(f"{P}{p.pk}/hand-over/", 200, team_id=str(web.pk))
        self.assertEqual((got["team"]["name"], got["status"]), ("Web", "new"))
        self.assertEqual(self.to(), ["bo"])
        self.later(60)
        self.assertNotIn("anna", self.to())
        # A team with open problems can't go.
        with self.assertRaises(ProtectedError):
            web.delete()

    def test_the_link_of_the_mail_takes_it(self):
        self.report(self.uma, text="No answer")
        token = re.search(r"/acknowledge#([\w-]{43})", mail.outbox[0].body)[1]
        self.to()
        self.client.logout()
        got = self.post(f"{LINK}look/", 200, token=token)
        self.assertEqual(got["alerts"], [])
        said = got["problems"][0]
        self.assertEqual((said["object"], said["text"], said["state"], said["acknowledged_by"]),
                         ("srv1", "No answer", "open", ""))
        got = self.do(LINK, 200, token=token)
        self.assertEqual((got["problems"][0]["state"], got["problems"][0]["acknowledged_by"]),
                         ("acknowledged", "Anna"))
        p = self.the_problem()
        self.assertEqual((p.status, p.taken_by_contact, p.taken_by), ("taken", self.anna, None))
        self.assertEqual(self.to(), ["uma"])
        self.do(LINK, 200, token=token)
        self.assertEqual(self.to(), [])
        entry = ChangeLogEntry.objects.filter(object_type="problems.problem", action="update",
                                              cause__contains="Anna").first()
        self.assertIsNotNone(entry)

    def test_an_alert_and_a_problem_for_one_person_are_one_mail(self):
        from monitoring.models import NotificationChannel

        c = NotificationChannel.objects.create(tenant=self.tenant, name="N", kind="email", config={})
        c.oncall_teams.add(self.net)
        self.report(self.uma, text="No answer")
        self.to()
        AlertDelivery.objects.all().delete()
        OnCallAlert.objects.update(step=0, next_at=timezone.now())
        a = Alert.objects.create(
            tenant=self.tenant, kind="http", severity="critical", check_status="down",
            dedup_key="k", opened_at=self.now, target_ip=self.ip("10.0.0.1"))
        with self.captureOnCommitCallbacks(execute=True):
            steps.begin(self.tenant.pk, [a])
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("No answer", mail.outbox[0].body)
        self.assertIn("10.0.0.1", mail.outbox[0].body)

    def test_exactly_one_subject(self):
        self.report(self.uma)
        with self.assertRaises(IntegrityError), transaction.atomic():
            OnCallAlert.objects.create(tenant=self.tenant, team=self.net)
        a = Alert.objects.create(tenant=self.tenant, dedup_key="k", opened_at=self.now,
                                 severity="critical", check_status="down", target_ip=self.ip("10.0.0.1"))
        for model in (OnCallAlert, AlertDelivery):
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.update(alert=a)

    def test_deliveries_only_for_who_may_see_the_problem(self):
        self.report(self.uma)
        url = "/api/oncall/deliveries/"
        self.login(self.admin)
        got = self.get(f"{url}?problem={self.the_problem().pk}")["results"][0]
        self.assertEqual((got["problem"]["object"], got["alert"]), ("srv1", None))
        self.login(self.user("t", types=["oncallteam", "device"]))
        self.assertEqual(self.get(url)["count"], 0)


class WorkTests(Base):
    """What the people of the team do, and who may."""

    def setUp(self):
        super().setUp()
        self.report(self.uma)
        self.p = self.the_problem()
        self.url = f"{P}{self.p.pk}/"
        self.lead = self.person("lead")  # no right at all, but on the team
        self.lead.email = "bo@example.com"
        self.lead.save()
        self.bo.user = self.lead
        self.bo.save()
        self.to()

    def test_the_people_of_the_team_need_no_right(self):
        self.login(self.lead)
        self.assertEqual(self.get(P)["count"], 1)
        got = self.get(self.url)
        self.assertEqual((got["reported"][0]["text"], got["facts"]), ("It is broken", {}))
        self.assertTrue(got["can"]["take"])
        self.do(f"{self.url}take/", 200)
        acc = self.get(f"{P}access/")
        self.assertEqual((acc["problems"], acc["rules"], acc["settings"], acc["teams"][0]["name"]),
                         (True, False, False, "Network"))
        # Another team's stay away.
        web = self.team("Web", fallback=self.anna)
        self.a_rule("Web", picks=[self.device("w")], team=web, position=0)
        self.report(self.uma, Device.objects.get(name="w"))
        self.login(self.lead)
        self.assertEqual(self.get(P)["count"], 1)

    def test_the_right_on_problems(self):
        self.login(self.uma)
        self.get(self.url, 404)
        self.do(f"{self.url}take/", 404)
        reader = self.user("reader", types=["device", "problem"])
        self.login(reader)
        got = self.get(self.url)
        self.assertFalse(any(got["can"].values()))
        self.do(f"{self.url}take/", 404)
        # The right on problems needs the object as well.
        self.login(self.user("blind", types=["problem"]))
        self.get(self.url, 404)
        far = self.user("far", types=["device", "problem"], sites=[self.north])
        self.login(far)
        self.assertEqual(self.get(P)["count"], 0)
        self.login(self.admin, self.other)
        self.get(self.url, 404)

    def test_filters(self):
        self.login(self.admin)
        code = self.p.code
        for query, n in (("status=open", 1), ("status=new,solved", 1), ("status=solved", 0),
                         (f"team={self.net.pk}", 1), (f"team={uuid.uuid4()}", 0),
                         ("object_type=device", 1), ("object_type=site", 0),
                         (f"site={self.south.pk}", 1), ("affected=me", 1), ("mine=1", 0),
                         ("taken_by=me", 0), ("search=broken", 1), (f"search={code}", 1),
                         ("search=nothing", 0), ("ordering=-number", 1)):
            with self.subTest(query):
                self.assertEqual(self.get(f"{P}?{query}")["count"], n)
        for bad in ("status=x", "team=x", "object_type=x", "taken_by=x"):
            self.get(f"{P}?{bad}", 400)
        self.report(self.user("bob"))
        joined = ProblemReport.objects.latest("number")
        self.login(self.admin)
        self.assertEqual(self.get(f"{P}?search={joined.code}")["results"][0]["number"], code)

    def test_open_first(self):
        self.login(self.lead)
        self.do(f"{self.url}solve/", 200)
        self.report(self.uma, self.device("old"))
        self.login(self.lead)
        Problem.objects.filter(status="new").update(
            created_at=timezone.now() - dt.timedelta(days=9))
        self.assertEqual([r["object"]["name"] for r in self.get(P)["results"]], ["old", "srv1"])

    def test_the_talk(self):
        self.login(self.lead)
        self.do(f"{self.url}note/", 200, text="Smells like fire")
        self.do(f"{self.url}message/", 200, text="We are on it")
        got = self.do(f"{self.url}ask/", 200, text="Since when?")
        self.assertEqual([(e["kind"], e["team_only"]) for e in got["events"]],
                         [("reported", False), ("mailed", True), ("note", True),
                          ("taken", False), ("message", False), ("asked", False)])
        # Whoever writes to the reporters works on it: nobody else is asked.
        self.assertEqual((got["status"], got["taken_by"]["name"]), ("taken", "lead"))
        self.login(self.uma)
        row = self.get(f"{P}mine/")["results"][0]
        self.assertEqual((row["public_message"], row["waiting"], row["talk"][0]["name"]),
                         ("We are on it", True, "Network"))
        self.assertNotIn("fire", str(row))
        known = self.about(self.dev)["problems"][0]
        self.assertEqual((known["report_id"], known["waiting"]), (row["id"], True))
        row = self.do(f"{P}mine/{row['id']}/reply/", 200, text="Monday")
        self.assertEqual(([t["from"] for t in row["talk"]], row["waiting"]), (["team", "me"], False))
        self.assertFalse(self.about(self.dev)["problems"][0]["waiting"])
        self.assertTrue(Notification.objects.filter(user=self.lead, title__startswith="Message on")
                        .exists())
        self.login(self.lead)
        got = self.do(f"{self.url}message/", 200, text="")
        self.assertEqual(got["public_message"], "")
        self.do(f"{self.url}note/", 400, text=" ")

    def test_nobody_elses_report(self):
        mine = ProblemReport.objects.get()
        self.login(self.lead)
        for does in ("reply", "works", "reopen"):
            self.do(f"{P}mine/{mine.pk}/{does}/", 404, text="x")

    def test_solve_and_reopen(self):
        self.login(self.lead)
        got = self.do(f"{self.url}solve/", 200, **{"as": "not_a_problem", "text": "Planned"})
        self.assertEqual((got["status"], got["solved_text"]), ("not_a_problem", "Planned"))
        self.do(f"{self.url}take/", 400)
        self.assertTrue(got["can"]["reopen"])
        self.to()
        AlertDelivery.objects.update(claimed_at=timezone.now() - dt.timedelta(minutes=5))
        got = self.do(f"{self.url}reopen/", 200)
        self.assertEqual((got["status"], got["taken_by"], got["solved_at"]), ("new", None, None))
        self.assertEqual(self.to(), ["anna"])

    def test_the_reporter_reopens_within_a_week(self):
        self.login(self.lead)
        self.do(f"{self.url}solve/", 200)
        self.login(self.uma)
        row = self.get(f"{P}mine/")["results"][0]
        self.assertTrue(row["can"]["reopen"])
        Problem.objects.update(solved_at=timezone.now() - dt.timedelta(days=8))
        self.do(f"{P}mine/{row['id']}/reopen/", 400)
        Problem.objects.update(solved_at=timezone.now() - dt.timedelta(days=6))
        self.assertEqual(self.do(f"{P}mine/{row['id']}/reopen/", 200)["status"], "new")

    def test_merge(self):
        two = self.device("two")
        self.report(self.user("bob"), two, affected="several")
        q = Problem.objects.get(object_name="two")
        self.login(self.lead)
        self.do(f"{P}{q.pk}/merge/", 400, into=str(q.pk))
        got = self.do(f"{P}{q.pk}/merge/", 200, into=str(self.p.pk))
        self.assertEqual((got["id"], got["reports"], got["affected"]),
                         (str(self.p.pk), 2, "several"))
        old = self.get(f"{P}{q.pk}/")
        self.assertEqual((old["status"], old["merged_into"]["number"]), ("duplicate", self.p.code))
        # Both objects say that they have a problem.
        self.assertEqual(len(self.get(f"{P}open/?object_type=device")["ids"]), 0)
        self.login(self.uma)
        self.assertEqual(len(self.get(f"{P}open/?object_type=device")["ids"]), 2)
        self.assertEqual(self.about(two)["problems"][0]["number"], self.p.code)

    def test_facts_only_with_the_right(self):
        ip = self.ip("10.0.0.9", assigned_device=self.dev)
        self.dev.primary_ip, self.dev.serial_number = ip, "SN1"
        self.dev.save()
        self.login(self.admin)
        facts = self.get(self.url)["facts"]
        self.assertLessEqual({"address", "type", "serial", "site", "alerts", "changes",
                              "maintenance", "support"}, set(facts))
        self.assertEqual((facts["address"], facts["type"], facts["serial"]),
                         ("10.0.0.9", "Dell R650", "SN1"))
        self.login(self.user("some", types=["device", "problem"]))
        facts = self.get(self.url)["facts"]
        self.assertEqual({"address", "alerts", "support", "maintenance", "site"} & set(facts),
                         set())

    def test_the_object_is_deleted(self):
        self.dev.delete()
        self.login(self.lead)
        got = self.get(self.url)
        self.assertEqual((got["object"]["name"], got["object"]["id"]), ("srv1", None))
        self.do(f"{self.url}solve/", 200)

    def test_the_tenant_can_be_deleted(self):
        from core.tenant_delete import force_delete_tenant

        force_delete_tenant(self.tenant)
        self.assertEqual((Problem.objects.count(), ProblemRule.objects.count(),
                          OnCallAlert.objects.count()), (0, 0, 0))

    def test_not_in_an_export(self):
        from api.io import io_types

        self.assertNotIn("problem", {t["slug"] for t in io_types()})
        self.assertFalse(next(
            t for t in io_types() if t["slug"] == "problemrule")["importable"])

    def test_closed_ones_are_deleted_after_the_months(self):
        from django.core.management import call_command

        self.login(self.admin)
        self.do(f"{self.url}solve/", 200)
        Problem.objects.update(solved_at=timezone.now() - dt.timedelta(days=100))
        call_command("prune_problems", verbosity=0)
        self.assertEqual(Problem.objects.count(), 1)
        self.patch(f"{P}settings/", keep_closed_months=4)
        call_command("prune_problems", verbosity=0)
        self.assertEqual(Problem.objects.count(), 1)
        self.patch(f"{P}settings/", keep_closed_months=3)
        call_command("prune_problems", verbosity=0)
        self.assertEqual((Problem.objects.count(), ProblemReport.objects.count()), (0, 0))


class RaceTests(TransactionTestCase):
    """Two people at the same moment, with real transactions."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def test_one_problem(self):
        dep = DeploymentSettings.load()
        dep.email_enabled, dep.public_base_url = True, "https://d.example"
        dep.save()
        now = timezone.now()
        t = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        anna = Contact.objects.create(tenant=t, name="anna", email="anna@example.com")
        net = OnCallTeam.objects.create(tenant=t, name="Net", fallback=anna, handover_mail=False)
        OnCallShift.objects.create(tenant=t, team=net, contact=anna,
                                   start=now - dt.timedelta(days=1), end=now + dt.timedelta(days=9))
        ProblemRule.objects.create(tenant=t, name="All", team=net, object_types=["device"], hours={})
        dev = Device.objects.create(tenant=t, name="srv1")
        right = ObjectPermission.objects.create(
            name="d", object_types=["device"], actions=["view"])
        clients = []
        for n in range(6):
            u = User.objects.create_user(f"u{n}", password="x")
            UserProfile.objects.create(user=u, role="custom").tenants.add(t)
            right.users.add(u)
            c = self.client_class()
            c.force_login(u)
            s = c.session
            s["current_tenant_id"] = str(t.pk)
            s.save()
            clients.append(c)
        barrier, got = threading.Barrier(len(clients)), []

        def go(c):
            try:
                barrier.wait()
                r = c.post(f"{P}reports/", {
                    "object_type": "device", "object_id": str(dev.pk), "text": "x",
                    "affected": "everybody"}, content_type="application/json")
                got.append((r.status_code, r.json().get("joined")))
            finally:
                connection.close()

        threads = [threading.Thread(target=go, args=(c,)) for c in clients]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(sorted(got), [(201, False)] + [(201, True)] * 5)
        self.assertEqual((Problem.objects.count(), ProblemReport.objects.count()), (1, 6))
        self.assertEqual([m.to for m in mail.outbox], [["anna@example.com"]])
        self.assertEqual(len(set(ProblemReport.objects.values_list("number", flat=True))), 6)
