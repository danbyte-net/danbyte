"""One set, one state, and the way back or forward: undoing a merged set and
merging it again, any number of times."""
from __future__ import annotations

import importlib

from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase
from django.utils import timezone

from api.models import IPAddress, IPRole, Prefix, Site
from core.models import Organization, Tenant

from .models import ChangeSet
from .tests_change_set_approval import _Approval
from .tests_undo import _Undo


class RoundTests(_Undo):
    def setUp(self):
        super().setUp()
        self.set.name = "wewe"
        self.set.save()
        self.role = IPRole.objects.create(tenant=self.tenant, name="Loopback", slug="loopback")
        self.delete(f"/api/ip-roles/{self.role.pk}/")
        self.go()

    def there(self):
        return IPRole.objects.filter(pk=self.role.pk).exists()

    def listed(self, state=""):
        rows = self.client.get("/api/change-sets/", {"state": state} if state else {}).json()
        return [(r["name"], r["state_label"]) for r in rows["results"]]

    def test_three_times_over(self):
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.1", prefix=Prefix.objects.create(
                tenant=self.tenant, cidr="10.0.0.0/24"))
        for n in range(3):
            self.assertEqual((self.detail()["state"], self.there()), ("merged", False))
            undo = self.undo()
            self.assertEqual((undo.name, undo.redo), ("Undo wewe", False))
            self.assertEqual(self.rows(undo)["in_words"],
                             ["Brings back the IP role Loopback."])
            self.go(undo)
            got = self.detail()
            self.assertEqual((got["state"], got["undone_by_username"], self.there()),
                             ("undone", "admin", True))
            self.assertEqual((got["undo"]["redo"], got["undo"]["blocked"]), (True, ""))
            # Used and let go in between: no trace of that stands in the way.
            IPAddress.objects.filter(pk=ip.pk).update(role=self.role)
            IPAddress.objects.filter(pk=ip.pk).update(role=None)
            again = self.undo()
            self.assertEqual((again.name, again.redo), ("Merge wewe again", True))
            self.assertEqual(self.rows(again)["in_words"], ["Deletes the IP role Loopback."])
            self.go(again)
            self.assertEqual(len(self.rows()["events"]), 2 * n + 3)
        self.assertEqual([e["kind"] for e in self.rows()["events"]],
                         ["merged_again", "undone"] * 3 + ["merged"])
        # One row, whatever was done to it.
        self.assertEqual(self.listed(), [("wewe", "Merged")])

    def test_one_round_at_a_time_and_found_while_it_waits(self):
        undo = self.undo()
        self.assertEqual(self.undo().pk, undo.pk)
        self.assertEqual(self.detail()["undo"]["open"]["name"], "Undo wewe")
        self.assertEqual(self.listed("open"), [("Undo wewe", "Open")])
        self.go(undo)
        self.assertEqual(self.listed(), [("wewe", "Undone")])
        self.assertEqual((self.listed("undone"), self.listed("merged")),
                         ([("wewe", "Undone")], []))
        got = self.detail(undo)
        self.assertEqual((got["undo"], got["state_label"], got["origin"]["name"]),
                         (None, "Done", "wewe"))
        self.undo(undo, status=400)

    def test_a_closed_round_does_not_come_back_late(self):
        first = self.undo()
        self.client.post(f"/api/change-sets/{first.pk}/close/")
        self.assertEqual(self.listed(), [("wewe", "Merged")])
        self.go(self.undo())
        r = self.client.post(f"/api/change-sets/{first.pk}/reopen/")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("went on without", str(r.json()))

    def test_somebody_edits_it_in_between(self):
        self.go(self.undo())
        IPRole.objects.filter(pk=self.role.pk).update(description="in use")
        again = self.undo()
        row = self.rows(again)["changes"][0]
        self.assertEqual([(c["label"], c["live"]) for c in row["conflicts"]],
                         [("Description", "in use")])
        self.assertEqual(self.detail()["state"], "undone")
        self.settle(again, row, "mine")
        self.go(again)
        self.assertFalse(self.there())
        # What comes back is the object as it was last.
        self.go(self.undo())
        self.assertEqual(IPRole.objects.get(pk=self.role.pk).description, "in use")

    def test_in_words_when_there_are_many(self):
        cs = ChangeSet.objects.create(tenant=self.tenant, name="Many", created_by=self.admin)
        for n in range(4):
            self.post("/api/sites/", {"name": f"S{n}"}, cs=cs)
        site = Site.objects.create(tenant=self.tenant, name="HQ")
        self.patch(f"/api/sites/{site.pk}/", {"description": "x", "location": "y"}, cs=cs)
        self.go(cs)
        self.assertEqual(self.rows(self.undo(cs))["in_words"],
                         ["Deletes 4 sites.", "Changes back 2 fields on HQ."])


class RoundApprovalTests(_Approval):
    """The tenant asks for a second person: for every round."""

    TYPES = (*_Approval.TYPES, "iprole")

    def test_every_round_is_approved(self):
        role = IPRole.objects.create(tenant=self.tenant, name="Loopback", slug="loopback")
        self.delete(f"/api/ip-roles/{role.pk}/")
        origin = self.set

        def merged():
            self.assertEqual(self.merge(self.token(), status=409)["code"], "not_approved")
            self.approved()
            self.as_user(self.anna)
            self.merge(self.token())

        self.review()
        merged()
        for there in (True, False, True):
            self.assertEqual(IPRole.objects.filter(pk=role.pk).exists(), not there)
            r = self.client.post(f"/api/change-sets/{origin.pk}/undo/")
            self.assertEqual(r.status_code, 201, r.content)
            self.set = ChangeSet.objects.get(pk=r.json()["id"])
            merged()
            self.assertEqual(IPRole.objects.filter(pk=role.pk).exists(), there)


class OldChainTests(TestCase):
    """What the first version left: "Undo Undo wewe", each undoing the last."""

    def test_the_chain_becomes_rounds(self):
        migration = importlib.import_module("planning.migrations.0018_undo_rounds")
        old = MigrationLoader(connection).project_state(("planning", "0018_undo_rounds")).apps
        tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        now, sets, last = timezone.now(), [], None
        for n in range(5):
            last = ChangeSet.objects.create(
                tenant=tenant, name="Undo " * n + "wewe", undoes=last,
                state="merged" if n < 4 else "open",
                merged_at=now + timezone.timedelta(minutes=n) if n < 4 else None)
            sets.append(last)
        migration.into_rounds(old, None)
        for cs in sets:
            cs.refresh_from_db()
        self.assertEqual([(cs.name, cs.redo, cs.origin_id) for cs in sets], [
            ("wewe", False, None),
            ("Undo wewe", False, sets[0].pk), ("Merge wewe again", True, sets[0].pk),
            ("Undo wewe", False, sets[0].pk), ("Merge wewe again", True, sets[0].pk)])
        self.assertEqual(sets[0].undone_at, sets[3].merged_at)
        migration.into_rounds(old, None)
        sets[4].refresh_from_db()
        self.assertEqual(sets[4].name, "Merge wewe again")
