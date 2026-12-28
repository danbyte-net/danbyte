"""A test mail to one person of a team, and why alerts would not reach them."""
from __future__ import annotations

import datetime as dt
import uuid

from django.contrib.auth.models import User
from django.core import mail
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from api.models import Contact, Site
from core.models import DeploymentSettings, TenantSettings

from .models import AlertDelivery, OnCallAbsence, OnCallMember
from .tests_api import T
from .tests_steps import MIN, NIGHT, Alerts

HOUR = dt.timedelta(hours=1)


class ReachTests(Alerts):
    """Anna is on call, Bo is in the rotation and Boss is the fallback."""

    def url(self, team=None):
        return f"{T}{(team or self.net).pk}/test/"

    def send(self, contact, want=200):
        return self.post(self.url(), want, contact_id=str(contact.pk))

    def reasons(self, contact, everything=False):
        """``[(code, blocks)]``, as the list says it and as a test answers."""
        row = next(p for p in self.get(self.url())["people"] if p["id"] == str(contact.pk))
        AlertDelivery.objects.all().delete()
        self.assertEqual(self.send(contact)["reasons"], row["reasons"])
        return row["reasons"] if everything else [
            (r["code"], r["blocks"]) for r in row["reasons"]]

    def change(self, contact, **kw):
        Contact.objects.filter(pk=contact.pk).update(**kw)

    def test_it_goes_to_the_one_who_was_picked(self):
        got = self.send(self.bo)
        self.assertEqual((got["contact"]["name"], got["address"], got["status"], got["error"]),
                         ("Bo", "bo@example.com", "sent", ""))
        self.assertEqual([m.to for m in mail.outbox], [["bo@example.com"]])
        self.assertEqual(self.rows(), [("Bo", "test", "sent")])
        got = self.get(f"/api/oncall/deliveries/?team={self.net.pk}")["results"][0]
        self.assertEqual((got["reason"], got["contact"]["name"]), ("test", "Bo"))

    def test_the_mail_looks_like_an_alert_and_says_it_is_a_test(self):
        self.admin.first_name, self.admin.last_name = "Rita", "Root"
        self.admin.save()
        self.send(self.bo)
        test = mail.outbox[0]
        self.assertTrue(test.subject.startswith("Test: "))
        self.assertIn("This is a test: nothing is down.", test.body)
        self.assertIn("Sent by Rita Root.", test.body)
        self.assertIn("only an example", test.body)
        self.begin(self.alert())
        real = mail.outbox[1]
        for line in ("Target:", "Check:", "Severity: critical", "Status: down", "Since:"):
            self.assertIn(line, test.body)
            self.assertIn(line, real.body)
        # Nothing to press that would do something.
        self.assertNotIn("/acknowledge", test.body)
        self.assertIn("/acknowledge#", real.body)

    def test_who_can_be_picked(self):
        carla, dave, eve = (self.contact(n) for n in ("Carla", "Dave", "Eve"))
        OnCallMember.objects.filter(contact=self.bo).update(standby=carla)
        self.shift(self.net, dave)
        self.assertEqual([(p["name"], p["role"]) for p in self.get(self.url())["people"]],
                         [("Anna", "first"), ("Bo", ""), ("Boss", "fallback"), ("Carla", ""),
                          ("Dave", "")])
        # Not of the team, of another tenant, or nobody: the same answer.
        said = [self.post(self.url(), 400, contact_id=str(pk))
                for pk in (eve.pk, self.foreign.pk, uuid.uuid4())]
        self.assertEqual(said, [{"contact_id": "Choose somebody of this team."}] * 3)
        self.post(self.url(), 400, contact_id="x")
        self.assertEqual((mail.outbox, self.rows()), ([], []))

    def test_on_call_now_has_nothing_in_the_way(self):
        self.assertEqual(self.reasons(self.anna), [])

    def test_not_on_call_now_is_only_for_information(self):
        self.net.shifts.all().delete()
        now = self.get(f"{T}{self.net.pk}/")["now"]
        on, then = ((self.anna, self.bo) if now["contact"]["name"] == "Anna"
                    else (self.bo, self.anna))
        self.assertEqual(self.reasons(on), [])
        got = self.reasons(then, everything=True)
        self.assertEqual([(r["code"], r["blocks"]) for r in got], [("not_now", False)])
        self.assertEqual(dt.datetime.fromisoformat(got[0]["until"]),
                         dt.datetime.fromisoformat(now["next"]["start"]))
        # The fallback has no turn.
        self.assertEqual(self.reasons(self.boss, everything=True),
                         [{"code": "not_now", "blocks": False, "until": None}])

    def test_no_address_and_an_account_that_is_off(self):
        self.change(self.bo, email="")
        self.assertEqual(self.reasons(self.bo), [("no_email", True), ("not_now", False)])
        AlertDelivery.objects.all().delete()
        got = self.send(self.bo)
        self.assertEqual((got["status"], got["error"]), ("skipped", "No email address."))
        user = User.objects.create_user("anna", password="x", is_active=False)
        self.change(self.anna, user=user)
        self.assertEqual(self.reasons(self.anna), [("account_off", True)])
        self.assertEqual(mail.outbox, [])

    def test_no_channel_blocks_alerts_but_not_the_test(self):
        self.channel.enabled = False
        self.channel.save()
        self.assertEqual(self.reasons(self.anna), [("no_channel", True)])
        self.assertEqual(self.to(), ["anna"])

    def test_mail_that_is_not_set_up(self):
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        self.assertEqual(self.reasons(self.anna), [("no_server", True)])
        AlertDelivery.objects.all().delete()
        got = self.send(self.anna)
        self.assertEqual((got["status"], got["error"]), ("failed", "Email is turned off."))
        self.assertEqual(mail.outbox, [])

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend")
    def test_a_mail_that_is_only_printed_is_not_sent(self):
        self.assertEqual(self.get("/api/oncall/current/")["mail_problem"], "no_server")
        got = self.send(self.anna)
        self.assertEqual([r["code"] for r in got["reasons"]], ["no_server"])
        self.assertEqual((got["status"], got["error"]), ("failed", "There is no mail server."))
        AlertDelivery.objects.all().delete()
        self.begin(self.alert())
        self.assertFalse(AlertDelivery.objects.exists())
        dep = DeploymentSettings.load()
        dep.smtp_host = "mail.example"
        dep.save()
        self.assertEqual(self.reasons(self.anna), [])

    def test_outside_the_hours(self):
        self.net.hours = NIGHT
        self.net.save()
        self.assertEqual(self.reasons(self.anna), [("off_hours", False)])
        self.assertEqual(self.to(), ["anna"])
        self.net.outside_hours = "fallback"
        self.net.save()
        self.assertEqual(self.reasons(self.boss), [])

    def test_time_away_only_for_who_may_see_it(self):
        away = OnCallAbsence.objects.create(tenant=self.tenant, contact=self.bo,
                                            start=self.now - HOUR, end=self.now + HOUR)
        got = self.reasons(self.bo, everything=True)
        self.assertEqual([r["code"] for r in got], ["away"])
        self.assertEqual(dt.datetime.fromisoformat(got[0]["until"]), away.end)
        self.login(self.person("lead", (["oncallteam"], ["view", "change"], [])))
        self.assertEqual(self.reasons(self.bo), [("not_now", False)])

    def test_the_personal_mail_settings_change_nothing(self):
        user = User.objects.create_user("anna", password="x")
        self.change(self.anna, user=user)
        self.login(user)
        r = self.client.put("/api/me/prefs/", {"notify_problems": False}, format="json")
        self.assertEqual(r.status_code, 200)
        self.login(self.admin)
        self.assertEqual(self.reasons(self.anna), [])
        self.assertEqual(len(mail.outbox), 1)

    def test_only_who_may_change_the_team(self):
        self.login(self.person("viewer", (["oncallteam"], ["view"], [])))
        self.get(self.url(), 403)
        self.send(self.bo, 403)
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        south = Site.objects.create(tenant=self.tenant, name="S2")
        self.login(self.person("south", (["oncallteam"], ["view", "change"], [south])))
        self.get(self.url(), 404)
        self.send(self.bo, 404)
        self.login(self.admin)
        self.get(self.url(self.team("Theirs", tenant=self.other)), 404)
        self.assertEqual(mail.outbox, [])

    def test_a_sender_the_reader_may_not_see(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "people_visibility": "site"})
        north = Site.objects.create(tenant=self.tenant, name="North")
        rights = ["view", "change"]
        self.change(self.bo, user=self.person("bo", (["site"], ["view"], [north])))
        self.login(self.person("hidden-one", (["oncallteam", "site"], rights, [self.site])))
        self.net.owning_site = self.site
        self.net.save()
        self.send(self.bo)
        self.assertIn("Sent by Another user.", mail.outbox[0].body)
        self.assertNotIn("hidden-one", mail.outbox[0].body)

    def test_one_a_minute_to_a_person_and_five_in_all(self):
        self.send(self.bo)
        self.assertIn("same person", self.send(self.bo, 429)["detail"])
        more = [self.contact(f"P{n}") for n in range(5)]
        for c in more:
            self.shift(self.net, c)
        for c in more[:4]:
            self.send(c)
        self.assertIn("At most 5", self.send(more[4], 429)["detail"])
        self.assertEqual(len(mail.outbox), 5)
        AlertDelivery.objects.update(created_at=self.now - 2 * MIN)
        self.send(self.bo)

    def test_a_body_that_is_no_object(self):
        self.assertEqual(self.client.post(self.url(), ["x"], format="json").status_code, 400)

    def test_the_queries_do_not_grow(self):
        counts = []
        for n in (0, 12):
            for i in range(n):
                self.shift(self.net, self.contact(f"P{i}"))
            with CaptureQueriesContext(connection) as q:
                self.get(self.url())
            counts.append(len(q))
        self.assertEqual(counts[0], counts[1])

    def test_in_a_gap_the_standby_is_first_as_for_an_alert(self):
        carla = self.contact("Carla")
        self.net.shifts.all().delete()
        OnCallMember.objects.update(standby=carla)
        Contact.objects.filter(pk__in=[self.anna.pk, self.bo.pk]).update(email="")
        roles = {p["name"]: p["role"] for p in self.get(self.url())["people"]}
        self.assertEqual(roles, {"Anna": "", "Bo": "", "Boss": "fallback", "Carla": "first"})
        self.begin(self.alert())
        self.assertEqual(self.to(), ["carla"])

    def test_who_covers_for_the_fallback(self):
        dora = self.contact("Dora")
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.boss, cover=dora,
                                     start=self.now - HOUR, end=self.now + HOUR)
        roles = {p["name"]: p["role"] for p in self.get(self.url())["people"]}
        self.assertEqual((roles["Dora"], roles["Boss"]), ("fallback", ""))
        self.assertEqual(self.send(dora)["status"], "sent")
