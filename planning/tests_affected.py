"""The people a change concerns: who hears of it, when, how often, and that
they hear no more than its name, sites, time and impact (planning.affected).
Also what an approver reads (planning.brief) and the calendar."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import Group
from django.core import mail
from django.utils import timezone

from api.models import Rack, Site
from auth_api.api import assemble_site_role
from core.models import Notification

from . import affected
from .models import ChangeSet
from .tests_approval_rules import _Rules


class _Affected(_Rules):
    """anna changes a rack in South; sue looks after South, nora after North."""

    def setUp(self):
        super().setUp()
        self.rule(technical=1)
        self.south, self.north = (Site.objects.create(tenant=self.tenant, name=n)
                                  for n in ("South", "North"))
        self.sue, self.nora = self.local("sue", self.south), self.local("nora", self.north)
        # Whoever may change devices everywhere.
        self.hanna = self.member("hanna", ["device", "site"], ["view", "change"])
        self.as_user(self.anna)
        self.set = self._new_set("New management network")
        self.post("/api/racks/", {"name": "Secret rack", "site_id": str(self.south.pk)})
        self.begins = timezone.now().replace(minute=0, second=0, microsecond=0) + timedelta(
            hours=23)
        self.edit(impact="No interruption", **self.at(self.begins))
        mail.outbox = []

    def local(self, name, site):
        user = self.member(name, ["prefix"], ["view"], sites=[site])
        assemble_site_role(self.tenant, "editor", [site], user_ids=[user.pk], group_ids=[],
                           silo=True, name=name)
        return user

    @staticmethod
    def at(start):
        return {"planned_from": start.isoformat(),
                "planned_to": (start + timedelta(hours=1)).isoformat()}

    def go(self):
        self.as_user(self.anna)
        self.submitted()
        self.tech()

    def heard(self, user):
        got = [k.removeprefix("site_change_") for k in Notification.objects.filter(
            user=user, kind__startswith="site_change").order_by("created_at")
            .values_list("kind", flat=True)]
        return got

    def mails(self, user):
        return [m.subject for m in mail.outbox if m.to == [user.email]]


class HearingTests(_Affected):
    def test_the_people_of_the_site_hear_once_and_only_what_they_may(self):
        self.go()
        self.assertEqual([self.heard(u) for u in (self.sue, self.nora, self.hanna, self.anna)],
                         [["approved"], [], [], []])
        subject = self.mails(self.sue)[0]
        self.assertTrue(subject.startswith(
            "Approved change at South: New management network, planned "), subject)
        self.assertTrue(subject.endswith(", no interruption"), subject)
        sent = next(m for m in mail.outbox if m.to == [self.sue.email])
        whole = sent.body + sent.alternatives[0][0]
        self.assertIn("No interruption", whole)
        for secret in ("Secret rack", "anna", "bob", "/change-sets/"):
            self.assertNotIn(secret, whole)
        n = Notification.objects.get(user=self.sue)
        self.assertTrue(n.url.startswith("/planning/calendar?month="))
        self.assertIn(f"set={self.set.pk}", n.url)
        self.assertEqual(self.client.get(f"/api/change-sets/{self.set.pk}/").status_code, 200)
        self.as_user(self.sue)
        self.assertEqual(self.client.get(f"/api/change-sets/{self.set.pk}/").status_code, 403)

    def test_another_time_is_told_and_other_words_are_not(self):
        self.go()
        self.edit(description="Better words")
        self.edit(impact="No interruption at all")
        self.assertEqual(self.heard(self.sue), ["approved"])
        self.edit(**self.at(self.begins + timedelta(days=1)))
        self.assertEqual(self.heard(self.sue), ["approved", "moved"])
        self.step("merge", {"token": self.token(), "outside_window": "Early"}, user=self.anna)
        self.assertEqual(self.heard(self.sue), ["approved", "moved", "live"])

    def test_called_off_and_approved_again(self):
        self.go()
        self.as_user(self.anna)
        with self.captureOnCommitCallbacks(execute=True):
            self.post("/api/racks/", {"name": "R2", "site_id": str(self.south.pk)})
        self.assertEqual(self.heard(self.sue), ["approved", "off"])
        self.step("close")
        self.assertEqual(self.heard(self.sue), ["approved", "off"])
        self.step("reopen")
        self.go()
        self.assertEqual(self.heard(self.sue), ["approved", "off", "approved"])

    def test_waiting_again_for_another_decision_tells_nobody_twice(self):
        from .models import ApprovalRule

        ApprovalRule.objects.update(business=1)
        self.as_user(self.anna)
        self.submitted()
        self.tech()
        self.decide()
        self.edit(risk="high")
        self.decide()
        self.assertEqual(self.state(), "approved")
        self.assertEqual(self.heard(self.sue), ["approved"])

    def test_what_each_chose(self):
        for user, said in ((self.sue, False), (self.hanna, True)):
            user.profile.prefs = {"notify_site_changes": said}
            user.profile.save()
        self.go()
        self.assertEqual([self.heard(u) for u in (self.sue, self.hanna)], [[], ["approved"]])

    def test_what_every_site_shares_is_head_offices(self):
        for user in (self.anna, self.bob):
            self.grant(user, ["vrf"], ["view", "add"])
        self.as_user(self.anna)
        self.set = self._new_set("Shared")
        self.post("/api/vrfs/", {"name": "mgmt"}, status=202)
        self.go()
        self.assertEqual([self.heard(u) for u in (self.sue, self.hanna)], [[], ["approved"]])
        self.assertTrue(self.mails(self.hanna)[0].startswith(
            "Approved change for every site: Shared"))

    def test_an_emergency_is_heard_of_when_it_is_live(self):
        self.grant(self.anna, ["changeset"], ["merge_unapproved"])
        self.as_user(self.anna)
        self.review()
        self.step("merge", {"token": self.token(), "reason": "Down"})
        self.assertEqual(self.heard(self.sue), ["live"])

    def test_without_rules_nobody_is_told(self):
        from .models import ApprovalRule

        ApprovalRule.objects.all().delete()
        self.as_user(self.anna)
        self.review()
        self.step("merge", {"token": self.token()})
        self.assertEqual(self.heard(self.sue), [])

    def test_whom_the_author_picks(self):
        shop = Group.objects.create(name="Shop floor")
        pia, quin = self.member("pia", ["site"], ["view"]), self.member("quin", ["site"], ["view"])
        quin.groups.add(shop)
        got = self.client.get("/api/change-sets/people/").json()
        self.assertIn("pia", {p["name"] for p in got["people"]})
        out = self.member("out", ["site"], ["view"], tenant=self.other)
        self.edit(400, tell_user_ids=[out.pk])
        self.edit(tell_user_ids=[pia.pk], tell_group_ids=[shop.pk])
        self.go()
        self.assertEqual([self.heard(u) for u in (pia, quin, out)],
                         [["approved"], ["approved"], []])
        self.assertEqual({t["name"] for t in self.client.get(
            f"/api/change-sets/{self.set.pk}/").json()["tell"]}, {"pia", "Shop floor"})
        self.as_user(pia)
        self.assertEqual(self.calendar()[0]["name"], "New management network")

    def calendar(self):
        day = self.begins.date()
        r = self.client.get(f"/api/planning/calendar/?start={day - timedelta(days=1)}"
                            f"&end={day + timedelta(days=2)}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["change_sets"]


class CalendarTests(_Affected):
    calendar = HearingTests.calendar

    def test_approved_ones_for_whom_it_concerns_waiting_ones_for_who_sees_the_set(self):
        self.as_user(self.anna)
        self.submitted()
        self.assertEqual([(e["approved"], e["readable"]) for e in self.calendar()],
                         [(False, True)])
        self.as_user(self.sue)
        self.assertEqual(self.calendar(), [])
        self.tech()
        self.as_user(self.sue)
        got = self.calendar()[0]
        self.assertEqual((got["name"], got["readable"], got["approved"], got["sites"],
                          got["impact"]),
                         ("New management network", False, True, ["South"], "No interruption"))
        self.assertNotIn("Secret rack", str(got))
        self.as_user(self.nora)
        self.assertEqual(self.calendar(), [])

    def test_nothing_else_of_the_calendar_opens_with_it(self):
        self.as_user(self.sue)
        r = self.client.get("/api/planning/calendar/?start=2026-01-01&end=2026-01-02")
        self.assertEqual((r.json()["tasks"], r.json()["events"]), ([], []))
        nobody = self.member("nobody", ["site"], ["view"])
        self.as_user(nobody)
        self.assertEqual(self.client.get(
            "/api/planning/calendar/?start=2026-01-01&end=2026-01-02").status_code, 403)

    def test_without_a_time_it_is_not_on_it(self):
        self.edit(planned_from=None, planned_to=None)
        self.go()
        self.as_user(self.sue)
        self.assertEqual(self.calendar(), [])
        self.assertEqual(self.heard(self.sue), ["approved"])
        self.assertEqual(Notification.objects.get(user=self.sue).url, "")


class BriefTests(_Affected):
    def test_the_telling_facts(self):
        gone = Rack.objects.create(tenant=self.tenant, site=self.north, name="Old",
                                   description="By the door")
        self.as_user(self.anna)
        self.delete(f"/api/racks/{gone.pk}/")
        rows = {r["name"]: r for r in self.rows()["changes"]}
        self.assertEqual(rows["Old"]["facts"][:2], ["By the door", "North"])
        self.assertEqual((rows["Secret rack"]["site"], rows["Secret rack"]["type_many"]),
                         ("South", "racks"))
        self.assertIn("South", rows["Secret rack"]["facts"])

    def test_the_devices_at_a_new_cables_ends(self):
        self.as_user(self.admin)
        self.set = self._new_set("Office")
        self.office()
        cable = next(r for r in self.rows()["changes"] if r["object_type"] == "api.cable")
        self.assertEqual(cable["between"], ["utr-sw1", "utr-sw2"])

    def test_whom_it_concerns(self):
        self.assertEqual({c.user.username for c in affected.people(
            ChangeSet.objects.get(pk=self.set.pk))}, {"sue", "hanna", "anna", "bob"})
