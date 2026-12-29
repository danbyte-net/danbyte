"""Handing over one's own turn: asking, answering in Danbyte and from the mail
(oncall.handover)."""
from __future__ import annotations

import datetime as dt
import re

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Contact
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from core.models import DeploymentSettings, Tenant

from . import handover, steps, turns
from .models import AlertDelivery, OnCallAbsence, OnCallHandOver, OnCallShift
from .tests_api import Base, T

VIEW = (["oncallteam"], ["view"], [])
HOUR = dt.timedelta(hours=1)
H = "/api/oncall/hand-overs/"
LOOK, LINK = "/api/oncall/hand-over-link/look/", "/api/oncall/hand-over-link/"


class HandOverBase(Base):
    """Anna and Bo take turns of a week. ``first`` is on call now, ``then`` is
    next; both have an account that may only look."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        dep = DeploymentSettings.load()
        dep.email_enabled, dep.public_base_url = True, "https://d.example"
        dep.save()
        self.net = self.team(members=[self.anna, self.bo])
        now = self.now()
        self.first, self.then = (
            (self.anna, self.bo) if now["contact"]["name"] == "Anna" else (self.bo, self.anna))
        self.end = dt.datetime.fromisoformat(now["next"]["start"])
        self.users = {}
        for c in (self.first, self.then, self.boss):
            self.users[c.pk] = self.person(c.name.lower(), VIEW)
            Contact.objects.filter(pk=c.pk).update(user=self.users[c.pk])
            c.refresh_from_db()
        self.as_(self.first)

    def as_(self, contact):
        self.login(self.users[contact.pk])

    def now(self):
        return self.get(f"{T}{self.net.pk}/")["now"]

    def ask(self, to=None, want=200, **data):
        return self.post(f"{T}{self.net.pk}/hand-over/", want,
                         contact_id=str((to or self.then).pk), **data)

    def reply(self, row, accept=True, want=200):
        return self.post(f"{H}{row['id']}/answer/", want, accept=accept)

    def on_call(self, moment=None):
        now = moment or timezone.now()
        from . import roster

        book = roster.load([self.net], now, now + HOUR)
        return book.contacts[book.rules[self.net.pk].spans(now, now + HOUR)[0].contact].name

    def state(self):
        return OnCallHandOver.objects.order_by("created_at").last().state

    def send(self, now=None):
        mail.outbox.clear()
        steps.run(self.tenant.pk, now)
        return [(m.to[0].split("@")[0], m.subject) for m in mail.outbox]


class HandOverTests(HandOverBase):
    def test_nothing_changes_until_the_other_accepts(self):
        self.assertTrue(self.now()["can_hand_over"])
        row = self.ask(note="Dentist")
        self.assertEqual((row["state"], row["for_me"]), ("open", False))
        self.assertEqual(self.on_call(), self.first.name)
        self.assertFalse(OnCallShift.objects.exists())
        self.assertEqual([r["contact"]["name"] for r in self.get(H)], [self.then.name])

        self.as_(self.then)
        self.assertFalse(self.now()["can_hand_over"])
        mine, = self.get(H)
        self.assertEqual((mine["for_me"], mine["note"]), (True, "Dentist"))
        self.assertEqual(self.reply(row)["state"], "accepted")
        self.assertEqual(self.on_call(), self.then.name)
        shift = OnCallShift.objects.get()
        self.assertEqual((shift.is_cover, shift.end), (True, self.end))
        self.assertEqual(self.get(H), [])
        # Again, or the other way round: it is over.
        self.reply(row, want=400)
        self.reply(row, accept=False, want=400)
        self.assertEqual(OnCallShift.objects.count(), 1)
        log = ChangeLogEntry.objects.filter(object_id=str(self.net.pk))
        self.assertEqual(sorted((e.user_name, *e.changes) for e in log.exclude(action="create")),
                         sorted([(self.first.name.lower(), "hand_over"),
                                 (self.then.name.lower(), "shift")]))

    def test_no(self):
        row = self.ask()
        self.as_(self.then)
        self.reply(row, accept=False)
        self.assertEqual((self.state(), self.on_call()), ("declined", self.first.name))
        self.reply(row, want=400)

    def test_a_coming_turn_whole(self):
        self.as_(self.then)
        at = self.end + 5 * HOUR
        form = self.get(f"{T}{self.net.pk}/my-turn/?at={at:%Y-%m-%dT%H:%M:%SZ}")
        self.assertEqual(dt.datetime.fromisoformat(form["start"]), self.end)
        self.assertTrue(form["asks"])
        self.assertEqual({p["name"] for p in form["people"]}, {self.first.name, "Boss"})
        row = self.ask(self.first, at=at.isoformat())
        self.as_(self.first)
        self.reply(row)
        shift = OnCallShift.objects.get()
        self.assertEqual(shift.start, self.end)
        self.assertEqual(round((shift.end - shift.start) / dt.timedelta(days=7)), 1)
        self.assertEqual(self.on_call(at), self.first.name)

    def test_only_your_own_turn(self):
        self.ask(at=(self.end + HOUR).isoformat(), want=400)
        self.as_(self.then)
        self.ask(self.boss, want=400)
        self.get(f"{T}{self.net.pk}/my-turn/", 400)
        self.login(self.person("stranger", VIEW))
        self.ask(want=400)
        self.login(self.person("nothing"))
        self.ask(want=403)
        self.assertFalse(OnCallHandOver.objects.exists())

    def test_only_to_somebody_of_the_team(self):
        for c in (self.first, self.contact("Outside"), self.foreign):
            self.assertIn("contact_id", self.ask(c, want=400))
        Contact.objects.filter(pk=self.then.pk).update(email="")
        self.assertIn("no email", str(self.ask(want=400)))

    def test_not_a_team_or_request_of_another_tenant(self):
        far = self.team("Far", tenant=self.other, members=[self.foreign])
        self.post(f"{T}{far.pk}/hand-over/", 404, contact_id=str(self.then.pk))
        self.get(f"{T}{far.pk}/my-turn/", 404)
        row = self.ask()
        user = self.users[self.then.pk]
        user.profile.tenants.add(self.other)
        self.login(user, self.other)
        self.reply(row, want=404)

    def test_only_the_person_asked_answers(self):
        row = self.ask()
        self.reply(row, want=404)
        for who in (self.admin, self.users[self.boss.pk]):
            self.login(who)
            self.reply(row, want=404)
            self.assertEqual(self.client.delete(f"{H}{row['id']}/").status_code, 404)
        self.as_(self.then)
        ObjectPermission.objects.all().delete()
        self.reply(row, want=404)

    def test_withdrawn_and_asked_again(self):
        first = self.ask()
        self.assertEqual(self.client.delete(f"{H}{first['id']}/").status_code, 204)
        self.assertEqual(self.state(), "withdrawn")
        second = self.ask()
        third = self.ask(self.boss)
        self.assertEqual([r["id"] for r in self.get(H)], [third["id"]])
        self.assertEqual(self.get(f"{T}{self.net.pk}/my-turn/")["waiting_for"]["name"], "Boss")
        self.as_(self.then)
        self.reply(second, want=400)

    def test_ends_with_the_turn(self):
        row = self.ask()
        later = self.end + HOUR
        handover.end_over(later)
        self.assertEqual(self.state(), "ended")
        self.as_(self.then)
        self.reply(row, want=400)

    def test_ends_when_somebody_else_has_the_turn(self):
        row = self.ask()
        self.login(self.admin)
        self.post(f"{T}{self.net.pk}/take-over/", 200, contact_id=str(self.boss.pk),
                  until=(timezone.now() + HOUR).isoformat())
        self.as_(self.then)
        self.assertEqual(self.get(H), [])
        self.reply(row, want=400)
        turns.record()
        # For good, also when the plan is as it was.
        OnCallShift.objects.all().delete()
        self.assertEqual(self.state(), "ended")
        self.reply(row, want=400)

    def test_who_was_taken_out_of_the_team_or_turned_off(self):
        row = self.ask(self.boss)
        self.net.fallback = self.then
        self.net.save()
        self.as_(self.boss)
        self.reply(row, want=400)
        handover.end_over(timezone.now())
        self.assertEqual(self.state(), "ended")
        self.as_(self.first)
        row = self.ask()
        User.objects.filter(pk=self.users[self.then.pk].pk).update(is_active=False)
        self.assertEqual(self.get(H), [])
        self.as_(self.then)
        r = self.client.post(f"{H}{row['id']}/answer/", {"accept": True}, format="json")
        self.assertIn(r.status_code, (401, 403))

    def test_away_meanwhile(self):
        row = self.ask()
        away = OnCallAbsence.objects.create(
            tenant=self.tenant, contact=self.then, start=self.end - 2 * HOUR, end=self.end + HOUR)
        self.as_(self.then)
        self.assertIn("away in this time", str(self.reply(row, want=400)))
        self.assertEqual(self.state(), "open")
        away.delete()
        self.reply(row)

    def test_the_right_to_hand_over_unasked(self):
        perm = ObjectPermission.objects.create(
            name="unasked", object_types=["oncallteam"], actions=[handover.UNASKED],
            constraints={"name": "Servers"})
        perm.tenants.set([self.tenant])
        perm.users.add(self.users[self.first.pk])
        self.assertEqual(self.ask()["state"], "open")
        servers = self.team("Servers", members=[self.first, self.then])
        servers.rotations.get().members.filter(contact=self.then).delete()
        self.net = servers
        self.assertFalse(self.get(f"{T}{self.net.pk}/my-turn/")["asks"])
        self.net.second = self.then
        self.net.save()
        self.assertEqual(self.ask()["state"], "accepted")
        self.assertEqual(self.on_call(), self.then.name)
        # It is about one's own turn only.
        self.ask(self.boss, want=400)

    def test_who_may_change_the_team_does_not_ask(self):
        self.login(self.admin)
        Contact.objects.filter(pk=self.first.pk).update(user=self.admin)
        self.assertFalse(self.now()["can_hand_over"])
        self.assertTrue(self.now()["can_take_over"])
        self.assertEqual(self.ask()["state"], "accepted")

    def test_without_mail_only_who_can_open_the_team(self):
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        self.ask()
        self.assertFalse(AlertDelivery.objects.exists())
        Contact.objects.filter(pk=self.boss.pk).update(user=None)
        self.assertIn("can't answer", str(self.ask(self.boss, want=400)))

    def test_a_turn_without_an_end(self):
        self.net.rotations.get().members.filter(contact=self.then).delete()
        self.assertEqual(self.now()["next"], None)
        row = self.ask(self.boss)
        self.as_(self.boss)
        self.reply(row)
        shift = OnCallShift.objects.get()
        self.assertEqual(shift.end - shift.start, dt.timedelta(days=7))

    # ── the mails ───────────────────────────────────────────────────────
    def test_the_mails(self):
        row = self.ask(note="Dentist")
        self.assertEqual(self.send(), [(
            self.then.name.lower(),
            f"{self.first.name} asks you to take an on-call turn: Network")])
        self.assertIn("Dentist", mail.outbox[0].body)
        self.assertIn("Nothing changes until you accept", mail.outbox[0].body)
        self.assertRegex(mail.outbox[0].body, r"Answer: https://d\.example/hand-over#[\w-]{43}\b")
        self.as_(self.then)
        self.reply(row)
        name = self.then.name
        later = timezone.now() + 2 * dt.timedelta(minutes=1)
        turns.record(later)
        self.mail_channel()
        # One mail with the answer: no other one that the turn is over or begins.
        self.assertEqual(self.send(later), [
            (self.first.name.lower(), f"{name} takes your on-call turn: Network")])
        self.assertEqual(self.send(later + 2 * dt.timedelta(minutes=1)), [])

    def mail_channel(self):
        from monitoring.models import NotificationChannel

        type(self.net).objects.filter(pk=self.net.pk).update(
            before_mail=True, handover_mail=True, end_mail=True)
        NotificationChannel.objects.create(
            tenant=self.tenant, name="NOC", kind="email", config={}).oncall_teams.set([self.net])

    def test_the_mail_of_a_no_and_of_one_unasked(self):
        row = self.ask()
        self.as_(self.then)
        self.reply(row, accept=False)
        # The question is no longer worth a mail.
        self.assertEqual(self.send(), [
            (self.first.name.lower(), f"{self.then.name} can't take your on-call turn: Network")])
        self.login(self.admin)
        Contact.objects.filter(pk=self.first.pk).update(user=self.admin)
        AlertDelivery.objects.all().delete()
        self.ask()
        self.assertEqual(self.send(), [(self.then.name.lower(), "You are on call now: Network")])


class LinkTests(HandOverBase):
    def setUp(self):
        super().setUp()
        self.row = self.ask(note="Dentist")
        self.send()
        self.token = re.search(r"/hand-over#([\w-]{43})", mail.outbox[0].body)[1]
        # Nobody is signed in, and a real CSRF check would run.
        self.client = APIClient(enforce_csrf_checks=True)

    def link(self, url=LINK, want=200, token=None, **data):
        r = self.client.post(url, {"token": token or self.token, **data}, format="json")
        self.assertEqual(r.status_code, want, r.content)
        self.assertFalse(r.cookies)
        return r.json()

    def yes(self, want=200, **data):
        return self.link(want=want, **{"id": self.row["id"], "accept": True, **data})

    def ended(self):
        said = {"detail": "This link has ended."}
        self.assertEqual(self.link(LOOK, 404), said)
        self.assertEqual(self.yes(404), said)

    def test_look_changes_nothing(self):
        for _ in range(3):
            got = self.link(LOOK)
        self.assertEqual(self.state(), "open")
        self.assertEqual(got["contact_name"], self.then.name)
        asked, = got["requests"]
        self.assertEqual((asked["asker_name"], asked["note"], asked["state"]),
                         (self.first.name, "Dentist", "open"))
        self.assertNotIn("@example.com", str(got))
        self.assertFalse(AlertDelivery.objects.filter(link_hash=self.token).exists())

    def test_yes_once(self):
        self.assertEqual(self.yes()["requests"][0]["state"], "accepted")
        self.assertEqual(self.on_call(), self.then.name)
        entry = ChangeLogEntry.objects.filter(changes__has_key="shift").get()
        self.assertEqual((entry.user_name, entry.user_id, entry.cause),
                         (self.then.name, None, "From an on-call mail"))
        self.ended()
        self.assertEqual(OnCallShift.objects.count(), 1)

    def test_no(self):
        self.assertEqual(self.yes(accept=False)["requests"][0]["state"], "declined")
        self.assertEqual(self.on_call(), self.first.name)
        self.ended()

    def test_what_is_no_answer(self):
        self.yes(404, accept="maybe")
        self.yes(404, id="x")
        self.yes(404, token="A" * 43)
        self.assertEqual(self.state(), "open")

    def test_not_another_request(self):
        other = OnCallHandOver.objects.create(
            tenant=self.tenant, team=self.net, asker=self.then, contact=self.first,
            start=self.end, end=self.end + 24 * HOUR)
        self.yes(404, id=str(other.pk))

    def test_all_that_ends_it(self):
        contact, user = Contact.objects.filter(pk=self.then.pk), self.users[self.then.pk]
        for change, back in (
            (lambda: User.objects.filter(pk=user.pk).update(is_active=False),
             lambda: User.objects.filter(pk=user.pk).update(is_active=True)),
            (lambda: contact.update(email="new@example.com"),
             lambda: contact.update(email=self.then.email)),
            (lambda: Tenant.objects.filter(pk=self.tenant.pk).update(is_active=False),
             lambda: Tenant.objects.filter(pk=self.tenant.pk).update(is_active=True)),
        ):
            change()
            self.ended()
            back()
            self.link(LOOK)
        OnCallHandOver.objects.update(state="withdrawn")
        self.ended()

    def test_an_acknowledge_link_answers_nothing(self):
        self.assertEqual(self.client.post(
            "/api/oncall/acknowledge/", {"token": self.token}, format="json").status_code, 404)

    def test_throttled(self):
        from unittest import mock

        from . import links

        with mock.patch.object(links, "PER_MINUTE", 2):
            self.link(LOOK)
            self.link(LOOK)
            self.link(LOOK, 429)
            self.yes(429)
        self.assertEqual(self.state(), "open")
