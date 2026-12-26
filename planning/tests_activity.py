"""What a change set's activity lists, who may write in it, who hears of that,
and taking an approval back (planning.activity)."""
from __future__ import annotations

from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from api.models import Site
from auth_api.api import assemble_site_role
from core.models import Notification

from .models import ChangeSetApproval, ChangeSetComment, ChangeSetEvent, PlannedChange
from .tests_affected import _Affected
from .tests_approval_rules import _Rules


class _Talk(_Rules):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.rule(technical=1)

    def lines(self, user=None):
        if user is not None:
            self.as_user(user)
        r = self.client.get(f"/api/change-sets/{self.set.pk}/activity/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def kinds(self, user=None):
        """Oldest first."""
        return [x["kind"] for x in reversed(self.lines(user))]

    def say(self, text, user, status=201, **body):
        self.step("comments", {"text": text, **body}, status, user=user)
        return ChangeSetComment.objects.order_by("-created_at").first()

    def heard(self, user):
        return [k.removeprefix("change_set_") for k in reversed(self.told(user))
                if k in ("change_set_comment", "change_set_mention")]

    def mailed(self, user):
        return [m.subject for m in mail.outbox if m.to == [user.email]]


class StoryTests(_Talk):
    def test_the_whole_way_with_who_was_told(self):
        self.edit(risk="low")
        self.approved()
        self.step("merge", {"token": self.token()}, user=self.anna)
        got = self.lines()
        self.assertEqual([x["kind"] for x in reversed(got)], [
            "made", "changed", "reviewed", "submitted", "told", "approved", "told", "merged"])
        by = {x["kind"]: x for x in got if x["kind"] != "told"}
        self.assertEqual((by["made"]["by"]["username"], by["reviewed"]["text"]),
                         ("anna", "It can go live"))
        self.assertEqual([(c["label"], c["from"], c["to"]) for c in by["changed"]["changes"]],
                         [("Risk", "", "Low")])
        told = [x for x in reversed(got) if x["kind"] == "told"]
        self.assertEqual(told[0]["text"], "bob told that it waits for their approval. Email sent.")
        self.assertEqual(told[1]["text"], "anna told that it is approved. Email sent.")
        # An address is for who may view users.
        self.assertEqual(told[0]["told"][0]["address"], "")
        self.assertEqual(next(x for x in self.lines(self.admin) if x["kind"] == "told")
                         ["told"][0]["address"], self.anna.email)
        # The steps alone, as before.
        self.assertEqual([e["kind"] for e in self.rows()["events"]],
                         ["merged", "approved", "submitted"])

    def test_reviews_in_a_row_are_one_line_and_another_time_is_a_move(self):
        self.review()
        self.review()
        start = timezone.now() + timedelta(days=1)
        for days in (0, 1):
            self.edit(planned_from=(start + timedelta(days=days)).isoformat(),
                      planned_to=(start + timedelta(days=days, hours=1)).isoformat())
        got = list(reversed(self.lines()))
        self.assertEqual([(x["kind"], x["label"]) for x in got], [
            ("made", "Made"), ("reviewed", "Reviewed"), ("changed", "Changed"),
            ("changed", "Moved")])

    def test_why_there_was_no_mail(self):
        self.bob.profile.prefs = {"notify_change_sets": False}
        self.bob.profile.save()
        self.submitted()
        line = next(x for x in self.lines() if x["kind"] == "told")
        self.assertEqual(line["told"][0]["mail"], "turned_off")

    def test_the_address_goes_with_the_account(self):
        self.submitted()
        self.bob.delete()
        row = ChangeSetEvent.objects.get(kind="told")
        self.assertEqual((row.recipient_id, row.recipient_name, row.address), (None, "bob", ""))


class CommentTests(_Talk):
    def test_anybody_who_sees_it_talks_in_every_state(self):
        reader = self.member("rita", self.TYPES, ["view"])
        for state, go in (("open", lambda: None), ("submitted", self.submitted),
                          ("approved", self.tech),
                          ("merged", lambda: self.step(
                              "merge", {"token": self.token()}, user=self.anna))):
            self.as_user(self.anna)
            go()
            before = self.set.__class__.objects.values().get(pk=self.set.pk)
            self.assertEqual(before["state"], state)
            self.say(f"In {state}", reader)
            self.assertEqual(self.set.__class__.objects.values().get(pk=self.set.pk), before)
        self.assertEqual(self.set.approvals.count(), 1)
        self.assertEqual([x["comment"] for x in self.lines(self.sam) if x["kind"] == "comment"],
                         ["In merged", "In approved", "In submitted", "In open"])

    def test_talking_is_not_working_on_it(self):
        self.submitted()
        self.say("Which rack?", self.bob)
        self.assertEqual(self.tech()["state"], "approved")
        self.assertFalse(self.set.editors.filter(pk=self.bob.pk).exists())

    def test_closed_too(self):
        self.step("close")
        self.say("Not this year", self.sam)
        self.assertEqual(self.lines()[0]["comment"], "Not this year")

    def test_who_hears_and_one_mail_in_ten_minutes(self):
        self.member("rita", self.TYPES, ["view"])
        self.submitted()
        mail.outbox = []
        self.say("When?", self.sam)
        self.assertEqual([self.heard(u) for u in (self.anna, self.bob, self.sam)],
                         [["comment"], ["comment"], []])
        self.say("@sam at nine", self.anna)
        self.assertEqual(self.heard(self.sam), ["mention"])
        self.assertEqual(self.mailed(self.sam), ["You were mentioned: Office"])
        self.say("Good", self.sam)
        self.assertEqual(self.heard(self.anna), ["comment", "comment"])
        self.assertEqual(self.mailed(self.anna), ["Comment: Office"])
        sent = next(m for m in mail.outbox if m.to == [self.anna.email])
        self.assertIn("When?", sent.body)
        self.assertEqual(Notification.objects.filter(user=self.anna).first().url,
                         f"/change-sets/{self.set.pk}?tab=activity")
        good = self.lines(self.anna)[0]
        self.assertEqual((good["comment"], {t["name"]: t["mail"] for t in good["told"]}),
                         ("Good", {"anna": "recent", "bob": "recent"}))

    def test_a_name_reaches_only_who_can_see_the_set(self):
        self.member("lars", ["rack"], ["view"])
        rita = self.member("rita", self.TYPES, ["view"])
        self.assertEqual(self.client.get(
            f"/api/change-sets/{self.set.pk}/mentions/?search=r").status_code, 200)
        self.as_user(self.anna)
        names = [p["username"] for p in self.client.get(
            f"/api/change-sets/{self.set.pk}/mentions/").json()["results"]]
        self.assertIn("rita", names)
        self.assertNotIn("lars", names)
        self.assertNotIn("anna", names)
        c = self.say("@lars @rita. @nobody look", self.anna)
        self.assertEqual(list(c.mentioned.all()), [rita])
        self.assertEqual(Notification.objects.filter(user__username="lars").count(), 0)
        # Named once, they hear what follows.
        self.say("Done", self.anna)
        self.assertEqual(self.heard(rita), ["mention", "comment"])

    def test_own_words_for_an_hour(self):
        c = self.say("Fist", self.sam)
        rita = self.member("rita", self.TYPES, ["view"])
        self.step(f"comments/{c.pk}/edit", {"text": "x"}, 403, user=self.anna)
        self.step(f"comments/{c.pk}/delete", {}, 403, user=self.admin)
        self.step(f"comments/{c.pk}/edit", {"text": " "}, 400, user=self.sam)
        before = self.heard(self.anna)
        self.step(f"comments/{c.pk}/edit", {"text": "First @rita"})
        self.assertEqual((self.heard(self.anna), self.heard(rita)), (before, ["mention"]))
        line = self.lines()[0]
        self.assertTrue(line["note"]["edited_at"])
        self.assertTrue(line["note"]["can_edit"])
        self.assertFalse(self.lines(self.anna)[0]["note"]["can_edit"])
        ChangeSetComment.objects.update(created_at=timezone.now() - timedelta(minutes=61))
        self.step(f"comments/{c.pk}/edit", {"text": "Later"}, 400, user=self.sam)
        self.step(f"comments/{c.pk}/delete", {}, 400)
        ChangeSetComment.objects.update(created_at=timezone.now())
        self.step(f"comments/{c.pk}/delete")
        self.assertNotIn("comment", self.kinds())

    def test_never_a_token_and_never_another_tenants(self):
        from django.contrib.auth.models import User
        from rest_framework.test import APIClient

        from auth_api.models import ApiToken, hash_api_key

        self.say("  ", self.anna, 400)
        self.say("x" * 4001, self.anna, 400)
        ApiToken.objects.create(user=self.anna, tenant=self.tenant, name="t", scope="full",
                                key_hash=hash_api_key("dby_x"), prefix="dby_x")
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION="Token dby_x")
        url = f"/api/change-sets/{self.set.pk}"
        for path in ("comments", "withdraw-approval"):
            self.assertEqual(api.post(f"{url}/{path}/", {"text": "x"}, format="json")
                             .status_code, 403)
        out = User.objects.create_user("far", password="x")
        self.as_user(out)
        for path in ("activity", "mentions"):
            self.assertIn(self.client.get(f"{url}/{path}/").status_code, (403, 404))
        self.assertIn(self.client.post(f"{url}/comments/", {"text": "x"}, format="json")
                      .status_code, (403, 404))
        self.assertEqual(ChangeSetComment.objects.count(), 0)

    def test_it_is_in_the_report(self):
        from unittest import mock

        self.say("Will the phones work?", self.sam)
        seen = {}

        def keep(*_a, html=None, **_k):
            seen["html"] = html
            return b"%PDF-1.4"

        with mock.patch("api.drawing_pdf.run_with_deadline", side_effect=keep):
            self.client.get(f"/api/change-sets/{self.set.pk}/report/")
        self.assertIn("Will the phones work?", seen["html"])


class OneChangeTests(_Talk):
    """A question about one change is for who can view that change."""

    def setUp(self):
        super().setUp()
        self.south, self.north = (Site.objects.create(tenant=self.tenant, name=n)
                                  for n in ("South", "North"))
        self.as_user(self.anna)
        for name, site in (("S1", self.south), ("N1", self.north)):
            self.post("/api/racks/", {"name": name, "site_id": str(site.pk)})
        self.sue = self.member("sue", ["rack", "site", "changeset"], ["view"], [self.south])
        self.rack = {pc.title: pc for pc in PlannedChange.in_sets.filter(change_set=self.set)}

    def test_who_reads_and_hears_it(self):
        self.say("Look here @sue", self.anna)
        self.assertEqual(self.heard(self.sue), ["mention"])
        north = self.say("Secret @sue", self.anna, change=str(self.rack["N1"].pk))
        self.say("Ours", self.anna, change=str(self.rack["S1"].pk))
        self.assertEqual(self.heard(self.sue), ["mention", "comment"])
        got = [x for x in self.lines(self.sue) if x["kind"] == "comment"]
        self.assertEqual([x["comment"] for x in got], ["Ours", "Look here @sue"])
        self.assertEqual(got[0]["about"], {"id": str(self.rack["S1"].pk), "name": "S1"})
        self.say("No", self.sue, 400, change=str(self.rack["N1"].pk))
        self.step(f"comments/{north.pk}/edit", {"text": "x"}, 404, user=self.sue)

    def test_after_the_change_was_taken_out(self):
        for name in ("N1", "S1"):
            self.say(f"On {name}", self.anna, change=str(self.rack[name].pk))
        for name in ("N1", "S1"):
            self.step(f"changes/{self.rack[name].pk}/remove", user=self.anna)
        got = {x["comment"]: x["about"] for x in self.lines(self.anna)
               if x["kind"] == "comment"}
        self.assertEqual(got, {"On N1": {"id": None, "name": "N1"},
                               "On S1": {"id": None, "name": "S1"}})
        # A set with nothing at their site any more is not theirs to see.
        self.post("/api/racks/", {"name": "S2", "site_id": str(self.south.pk)})
        self.assertEqual([x["comment"] for x in self.lines(self.sue) if x["kind"] == "comment"],
                         ["On S1"])


class TakingBackTests(_Affected):
    def back(self, user, status=200, **body):
        return self.step("withdraw-approval", body, status, user=user)

    def test_own_approval_and_everybody_hears(self):
        self.go()
        self.assertEqual(self.state(), "approved")
        self.as_user(self.bob)
        self.assertEqual(self.rows()["approval"]["mine"], ["technical"])
        self.back(self.anna, 400)
        mail.outbox = []
        got = self.back(self.bob, comment="The supplier is late")
        self.assertEqual((got["state"], got["approved_by_username"]), ("submitted", None))
        self.assertIn("change_set_withdrawn", self.told(self.anna))
        self.assertIn("The supplier is late", next(
            m.body for m in mail.outbox if m.to == [self.anna.email]))
        # He is not asked at once for what he just took back.
        self.assertEqual(self.told(self.bob), ["change_set_submitted"])
        self.assertEqual(self.heard(self.sue), ["approved", "off"])
        event = self.rows()["events"][0]
        self.assertEqual((event["kind"], event["by"], event["comment"], event["own"]),
                         ("withdrawn", "bob", "The supplier is late", True))
        self.assertEqual(self.rows()["approval"]["mine"], [])
        self.step("merge", {"token": self.token()}, 409, user=self.anna)
        self.tech()
        self.assertEqual((self.state(), self.heard(self.sue)),
                         ("approved", ["approved", "off", "approved"]))
        self.step("merge", {"token": self.token(), "outside_window": "Now"}, user=self.anna)
        self.back(self.bob, 400)

    def test_the_others_stay(self):
        from .models import ApprovalRule

        ApprovalRule.objects.update(technical=2, business=1)
        ben = self.member("ben", self.TYPES, ["view", "add", "change", "delete", "approve"])
        self.edit(risk="low", description="More room", rollback="Take it out",
                  change_number="C1")
        self.as_user(self.anna)
        self.submitted()
        self.tech()
        self.tech(ben)
        self.assertEqual(self.state(), "submitted")
        self.back(ben)  # while it still waits for sam
        self.set.refresh_from_db()
        self.assertEqual(self.set.approved_by, self.bob)
        self.tech(ben)
        self.decide()
        self.assertEqual(self.state(), "approved")
        self.back(self.sam)
        self.assertEqual(self.state(), "submitted")
        self.assertEqual(sorted(self.set.approvals.values_list("kind", "user__username")),
                         [("technical", "ben"), ("technical", "bob")])
        self.assertIn("change_set_withdrawn", self.told(self.bob))
        self.decide()
        self.assertEqual(self.state(), "approved")

    def test_checking_again_withdraws_what_comes_out_differently(self):
        self.go()
        self.as_user(self.anna)
        self.review()
        self.assertEqual(self.state(), "approved")
        ChangeSetApproval.objects.update(token="other")
        self.review()
        self.assertEqual((self.state(), self.set.approvals.count()), ("submitted", 0))
        self.assertIn("Live data changed", self.rows()["events"][0]["comment"])

    def test_a_local_reader_takes_back_their_own_only(self):
        self.go()
        lone = self.member("lone", ["changeset"], ["view"], [self.north])
        self.back(lone, 404)
        assemble_site_role(self.tenant, "viewer", [self.south], user_ids=[lone.pk], group_ids=[],
                           silo=True, name="lone")
        self.assertEqual(self.set.approvals.count(), 1)
