"""Taking over from the person on call, and giving it back (oncall.takeover)."""
from __future__ import annotations

import datetime as dt
from unittest import mock

from django.utils import timezone

from api.models import Contact
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission

from . import steps
from .models import AlertDelivery, OnCallAbsence, OnCallShift
from .tests_api import Base, T

VIEW = (["oncallteam"], ["view"], [])
HOUR = dt.timedelta(hours=1)


class TakeOverTests(Base):
    def setUp(self):
        super().setUp()
        self.first = self.anna
        self.net = self.team(members=[self.anna, self.bo])
        now = self.now()
        if now["contact"]["name"] != "Anna":
            self.first, self.bo = self.bo, self.anna
        self.turn_end = now["next"]["start"]
        self.user = self.person("mate", VIEW)
        Contact.objects.filter(pk=self.bo.pk).update(user=self.user)
        self.bo.refresh_from_db()

    def now(self):
        return self.get(f"{T}{self.net.pk}/")["now"]

    def take(self, want=200, **data):
        return self.post(f"{T}{self.net.pk}/take-over/", want, **data)

    def back(self, want=200):
        return self.post(f"{T}{self.net.pk}/give-back/", want)

    def test_somebody_of_the_team_for_themselves_and_back(self):
        self.login(self.user)
        before = self.now()
        self.assertTrue(before["can_take_over"])
        self.assertFalse(before["can_give_back"])
        now = self.take(instead_of_id=str(self.first.pk), note="Asked me")
        self.assertEqual(now["contact"]["id"], str(self.bo.pk))
        self.assertEqual(now["cover"]["instead_of"]["id"], str(self.first.pk))
        self.assertFalse(now["can_take_over"])
        self.assertTrue(now["can_give_back"])
        shift = OnCallShift.objects.get()
        self.assertTrue(shift.is_cover)
        self.assertEqual(shift.end.isoformat(), dt.datetime.fromisoformat(self.turn_end).isoformat())
        self.assertEqual(shift.note, "Asked me")
        self.assertEqual(self.back()["contact"]["id"], str(self.first.pk))
        self.back(400)
        log = ChangeLogEntry.objects.filter(object_id=str(self.net.pk), user=self.user)
        self.assertEqual(log.count(), 2)

    def test_one_that_ran_keeps_its_time(self):
        self.login(self.user)
        self.take()
        OnCallShift.objects.update(start=timezone.now() - HOUR)
        self.back()
        self.assertLessEqual(OnCallShift.objects.get().end, timezone.now())
        self.assertEqual(self.now()["contact"]["id"], str(self.first.pk))

    def test_the_one_relieved_takes_it_back(self):
        user = self.person("first", VIEW)
        Contact.objects.filter(pk=self.first.pk).update(user=user)
        self.login(self.user)
        self.take()
        self.login(user)
        self.assertTrue(self.now()["can_give_back"])
        self.assertEqual(self.back()["contact"]["id"], str(self.first.pk))

    def test_without_the_right_no_more_than_that(self):
        self.login(self.user)
        self.take(403, contact_id=str(self.boss.pk))
        late = dt.datetime.fromisoformat(self.turn_end) + HOUR
        self.assertIn("until", self.take(400, until=late.isoformat()))
        self.assertIn("until", self.take(400, until=(timezone.now() - HOUR).isoformat()))
        self.assertFalse(OnCallShift.objects.exists())

    def test_nobody_from_outside(self):
        self.login(self.person("stranger", VIEW))
        self.assertFalse(self.now()["can_take_over"])
        self.take(403)
        Contact.objects.create(tenant=self.tenant, name="S", email="s@example.com",
                               user=self.person("other", VIEW))
        self.login(self.person("nothing"))
        self.take(403)
        self.login(self.user)
        self.take()
        self.login(self.person("third", VIEW))
        self.back(403)
        ObjectPermission.objects.all().delete()
        self.login(self.user)
        self.back(403)

    def test_an_old_shift_makes_nobody_part_of_the_team(self):
        user = self.person("past", VIEW)
        self.shift(self.net, self.contact("Past", user=user), start=-3, end=-2)
        self.login(user)
        self.assertFalse(self.now()["can_take_over"])
        self.take(403)

    def test_with_the_right_anybody_for_longer(self):
        until = dt.datetime.fromisoformat(self.turn_end) + 48 * HOUR
        now = self.take(contact_id=str(self.boss.pk), until=until.isoformat())
        self.assertEqual(now["contact"]["name"], "Boss")
        self.assertEqual(OnCallShift.objects.get().end, until.replace(second=0, microsecond=0))
        self.assertIn("contact_id", self.take(400, contact_id=str(self.boss.pk)))
        self.assertIn("contact_id", self.take(400, contact_id=str(self.foreign.pk)))

    def test_somebody_else_was_faster(self):
        self.take(contact_id=str(self.boss.pk))
        self.login(self.user)
        self.assertIn("Boss is on call now", str(self.take(400, instead_of_id=str(self.first.pk))))

    def test_only_who_can_be_reached(self):
        nobody = self.contact("Mute", email="")
        self.assertIn("contact_id", self.take(400, contact_id=str(nobody.pk)))
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.boss,
                                     start=timezone.now() - HOUR, end=timezone.now() + HOUR)
        self.assertIn("contact_id", self.take(400, contact_id=str(self.boss.pk)))

    def test_fills_a_gap_and_not_the_closed_hours(self):
        self.net.rotations.all().delete()
        self.assertIn("until", self.take(400, contact_id=str(self.bo.pk)))
        soon = (timezone.now() + HOUR).isoformat()
        self.assertEqual(self.take(contact_id=str(self.bo.pk), until=soon)["state"], "on")
        self.back()
        day = str((timezone.now().weekday() + 3) % 7)
        self.net.hours = {day: [["08:00", "09:00"]]}
        self.net.save()
        self.assertFalse(self.now()["can_take_over"])
        self.take(400, contact_id=str(self.bo.pk), until=soon)

    def test_not_a_team_of_another_tenant(self):
        far = self.team("Far", tenant=self.other, members=[self.foreign])
        self.post(f"{T}{far.pk}/take-over/", 404)
        self.post(f"{T}{far.pk}/give-back/", 404)

    def test_mails_the_others(self):
        with mock.patch.object(steps, "mail_on", return_value=True), \
                mock.patch.object(steps, "teams_with_mail",
                                  return_value=type(self.net).objects.all()):
            self.login(self.user)
            self.take()
            self.assertEqual(self.told(), [self.first.name])
            self.login(self.admin)
            AlertDelivery.objects.all().delete()
            self.back()
            self.assertEqual(self.told(), sorted([self.first.name, self.bo.name]))

    def told(self):
        return sorted(AlertDelivery.objects.filter(reason="changed", status="queued")
                      .values_list("contact_name", flat=True))
