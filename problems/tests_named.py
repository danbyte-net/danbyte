"""Who can be named with @, and what they get."""
from __future__ import annotations

import datetime as dt
import json

from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import (
    VRF,
    Cable,
    CableTermination,
    InstalledSoftware,
    Interface,
    Module,
    ModuleBay,
    ModuleType,
)
from audit.models import ChangeLogEntry
from core.models import Notification
from monitoring.models import Alert

from .models import Problem, ProblemPart
from .parts import HIDDEN
from .tests_base import P
from .tests_parts import PartsBase


class PeopleTests(PartsBase):
    def people(self, search="", user=None):
        self.login(user or self.tess)
        return [(p["username"], p["team"]) for p in self.get(
            f"{P}{self.problem.pk}/people/?search={search}")["results"]]

    def test_only_who_may_open_it_the_team_first(self):
        self.user("reader", types=["problem", "device"])
        self.user("blind", types=["problem"])  # may not view the device
        self.user("north", types=["problem", "device"], sites=[self.north])
        self.user("nobody", types=["*"])
        self.assertEqual(self.people(), [("bo", True), ("reader", False), ("root", False)])
        self.assertEqual(self.people("read"), [("reader", False)])
        self.assertEqual(self.people("uma"), [])

    def test_who_is_named_hears_of_it(self):
        self.user("blind", types=["problem"])
        self.note("@bo @blind @uma @nobody look at", self.eth)
        [m] = mail.outbox
        self.assertEqual(m.to, ["bo@example.com"])
        self.assertIn(f"/monitoring/problems/{self.problem.pk}", m.body)
        self.assertEqual(Notification.objects.filter(title__contains="mentioned").get().user,
                         self.bo_user)
        self.problem.refresh_from_db()
        self.assertEqual((self.problem.status, self.problem.taken_by), (Problem.NEW, None))

    def test_the_preference(self):
        self.login(self.bo_user)
        self.client.put("/api/me/prefs/", {"notify_problems": False}, format="json")
        self.note("@bo")
        self.assertEqual(mail.outbox, [])
        self.assertTrue(Notification.objects.filter(user=self.bo_user).exists())

    def test_mail_and_bell(self):
        self.suspect(self.far_eth)
        self.note("Look at", self.far_eth, "on", self.far, "@tess @bo @uma")
        self.act("solve", text="Fixed", at_fault=[str(ProblemPart.objects.get(suspected=True).pk)])
        text = "\n".join(str(m.message()) + m.body for m in mail.outbox)
        self.leaks(text)
        self.leaks(list(Notification.objects.exclude(user=self.admin).values("title", "body")))
        self.assertIn(HIDDEN, mail.outbox[0].body)

    def test_the_reporter_cant_ask(self):
        self.login(self.uma)
        self.assertEqual(self.client.get(f"{P}{self.problem.pk}/people/").status_code, 404)
