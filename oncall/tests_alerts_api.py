"""What the API says about alerts and on-call: rights, tenants, sites, queries."""
from __future__ import annotations

import datetime as dt
import smtplib
import uuid
from unittest import mock

from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import Contact, DeviceRole, Site
from audit.models import ChangeLogEntry
from core.models import DeploymentSettings, Tag, TenantSettings
from monitoring.alerts import set_acknowledged
from monitoring.models import NotificationChannel

from .models import AlertDelivery, OnCallTeam
from .tests_api import T
from .tests_steps import MIN, NIGHT, Alerts

D = "/api/oncall/deliveries/"
L = "/api/oncall/alerts/"
C = "/api/monitoring/channels/"
ALERTS = "/api/monitoring/alerts/"


class ReadTests(Alerts):
    def test_deliveries(self):
        a = self.alert()
        self.begin(a)
        self.later(16)
        got = self.get(D)
        self.assertEqual(got["count"], 2)
        second, first = got["results"]
        self.assertEqual((first["step"], first["reason"], first["status"], first["address"]),
                         (1, "on_call", "sent", "anna@example.com"))
        self.assertEqual(second["contact"],
                         {"id": str(self.bo.pk), "name": "Bo", "avatar": None})
        self.assertEqual(first["alert"], {
            "id": str(a.pk), "title": "HTTPS is down", "severity": "critical",
            "status": "firing", "target": a.target_ip.ip_address})
        self.assertNotIn("link_hash", first)
        self.assertEqual(self.get(f"{D}?alert={uuid.uuid4()}")["count"], 0)
        self.assertEqual(self.get(f"{D}?alert={a.pk}&team={self.net.pk}")["count"], 2)
        self.get(f"{D}?alert=x", 400)

    def test_queued_reads_as_sending(self):
        with mock.patch("core.email.send_mail", side_effect=ConnectionRefusedError("no")):
            self.begin(self.alert())
        row = self.get(D)["results"][0]
        self.assertEqual((row["status"], row["sent_at"]), ("sending", None))
        self.assertTrue(row["error"])

    def test_rights_tenants_and_sites(self):
        north = Site.objects.create(tenant=self.tenant, name="North")
        mine = self.alert(target_ip=self.ip(site=self.site))
        self.begin(mine, self.alert(target_ip=self.ip(site=north)))
        self.login(self.person("none"))
        self.get(D, 403)
        self.get(L, 403)
        self.login(self.person("teams", (["oncallteam"], ["view"], [])))
        self.assertEqual((self.get(D)["count"], self.get(L)["count"]), (0, 0))
        self.login(self.person("south", (["oncallteam"], ["view"], []),
                               (["ipaddress"], ["view"], [self.site])))
        self.assertEqual([r["alert"]["id"] for r in self.get(D)["results"]], [str(mine.pk)])
        self.assertEqual([r["id"] for r in self.get(L)["results"]], [str(mine.pk)])
        # The team isn't theirs: the alert says nothing of it.
        self.login(self.person("ips", (["ipaddress"], ["view"], [])))
        self.assertEqual({r["oncall"] for r in self.get(ALERTS)["results"]}, {None})
        self.login(self.admin, self.other)
        self.assertEqual((self.get(D)["count"], self.get(L)["count"]), (0, 0))
        self.assertEqual(self.get(f"{D}?alert={mine.pk}&team={self.net.pk}")["count"], 0)

    def test_alerts(self):
        a, b, c = self.alert(), self.alert(), self.alert()
        self.alert()  # had no steps
        self.begin(a, b, c)
        self.later(16)
        with mock.patch("django.utils.timezone.now", return_value=self.now + 20 * MIN):
            set_acknowledged(b, True, contact=self.bo)
        self.resolve(c)
        rows = {r["id"]: r for r in self.get(L)["results"]}
        self.assertEqual(len(rows), 3)
        got = rows[str(b.pk)]
        self.assertEqual((got["state"], got["acknowledged_by"], got["minutes_to_ack"],
                          got["steps"], got["last_contact"]["name"], got["teams"][0]["name"]),
                         ("acknowledged", "Bo", 20, 2, "Bo", "Network"))
        self.assertEqual(got["oncall"]["state"], "acknowledged")
        self.assertIsNone(rows[str(c.pk)]["oncall"])
        for state, want in (("open", a), ("acknowledged", b), ("resolved", c)):
            self.assertEqual([r["id"] for r in self.get(f"{L}?state={state}")["results"]],
                             [str(want.pk)])
        self.get(f"{L}?state=closed", 400)
        self.assertEqual(self.get(f"{L}?team={uuid.uuid4()}")["count"], 0)

    def test_the_alert_says_who_is_next(self):
        a = self.alert()
        self.begin(a)
        got = self.get(ALERTS)["results"][0]
        self.assertEqual((got["oncall"]["state"], got["oncall"]["next_contact"]["name"]),
                         ("waiting", "Bo"))
        self.assertIsNone(got["acknowledged_by_contact"])
        set_acknowledged(a, True, contact=self.anna)
        got = self.get(ALERTS)["results"][0]
        self.assertEqual((got["acknowledged"], got["acknowledged_by_name"],
                          got["acknowledged_by_contact"]),
                         (True, "Anna", {"id": str(self.anna.pk), "name": "Anna"}))
        self.assertEqual(got["oncall"], {
            "state": "acknowledged", "next_at": None, "next_contact": None})
        r = self.client.post(f"{ALERTS}{a.pk}/ack/?action=unack", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["acknowledged"], r.json()["acknowledged_by_contact"]),
                         (False, None))

    def test_the_queries_do_not_grow(self):
        self.begin(*[self.alert() for _ in range(3)])
        counts = []
        for more in (0, 25):
            self.begin(*[self.alert() for _ in range(more)])
            line = []
            for url in (D, L, ALERTS):
                self.get(url)
                with CaptureQueriesContext(connection) as q:
                    self.get(url)
                line.append(len(q))
            counts.append(line)
        self.assertEqual(counts[0], counts[1])


class TestMailTests(Alerts):
    def url(self, team=None):
        return f"{T}{(team or self.net).pk}/test/"

    def test_it_goes_to_the_person_on_call(self):
        got = self.post(self.url(), 200)
        self.assertEqual(got, {
            "contact": {"id": str(self.anna.pk), "name": "Anna"}, "address": "anna@example.com",
            "status": "sent", "error": "", "reason": "on_call", "reasons": []})
        self.assertIn("nothing is down", mail.outbox[0].body)
        self.post(self.url(), 429)
        self.assertEqual(self.to(), ["anna"])
        AlertDelivery.objects.update(created_at=self.now - 2 * MIN)
        self.post(self.url(), 200)
        # A test keeps no real mail back.
        self.begin(self.alert())
        self.assertEqual(self.to(), ["anna", "anna"])

    def test_nobody_or_no_mail(self):
        self.net.shifts.all().delete()
        self.net.rotations.all().delete()
        got = self.post(self.url(), 200)
        self.assertEqual((got["contact"]["name"], got["reason"]), ("Boss", "gap"))
        AlertDelivery.objects.all().delete()
        self.net.hours = NIGHT
        self.net.save()
        got = self.post(self.url(), 200)
        self.assertEqual((got["contact"], got["status"]), (None, "skipped"))
        AlertDelivery.objects.all().delete()
        self.net.hours = {}
        self.net.save()
        DeploymentSettings.objects.update(email_enabled=False)
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        self.assertEqual(self.post(self.url(), 200)["status"], "failed")

    def test_the_error(self):
        no = smtplib.SMTPRecipientsRefused({"a": (550, b"no such user")})
        with mock.patch("core.email.send_mail", side_effect=no):
            got = self.post(self.url(), 200)
        self.assertEqual(got["status"], "failed")
        self.assertIn("no such user", got["error"])

    def test_rights(self):
        self.login(self.person("viewer", (["oncallteam"], ["view"], [])))
        self.post(self.url(), 403)
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        own = self.team("South", owning_site=self.site, members=[self.anna])
        self.login(self.person("south", (["oncallteam"], ["view", "change"], [self.site])))
        self.post(self.url(), 404)
        self.post(self.url(own), 200)
        theirs = self.team("Theirs", tenant=self.other)
        self.login(self.admin)
        self.post(self.url(theirs), 404)

    def test_ready(self):
        now = "/api/oncall/current/"
        got = self.get(now)
        self.assertEqual((got["mail_ready"], got["mail_problem"]), (True, ""))
        self.channel.oncall_teams.clear()
        got = self.get(now)
        self.assertEqual((got["mail_ready"], got["mail_problem"]), (False, "no_channel"))
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        self.assertEqual(self.get(now)["mail_problem"], "no_server")
        OnCallTeam.objects.all().delete()
        got = self.get(now)
        self.assertEqual((got["mail_ready"], got["mail_problem"]), (False, ""))

    def problems(self):
        return [(p["code"], [t["name"] for t in p["teams"]])
                for p in self.get("/api/oncall/current/")["mail_problems"]]

    def test_a_team_without_a_channel_is_named(self):
        self.assertEqual(self.problems(), [])
        plant = self.team("Plant", members=[self.bo])
        self.assertEqual(self.problems(), [("no_channel", ["Plant"])])
        # Another kind of channel tells it too.
        chat = NotificationChannel.objects.create(tenant=self.tenant, name="Chat", kind="teams")
        chat.oncall_teams.set([plant])
        self.assertEqual(self.problems(), [])
        NotificationChannel.objects.filter(pk=chat.pk).update(enabled=False)
        self.assertEqual(self.problems(), [("no_channel", ["Plant"])])

    def test_a_mail_server_that_does_not_answer(self):
        with mock.patch("core.email.send_mail", side_effect=ConnectionRefusedError("no")):
            self.begin(self.alert())
            self.assertEqual(self.problems(), [])
            AlertDelivery.objects.update(created_at=self.now - 6 * MIN)
            self.assertEqual(self.problems(), [("server_failing", [])])
        AlertDelivery.objects.update(status="sent", error="")
        self.assertEqual(self.problems(), [])

    def test_without_the_address_of_danbyte(self):
        dep = DeploymentSettings.load()
        dep.public_base_url = ""
        dep.save()
        self.assertEqual(self.problems(), [("no_address", [])])
        self.post(self.url(), 200)
        self.assertIn("has no button Acknowledge until it is", mail.outbox[0].body)
        self.assertNotIn("has the button", mail.outbox[0].body)

    def test_a_fallback_without_an_address(self):
        Contact.objects.filter(pk=self.boss.pk).update(email="")
        self.assertEqual(self.problems(), [("no_fallback", ["Network"])])
        self.net.rotations.all().delete()
        self.net.shifts.all().delete()
        [gap] = self.get("/api/oncall/gaps/")
        self.assertEqual((gap["reason"], gap["fallback_reason"]), ("nobody", "no_email"))

    def test_handover_mail(self):
        self.assertIs(self.get(f"{T}{self.net.pk}/")["handover_mail"], False)
        self.assertIs(self.patch(f"{T}{self.net.pk}/", handover_mail=True)["handover_mail"], True)
        got = self.post(T, name="New", fallback_id=str(self.boss.pk))
        self.assertIs(got["handover_mail"], True)


class ChannelTests(Alerts):
    def test_write_and_read(self):
        role = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        tag = Tag.objects.create(tenant=self.tenant, name="vip", slug="vip")
        got = self.post(C, name="On call", kind="email", config={},
                        oncall_team_ids=[str(self.net.pk)], site_ids=[str(self.site.pk)],
                        role_ids=[str(role.pk)], tag_ids=[str(tag.pk)])
        self.assertEqual([t["name"] for t in got["oncall_teams"]], ["Network"])
        self.assertEqual(got["sites"], [{"id": str(self.site.pk), "name": "South"}])
        self.assertEqual((got["roles"][0]["name"], got["tags"][0]["name"]), ("Core", "vip"))
        self.assertNotIn("site_ids", got)
        url = f"{C}{got['id']}/"
        ChangeLogEntry.objects.all().delete()
        got = self.patch(url, site_ids=[], config={"recipients": ["a@example.com"]})
        self.assertEqual((got["sites"], len(got["roles"])), ([], 1))
        self.assertIn({"sites": {"old": "South", "new": None}},
                      [e.changes for e in ChangeLogEntry.objects.all()])

    def test_what_is_refused(self):
        r = self.post(C, 400, name="x", kind="email", config={})
        self.assertIn("on-call team", str(r["config"]))
        r = self.post(C, 400, name="x", kind="slack", config={"url": "https://x.example/"},
                      oncall_team_ids=[str(self.net.pk)])
        self.assertIn("oncall_team_ids", r)
        self.patch(f"{C}{self.channel.pk}/", 400, kind="slack",
                   config={"url": "https://x.example/"})
        self.patch(f"{C}{self.channel.pk}/", 400, oncall_team_ids=[])

    def test_ids_of_another_tenant(self):
        theirs = self.team("Theirs", tenant=self.other)
        site = Site.objects.create(tenant=self.other, name="S")
        role = DeviceRole.objects.create(tenant=self.other, name="R", slug="r")
        tag = Tag.objects.create(tenant=self.other, name="t", slug="t")
        for field, obj in (("oncall_team_ids", theirs), ("site_ids", site), ("role_ids", role),
                           ("tag_ids", tag)):
            for url, call in ((f"{C}{self.channel.pk}/", self.patch),):
                self.assertIn(field, call(url, 400, **{field: [str(obj.pk)]}))
            r = self.post(C, 400, name="x", kind="email", config={"recipients": ["a@example.com"]},
                          **{field: [str(obj.pk)]})
            self.assertIn(field, r)

    def test_a_team_the_caller_may_not_view(self):
        hidden = self.team("Hidden")
        rights = (["notificationchannel"], ["view", "add", "change"], [])
        self.login(self.person("chan", rights))
        url = f"{C}{self.channel.pk}/"
        self.assertIn("oncall_team_ids",
                      self.patch(url, 400, oncall_team_ids=[str(hidden.pk)]))
        # What is on it already may be sent back.
        self.patch(url, oncall_team_ids=[str(self.net.pk)])

    def test_the_list_takes_the_same_queries(self):
        counts = []
        for n in (0, 5):
            for i in range(n):
                self.mail_channel(f"c{i}", self.net).match_sites.set([self.site])
            self.get(C)
            with CaptureQueriesContext(connection) as q:
                self.get(C)
            counts.append(len(q))
        self.assertEqual(counts[0], counts[1])
        self.assertEqual(NotificationChannel.objects.count(), 6)


class HiddenPeopleTests(Alerts):
    def test_another_user(self):
        north = Site.objects.create(tenant=self.tenant, name="North")
        user = self.person("anna", (["*"], ["view"], [north]))
        Contact.objects.filter(pk=self.anna.pk).update(user=user)
        self.anna.refresh_from_db()
        a = self.alert(target_ip=self.ip(site=self.site))
        self.begin(a)
        set_acknowledged(a, True, contact=self.anna)
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "people_visibility": "site"})
        self.login(self.person("sam", (["ipaddress", "oncallteam"], ["view"], [self.site])))
        got = self.get(ALERTS)["results"][0]
        self.assertEqual((got["acknowledged_by_contact"], got["acknowledged_by_name"]),
                         ({"id": None, "name": "Another user"}, "Another user"))


class TimeTests(Alerts):
    def test_created_at_is_always_set(self):
        self.begin(self.alert())
        row = self.get(D)["results"][0]
        self.assertLess(abs(dt.datetime.fromisoformat(row["created_at"]) - self.now), 5 * MIN)
