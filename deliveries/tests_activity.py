"""What a delivery's activity list says, to whom (deliveries.activity)."""
from __future__ import annotations

import importlib
from datetime import timedelta
from unittest import mock

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext, override_settings
from django.utils import timezone

from audit.models import JournalEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import SiteSettings, TenantSettings

from .models import Delivery, DeliveryEvent
from .notify import tell_late
from .tests import URL, _Base


class _Activity(_Base):
    def lines(self, d, user=None):
        if user is not None:
            self.login(user)
        r = self.client.get(f"{URL}{d.pk}/activity/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def said(self, d, user=None):
        """``[(kind, text)]``, oldest first."""
        return [(x["kind"], x["text"]) for x in reversed(self.lines(d, user))]

    def act(self, d, path, body=None, user=None, status=200):
        if user is not None:
            self.login(user)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"{URL}{d.pk}/{path}/", body or {}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def goes(self, *names, **kw):
        with self.captureOnCommitCallbacks(execute=True):
            return self.sent([self.device(n) for n in names], **kw)

    def confirm(self, d, outcomes, user=None):
        """``{device name: (outcome, note)}``."""
        by = {i.name: i for i in d.items.all()}
        self.act(d, "confirm", {"status_id": str(self.live.pk), "rows": [
            {"id": str(by[n].device_id), "kind": "device", "outcome": o, "note": note}
            for n, (o, note) in outcomes.items()]}, user)


class StoryTests(_Activity):
    def test_from_sent_to_complete(self):
        north = self.local_it("north-it", self.north)
        d = self.goes("a", "b", "c")
        self.confirm(d, {"a": ("delivered", ""), "b": ("damaged", "Dent in the lid")}, north)
        self.confirm(d, {"c": ("delivered", "")})
        self.assertEqual([t for k, t in self.said(d) if k != "told"], [
            "3 devices from Head office to North",
            # One after the other by one person: one line, that opens.
            "2 devices received, 1 device damaged. Partly delivered."])
        line = next(x for x in self.lines(d) if x["kind"] == "confirmed")
        self.assertEqual(line["by"]["username"], "north-it")
        self.assertEqual({(r["name"], r["outcome"], r["note"]) for r in line["rows"]},
                         {("a", "received", ""), ("b", "damaged", "Dent in the lid"),
                          ("c", "received", "")})
        self.confirm(d, {"b": ("delivered", "")}, self.admin)
        line = next(x for x in self.lines(d) if x["kind"] == "confirmed")
        self.assertEqual((line["text"], line["by"]["username"]),
                         ("b received. The delivery is complete.", "root"))

    def test_declined_and_cancelled_with_the_reason(self):
        north = self.local_it("north-it", self.north)
        d = self.goes("a", "b")
        self.act(d, "decline", {"reason": "No room"}, north)
        line = next(x for x in self.lines(d) if x["kind"] == "declined")
        self.assertEqual((line["text"], line["comment"], line["by"]["username"]),
                         ("2 devices went back to Head office", "No room", "north-it"))
        self.login(self.admin)
        r = self.send([self.device("c")], prepare=True).json()
        prepared = Delivery.objects.get(pk=r["delivery"]["id"])
        self.act(prepared, "cancel", {"reason": "Changed my mind"})
        self.assertEqual(self.said(prepared), [
            ("made", "1 device from Head office to North"), ("cancelled", "Before it was sent")])

    def test_what_changed(self):
        d = self.goes("a", carrier="DHL")
        due = (timezone.localdate() + timedelta(days=3)).isoformat()
        for body in ({"carrier": "DHL"}, {"carrier": "UPS", "expected_on": due}):
            self.assertEqual(
                self.client.patch(f"{URL}{d.pk}/", body, format="json").status_code, 200)
        changed = [x for x in self.lines(d) if x["kind"] == "changed"]
        self.assertEqual(len(changed), 1)  # the first changed nothing
        self.assertEqual(changed[0]["changes"], [
            {"field": "expected_on", "label": "Expected", "from": "", "to": due},
            {"field": "carrier", "label": "Carrier", "from": "DHL", "to": "UPS"}])

    def test_rows_added_and_taken_out_while_preparing(self):
        a, b = self.device("a"), self.device("b")
        d = Delivery.objects.get(
            pk=self.send([a], prepare=True).json()["delivery"]["id"])
        self.client.patch(f"{URL}{d.pk}/", {"devices": [str(b.pk)]}, format="json")
        self.assertEqual(self.lines(d)[0]["text"], "1 device added; 1 device taken out")

    def test_by_hand_and_deleted(self):
        a, b, c = (self.device(n) for n in "abc")
        with self.captureOnCommitCallbacks(execute=True):
            d = self.sent([a, b, c])
        for x in (a, b, c):
            x.refresh_from_db()
        a.site = self.south
        a.save()
        self.client.patch(f"/api/devices/{b.pk}/", {"status_id": str(self.live.pk)},
                          format="json")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.delete(f"/api/devices/{c.pk}/")
        said = [t for k, t in self.said(d) if k not in ("told", "sent")]
        self.assertEqual(said, ["a taken out", "b received. Partly delivered.", "c taken out"])
        self.assertEqual(self.lines(d)[0]["comment"], "Deleted.")

    def test_overdue_once(self):
        d = self.goes("a", expected_on=(timezone.localdate() - timedelta(days=1)).isoformat())
        for _ in range(2):
            tell_late()
        self.assertEqual([k for k, _t in self.said(d)].count("late"), 1)

    def test_notes(self):
        north = self.local_it("north-it", self.north)
        d = self.goes("a")
        self.login(north)
        r = self.client.post("/api/journal/", {
            "object_type": "deliveries.delivery", "object_id": str(d.pk), "kind": "info",
            "comments": "The lift is broken"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        note = self.lines(d)[0]
        self.assertEqual((note["kind"], note["comment"], note["note"]["can_edit"]),
                         ("note", "The lift is broken", True))
        hq = self.local_it("hq-it", self.hq)
        self.assertFalse(self.lines(d, hq)[0]["note"]["can_edit"])
        # Not said twice: Danbyte's own lines are not notes.
        self.assertEqual(JournalEntry.objects.filter(object_id=str(d.pk)).count(), 1)


class ToldTests(_Activity):
    def told(self, d, user=None):
        return next(x for x in self.lines(d, user) if x["kind"] == "told")

    def test_each_one_and_what_became_of_the_mail(self):
        self.local_it("north-it", self.north)
        self.local_it("bare", self.north, email=False)
        quiet = self.local_it("quiet", self.north)
        quiet.profile.prefs = {"notify_deliveries": False}
        quiet.profile.save()
        row = SiteSettings.for_site(self.north)
        row.delivery_mailbox = "goods@x.test"
        row.save()
        line = self.told(self.goes("a"))
        self.assertEqual(line["text"], "3 people and the shared mailbox told that it was sent. "
                                       "2 emails sent, 2 not sent.")
        self.assertEqual({(t["name"], t["bell"], t["mail"], t["address"])
                          for t in line["told"]}, {
            ("north-it", True, "sent", "north-it@x.test"), ("bare", True, "no_address", ""),
            ("quiet", True, "turned_off", "quiet@x.test"),
            ("The shared mailbox of North", False, "sent", "goods@x.test")})
        self.assertFalse(line["failed"])
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError):
            line = self.told(self.goes("b"))
        self.assertTrue(line["text"].endswith(" 2 emails failed, 2 not sent."), line["text"])

    def test_one_person_is_named_and_a_failure_is_said(self):
        self.local_it("north-it", self.north)
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError):
            line = self.told(self.goes("a"))
        self.assertEqual((line["text"], line["failed"]),
                         ("north-it told that it was sent. Email failed.", True))

    def test_printed_is_not_sent(self):
        self.local_it("north-it", self.north)
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"):
            line = self.told(self.goes("a"))
        self.assertEqual(line["told"][0]["mail"], "no_server")

    def test_an_address_only_for_who_may_see_it(self):
        north = self.local_it("north-it", self.north)
        row = SiteSettings.for_site(self.north)
        row.delivery_mailbox = "goods@x.test"
        row.save()
        d = self.goes("a")
        hq = self.local_it("hq-it", self.hq, silo=True)
        self.assertEqual([t["address"] for t in self.told(d, hq)["told"]], ["", ""])
        self.assertEqual({t["address"] for t in self.told(d, north)["told"]},
                         {"", "goods@x.test"})

    def test_the_account_goes_and_so_does_the_address(self):
        north = self.local_it("north-it", self.north)
        d = self.goes("a")
        north.delete()
        e = DeliveryEvent.objects.get(kind="told")
        self.assertEqual((e.recipient, e.recipient_name, e.address), (None, "north-it", ""))
        self.assertIn("north-it", self.told(d)["text"])


class ReaderTests(_Activity):
    def test_both_sites_and_nobody_else(self):
        d = self.goes("a")
        for user in (self.local_it("hq-it", self.hq, silo=True),
                     self.local_it("north-it", self.north, silo=True)):
            self.assertEqual(self.said(d, user)[0][0], "sent")
        self.login(self.local_it("south-it", self.south, silo=True))
        self.assertEqual(self.client.get(f"{URL}{d.pk}/activity/").status_code, 404)
        far = User.objects.create_user("far")
        UserProfile.objects.create(user=far).tenants.add(self.other)
        self.client.force_login(far)
        self.assertEqual(self.client.get(f"{URL}{d.pk}/activity/").status_code, 403)

    def test_devices_the_reader_may_not_view_are_counted(self):
        d = self.goes("a", "secret")
        self.confirm(d, {"secret": ("damaged", "Wet")})
        reader = User.objects.create_user("reader")
        UserProfile.objects.create(user=reader).tenants.add(self.tenant)
        p = ObjectPermission.objects.create(name="r", object_types=["delivery"],
                                            actions=["view"])
        p.users.add(reader)
        p.tenants.add(self.tenant)
        for line in self.lines(d, reader):
            self.assertEqual(line["rows"], [])
            self.assertNotIn("secret", str(line))
            self.assertNotIn("Wet", str(line))
        line = next(x for x in self.lines(d, self.admin) if x["kind"] == "confirmed")
        self.assertEqual((line["text"], line["comment"]), ("secret damaged", "Wet"))

    def test_people_of_other_sites_stay_hidden(self):
        TenantSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"override_separation": True,
                                          "people_visibility": "site"})
        north = self.local_it("north-it", self.north, silo=True)
        other = self.local_it("other-it", self.north, silo=True)
        viewer = User.objects.create_user("southerner")
        UserProfile.objects.create(user=viewer).tenants.add(self.tenant)
        p = ObjectPermission.objects.create(name="d", object_types=["delivery"],
                                            actions=["view"])
        p.users.add(viewer)
        p.tenants.add(self.tenant)
        p.sites.add(self.hq)
        d = self.goes("a")
        got = str(self.lines(d, viewer))
        for u in (north, other):
            self.assertNotIn(u.username, got)
        self.assertIn("Another user", got)

    def test_constant_queries(self):
        few, many = self.goes("a"), self.goes(*[f"m{n}" for n in range(12)])
        for u in range(3):
            self.local_it(f"n{u}", self.north)
        counts = []
        for d in (few, many):
            with CaptureQueriesContext(connection, ) as q:
                self.lines(d)
            counts.append(len(q))
        self.assertEqual(*counts)

    def test_the_list_has_the_last_thing_done(self):
        d = self.goes("a")
        self.local_it("north-it", self.north)
        row = self.client.get(URL).json()["results"][0]
        self.assertEqual((row["id"], row["last_activity"]["label"], row["last_activity"]["by"]),
                         (str(d.pk), "Sent", "root"))


class PastTests(_Activity):
    def test_only_what_is_stored(self):
        self.local_it("north-it", self.north)
        d = self.goes("a", "b")
        self.client.patch(f"{URL}{d.pk}/", {"carrier": "UPS"}, format="json")
        self.confirm(d, {"a": ("missing", "Not in the box")})
        DeliveryEvent.objects.all().delete()
        JournalEntry.objects.create(  # as the release before wrote it
            tenant=self.tenant, object_type="deliveries.delivery", object_id=str(d.pk),
            created_by=self.admin, author_name="root", comments="Sent to North.")
        migrate = importlib.import_module("deliveries.migrations.0004_past_events").forwards
        for _ in range(2):
            migrate(django_apps, None)
        self.assertEqual(sorted(self.said(d)), sorted([
            ("sent", "2 devices from Head office to North"), ("told", "north-it told that it "
                                                                      "was sent."),
            ("changed", ""), ("confirmed", "a missing")]))
        told = next(x for x in self.lines(d) if x["kind"] == "told")
        self.assertEqual(told["told"][0]["mail"], "")
