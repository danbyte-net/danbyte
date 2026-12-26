"""The job that writes down who was on call (oncall.turns), and the demo data."""
from __future__ import annotations

import datetime as dt
import threading

from django.core.management import call_command
from django.db import connection, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from auth_api.builtin_groups import ensure_builtin_groups
from core.models import Tenant

from . import roster, turns
from .models import OnCallAbsence, OnCallShift, OnCallTeam, OnCallTurn
from .tests_api import Base

HOUR = dt.timedelta(hours=1)


class RecordTests(Base):
    def setUp(self):
        super().setUp()
        self.now = timezone.now().replace(second=0, microsecond=0)
        self.network = self.team(members=[self.anna, self.bo])
        OnCallTeam.objects.update(created_at=self.now - HOUR)

    def test_twice_in_a_minute_writes_once(self):
        first = turns.record(self.now)
        rows = list(OnCallTurn.objects.values())
        self.assertEqual((first["teams"], first["failed"]), (1, 0))
        self.assertGreaterEqual(len(rows), 1)
        self.assertEqual(turns.record(self.now)["changes"], 0)
        self.assertEqual(turns.record(self.now + dt.timedelta(seconds=30))["changes"], 0)
        self.assertEqual(list(OnCallTurn.objects.values()), rows)

    def test_a_row_grows_and_a_change_makes_a_new_one(self):
        self.network.rotations.all().delete()
        shift = self.shift(self.network, self.anna)
        OnCallShift.objects.update(start=self.now - 5 * HOUR, end=self.now + 5 * HOUR)
        turns.record(self.now)
        turns.record(self.now + 2 * HOUR)
        row = OnCallTurn.objects.get()
        self.assertEqual((row.start, row.end, row.contact_name, row.source, row.shift_id),
                         (self.now - HOUR, self.now + 2 * HOUR, "Anna", "shift", shift.pk))
        # The job stood still over the end of the shift: no hole.
        turns.record(self.now + 9 * HOUR)
        self.assertEqual(
            [(r.start, r.end, r.state, r.reason) for r in OnCallTurn.objects.all()],
            [(self.now - HOUR, self.now + 5 * HOUR, "on", ""),
             (self.now + 5 * HOUR, self.now + 9 * HOUR, "gap", "nobody")])

    def test_the_past_stays_when_the_rules_change(self):
        turns.record(self.now)
        kept = [(r.start, r.contact_name) for r in OnCallTurn.objects.all()]
        self.network.rotations.all().delete()
        teams = OnCallTeam.objects.all()
        start, end = self.now - HOUR, self.now + HOUR
        found, spans = roster.spans(teams, start, end, self.now)
        spans = spans[self.network.pk]
        self.assertEqual([(s.start, roster.named(found, s.contact)["name"]) for s in spans[:-1]], kept)
        self.assertEqual((spans[-1].start, spans[-1].reason, spans[-1].end), (self.now, "nobody", end))

    def test_a_tenant_that_is_turned_off_is_left_out(self):
        self.team("Theirs", tenant=self.other, members=[self.foreign])
        OnCallTeam.objects.update(created_at=self.now - HOUR)
        Tenant.objects.filter(pk=self.other.pk).update(is_active=False)
        turns.record(self.now)
        self.assertEqual({t.team for t in OnCallTurn.objects.all()}, {self.network})

    def test_the_command(self):
        call_command("oncall_turns", verbosity=0, stdout=open("/dev/null", "w"))
        self.assertTrue(OnCallTurn.objects.exists())


class TwoWorkersTests(TransactionTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        ensure_builtin_groups()

    def test_a_second_worker_leaves_the_teams_to_the_first(self):
        base = Base("setUp")
        from api.models import Contact
        from core.models import Organization

        org = Organization.objects.create(name="O", slug="o")
        base.boss = None
        base.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        anna = Contact.objects.create(tenant=base.tenant, name="Anna", email="a@example.com")
        team = base.team(members=[anna], fallback=anna)
        now = timezone.now().replace(second=0, microsecond=0)
        OnCallTeam.objects.update(created_at=now - HOUR)
        got = []

        def second():
            try:
                got.append(turns.record(now))
            finally:
                connection.close()

        with transaction.atomic():
            turns.record(now)
            worker = threading.Thread(target=second)
            worker.start()
            worker.join(20)
            self.assertFalse(worker.is_alive())
        self.assertEqual((got[0]["changes"], got[0]["failed"]), (0, 0))
        turns.record(now)
        self.assertEqual(OnCallTurn.objects.filter(team=team).count(), 1)


class DemoTests(Base):
    def test_one_gap_one_cover_one_person_away(self):
        from .demo import seed

        self.assertEqual((seed(self.tenant), seed(self.tenant)), (3, 0))
        self.assertEqual([t["name"] for t in self.get("/api/oncall/teams/")["results"]],
                         ["Network", "OT", "Servers"])
        gaps = self.get("/api/oncall/gaps/?days=30")
        self.assertEqual([(g["team"]["name"], g["reason"], g["contact"]["name"]) for g in gaps],
                         [("OT", "away", "Per Dahl")])
        self.assertEqual(OnCallShift.objects.filter(is_cover=True).count(), 1)
        self.assertEqual(OnCallAbsence.objects.count(), 1)
