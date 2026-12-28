"""On-call over the API: tenants, rights, what is refused, and the queries."""
from __future__ import annotations

import datetime as dt

from django.contrib.auth.models import User
from django.db import connection
from django.db.models.deletion import ProtectedError
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Contact, Site
from audit.models import ChangeLogEntry
from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from core.models import Organization, Tenant, TenantSettings
from monitoring.models import HolidayCalendar

from . import turns
from .models import (
    OnCallAbsence,
    OnCallMember,
    OnCallRotation,
    OnCallShift,
    OnCallTeam,
    OnCallTurn,
)

T = "/api/oncall/teams/"
R = "/api/oncall/rotations/"
S = "/api/oncall/shifts/"
A = "/api/oncall/absences/"


class Base(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=self.org, name="T", slug="t")
        self.other = Tenant.objects.create(org=self.org, name="X", slug="x")
        self.anna, self.bo, self.boss = (
            self.contact(n) for n in ("Anna", "Bo", "Boss"))
        self.foreign = self.contact("Foreign", tenant=self.other)
        self.admin = User.objects.create_superuser("root", password="x")
        self.login(self.admin)

    def contact(self, name, tenant=None, **kw):
        kw.setdefault("email", f"{name.lower().replace(' ', '')}@example.com")
        return Contact.objects.create(tenant=tenant or self.tenant, name=name, phone="123", **kw)

    def login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).pk)
        s.save()

    def person(self, name, *grants):
        """An account with ``(types, actions, sites)`` grants."""
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u, role="custom").tenants.add(self.tenant)
        for types, actions, sites in grants:
            p = ObjectPermission.objects.create(
                name=f"{name} {types}", object_types=types, actions=actions)
            p.tenants.set([self.tenant])
            p.sites.set(sites)
            p.users.add(u)
        return u

    def team(self, name="Network", tenant=None, members=None, **kw):
        tenant = tenant or self.tenant
        kw.setdefault("fallback", self.boss if tenant == self.tenant else self.foreign)
        kw.setdefault("timezone", "Europe/Copenhagen")
        team = OnCallTeam.objects.create(tenant=tenant, name=name, **kw)
        if members:
            self.rotation(team, *members)
        return team

    def rotation(self, team, *members, first=None, **kw):
        r = OnCallRotation.objects.create(
            tenant=team.tenant, team=team,
            starts_on=first or timezone.now().date() - dt.timedelta(days=20), **kw)
        for n, c in enumerate(members):
            c, standby = c if isinstance(c, tuple) else (c, None)
            OnCallMember.objects.create(rotation=r, contact=c, position=n, standby=standby)
        return r

    def shift(self, team, contact, start=1, end=2, **kw):
        now = timezone.now()
        return OnCallShift.objects.create(
            tenant=team.tenant, team=team, contact=contact, start=now + dt.timedelta(days=start),
            end=now + dt.timedelta(days=end), **kw)

    def post(self, url, want=201, **data):
        r = self.client.post(url, data, format="json")
        self.assertEqual(r.status_code, want, r.content)
        return r.json()

    def patch(self, url, want=200, **data):
        r = self.client.patch(url, data, format="json")
        self.assertEqual(r.status_code, want, r.content)
        return r.json()

    def get(self, url, want=200):
        r = self.client.get(url)
        self.assertEqual(r.status_code, want, r.content)
        return r.json()


class WriteTests(Base):
    def test_a_team_with_a_rotation(self):
        got = self.post(T, name="Network", color="#2563eb", fallback_id=str(self.boss.pk),
                        timezone="Europe/Copenhagen")
        self.assertEqual(got["fallback"], {
            "id": str(self.boss.pk), "name": "Boss", "phone": "123",
            "email": "boss@example.com", "user_id": None,
            "account_off": False, "avatar": None})
        self.assertEqual((got["step_minutes"], got["outside_hours"], got["site"], got["second"],
                          got["rotations"]), (15, "wait", None, None, []))
        self.assertEqual((got["now"]["state"], got["now"]["reason"]), ("gap", "nobody"))
        first = timezone.now().date() - dt.timedelta(days=3)
        turn = self.post(R, team_id=got["id"], starts_on=str(first), turn_days=7,
                         handover_time="08:00", member_ids=[str(self.bo.pk), str(self.anna.pk)])
        self.assertEqual(turn["handover_time"], "08:00")
        self.assertEqual([m["name"] for m in turn["members"]], ["Bo", "Anna"])
        got = self.get(f"{T}{got['id']}/")
        self.assertEqual((got["now"]["state"], got["now"]["contact"]["name"],
                          got["now"]["next"]["contact"]["name"]), ("on", "Bo", "Anna"))
        self.assertEqual(self.get(T)["results"][0]["now"]["contact"]["name"], "Bo")
        turn = self.patch(f"{R}{turn['id']}/", member_ids=[str(self.anna.pk)])
        self.assertEqual([m["name"] for m in turn["members"]], ["Anna"])
        # Its own history tells what changed in it.
        said = ChangeLogEntry.objects.filter(object_type="oncall.oncallteam", action="update")
        self.assertEqual([list(e.changes) for e in said], [["rotation"], ["rotation"]])
        self.assertIn("Bo, Anna", said.order_by("timestamp").last().changes["rotation"]["old"])

    def test_day_and_night_beside_each_other(self):
        team = self.team()
        first, anna, bo = str(timezone.now().date() - dt.timedelta(days=3)), self.anna, self.bo
        every = lambda *spans: {str(d): [list(s) for s in spans] for d in range(7)}  # noqa: E731
        day = self.post(R, team_id=str(team.pk), name="Day", starts_on=first, turn_days=7,
                        hours=every(("08:00", "20:00")), member_ids=[str(anna.pk)])
        night = self.post(R, team_id=str(team.pk), name=" Night ", starts_on=first, turn_days=7,
                          hours=every(("00:00", "08:00"), ("20:00", "24:00")),
                          member_ids=[str(bo.pk)])
        self.assertEqual((day["name"], night["name"]), ("Day", "Night"))
        q = f"?from={first}&to={timezone.now().date() + dt.timedelta(days=3)}"
        rules = [s for s in self.get(f"/api/oncall/schedule/{q}")["spans"] if s["state"] == "on"]
        self.assertEqual({(s["rotation"], s["contact"]["name"]) for s in rules},
                         {("Day", "Anna"), ("Night", "Bo")})
        self.assertIn(self.get(f"{T}{team.pk}/")["now"]["rotation"], ("Day", "Night"))
        # Another day: the same rotation in a new order, whatever its case.
        later = str(timezone.now().date() + dt.timedelta(days=5))
        new = self.post(R, team_id=str(team.pk), name="night", starts_on=later,
                        member_ids=[str(anna.pk)])
        self.assertEqual(new["name"], "Night")
        self.assertIn("starts_on", self.post(R, 400, team_id=str(team.pk), name="Night",
                                             starts_on=later, member_ids=[str(anna.pk)]))
        self.assertIn("hours", self.post(R, 400, team_id=str(team.pk), name="X", starts_on=first,
                                         hours={"9": []}, member_ids=[str(anna.pk)]))
        # A new name goes to all of it, and never to that of another.
        turns.record()
        self.assertIn("name", self.patch(f"{R}{night['id']}/", 400, name="day"))
        self.patch(f"{R}{night['id']}/", name="Late")
        self.assertEqual(sorted(team.rotations.values_list("name", flat=True)),
                         ["Day", "Late", "Late"])
        self.assertFalse(OnCallTurn.objects.filter(rotation="Night").exists())

    def test_a_person_is_held_by_the_rotation_that_still_counts(self):
        """A newer order of the day frees nobody who has the nights."""
        team, long_ago = self.team(), timezone.now().date() - dt.timedelta(days=30)
        self.rotation(team, self.anna, first=long_ago, name="Night")
        self.rotation(team, self.bo, first=long_ago + dt.timedelta(days=9), name="Day")
        with self.assertRaises(ProtectedError):
            self.anna.delete()
        self.rotation(team, self.bo, first=long_ago + dt.timedelta(days=9), name="Night")
        self.anna.delete()

    def test_holidays(self):
        today = timezone.now().date()
        theirs = HolidayCalendar.objects.create(tenant=self.other, name="Theirs")
        ours = HolidayCalendar.objects.create(tenant=self.tenant, name="Denmark", dates=[
            {"date": str(today), "name": "Midsummer"}])
        team = self.team(timezone="UTC")
        self.patch(f"{T}{team.pk}/", 400, holiday_calendar_id=str(theirs.pk))
        got = self.patch(f"{T}{team.pk}/", holiday_calendar_id=str(ours.pk))
        self.assertEqual(got["holiday_calendar"], {"id": str(ours.pk), "name": "Denmark"})
        found = self.get(f"/api/oncall/schedule/?from={today}&to={today}")["holidays"]
        self.assertEqual(found, [
            {"date": str(today), "name": "Midsummer", "team_ids": [str(team.pk)]}])
        ours.delete()
        self.assertIsNone(self.get(f"{T}{team.pk}/")["holiday_calendar"])

    def test_what_is_refused_says_what_to_do(self):
        team = self.team(members=[self.anna])
        row = team.rotations.get()
        boss, anna = str(self.boss.pk), str(self.anna.pk)
        for data, field in (
            ({"name": "A"}, "fallback_id"),
            ({"name": "network ", "fallback_id": boss}, "name"),
            ({"name": "A", "fallback_id": boss, "timezone": "Mars/Base"}, "timezone"),
            ({"name": "A", "fallback_id": boss, "color": "red"}, "color"),
            ({"name": "A", "fallback_id": boss, "hours": {"9": [["08:00", "09:00"]]}}, "hours"),
            ({"name": "A", "fallback_id": boss, "step_minutes": 0}, "step_minutes"),
        ):
            self.assertIn(field, self.post(T, 400, **data))
        ok = {"team_id": str(team.pk), "starts_on": "2027-01-01", "member_ids": [anna]}
        for change, field in (
            ({"member_ids": []}, "member_ids"),
            ({"member_ids": [anna, anna]}, "member_ids"),
            ({"member_ids": [str(self.contact(f"P{n}").pk) for n in range(51)]}, "member_ids"),
            ({"turn_days": 0}, "turn_days"),
            ({"turn_days": 91}, "turn_days"),
            ({"starts_on": "9999-12-31"}, "starts_on"),
            ({"starts_on": str(row.starts_on)}, "starts_on"),
        ):
            self.assertIn(field, self.post(R, 400, **{**ok, **change}))
        self.assertIn("team_id", self.patch(f"{R}{row.pk}/", 400, team_id=str(self.team("B").pk)))
        period = {"start": "2027-01-02T10:00:00Z", "end": "2027-01-02T10:00:20Z"}
        self.assertIn("end", self.post(S, 400, team_id=str(team.pk), contact_id=anna, **period))
        self.assertIn("contact_id", self.post(S, 400, team_id=str(team.pk), **period))
        self.assertIn("cover_id", self.post(A, 400, contact_id=anna, cover_id=anna,
                                            start=period["start"], end="2027-01-03T10:00:00Z"))

    def test_shifts_and_absences_by_period(self):
        team = self.team()
        for day in (2, 5):
            self.post(S, team_id=str(team.pk), contact_id=str(self.anna.pk),
                      start=f"2027-01-0{day}T10:00:00Z", end=f"2027-01-0{day}T12:00:00Z")
            self.post(A, contact_id=str(self.anna.pk), start=f"2027-01-0{day}T10:00:00Z",
                      end=f"2027-01-0{day}T12:00:00Z")
        for url in (S, A):
            self.assertEqual(self.get(url)["count"], 2)
            self.assertEqual(self.get(f"{url}?from=2027-01-02&to=2027-01-02")["count"], 1)
            self.assertEqual(self.get(f"{url}?from=2027-01-03&to=2027-01-04")["count"], 0)
            self.assertEqual(self.get(f"{url}?from=2027-01-03")["count"], 1)
            self.get(f"{url}?from=soon", 400)
        self.assertEqual(self.get(f"{S}?team={team.pk}")["count"], 2)
        self.assertEqual(self.get(f"{A}?contact={self.bo.pk}")["count"], 0)
        self.get(f"{S}?team=x", 400)

    def test_a_cover_by_who_has_the_turn_is_refused(self):
        team = self.team(members=[self.anna])
        day = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        day += dt.timedelta(days=2)
        body = {"team_id": str(team.pk), "start": day.isoformat(), "is_cover": True,
                "end": (day + dt.timedelta(hours=6)).isoformat()}
        said = self.post(S, 400, contact_id=str(self.anna.pk), **body)
        self.assertEqual(said["contact_id"], ["Anna is on call in all of this time already."])
        cover = self.post(S, contact_id=str(self.bo.pk), note="Dentist", **body)
        url = f"{S}{cover['id']}/"
        # Nor by editing it, but its note can be changed.
        self.assertIn("contact_id", self.patch(url, 400, contact_id=str(self.anna.pk)))
        self.patch(url, note="Vacation")
        # Bo has it now, so Anna can take it back.
        self.post(S, contact_id=str(self.anna.pk), **body)

    def test_a_shift_is_in_the_history_of_its_team(self):
        team = self.team()
        row = self.post(S, team_id=str(team.pk), contact_id=str(self.anna.pk), is_cover=True,
                        start="2027-01-02T10:00:00Z", end="2027-01-02T12:00:00Z")
        self.assertEqual(self.client.delete(f"{S}{row['id']}/").status_code, 204)
        said = ChangeLogEntry.objects.filter(object_id=str(team.pk), action="update").order_by(
            "timestamp")
        line = "Anna, cover 2027-01-02 10:00 to 2027-01-02 12:00 UTC"
        self.assertEqual([e.changes["shift"] for e in said],
                         [{"old": None, "new": line}, {"old": line, "new": None}])

    def test_settings(self):
        url = "/api/tenant-settings/"
        got = self.get(url)
        self.assertEqual((got["oncall_badge"], got["oncall_badge_hide_empty"]), (True, False))
        self.assertFalse(self.get("/api/oncall/current/")["enabled"])  # no team yet
        self.team()
        self.assertTrue(self.get("/api/oncall/current/")["enabled"])
        r = self.client.put(url, {"oncall_badge": False, "oncall_badge_hide_empty": True},
                            format="json")
        self.assertEqual(r.status_code, 200, r.content)
        got = self.get("/api/oncall/current/")
        self.assertEqual((got["enabled"], got["hide_when_empty"]), (False, True))


class ContactGoneTests(Base):
    def refused(self, contact, name="Network"):
        r = self.client.delete(f"/api/contacts/{contact.pk}/")
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn(name, r.json()["detail"])
        self.assertTrue(Contact.objects.filter(pk=contact.pk).exists())

    def test_somebody_a_team_needs_stays(self):
        cy, di, ed = (self.contact(n) for n in ("Cy", "Di", "Ed"))
        team = self.team(members=[self.anna], second=cy)
        self.shift(team, di, is_cover=True)
        now = timezone.now()
        OnCallAbsence.objects.create(tenant=self.tenant, contact=self.anna, cover=ed, start=now,
                                     end=now + dt.timedelta(days=1))
        for who in (self.boss, self.anna, cy, di):
            self.refused(who, "on-call team Network")
        self.refused(ed, "time away")

    def test_the_past_holds_nobody(self):
        """Out of the rotation since last week, and an old shift."""
        team = self.team(members=[self.anna, self.bo])
        self.shift(team, self.anna, -5, -4)
        now = timezone.now()
        away = OnCallAbsence.objects.create(
            tenant=self.tenant, contact=self.bo, cover=self.anna,
            start=now - dt.timedelta(days=9), end=now - dt.timedelta(days=8))
        self.refused(self.anna)
        self.rotation(team, self.bo, first=now.date() - dt.timedelta(days=7))
        OnCallTurn.objects.create(
            tenant=self.tenant, team=team, contact=self.anna, contact_name="Anna", state="on",
            start=now - dt.timedelta(days=9), end=now - dt.timedelta(days=8))
        self.assertEqual(self.client.delete(f"/api/contacts/{self.anna.pk}/").status_code, 204)
        away.refresh_from_db()
        self.assertIsNone(away.cover)
        day = (now - dt.timedelta(days=9)).date()
        spans = self.get(f"/api/oncall/schedule/?from={day}&to={day}")["spans"]
        self.assertIn({"id": None, "name": "Anna", "phone": "", "email": "", "user_id": None,
                       "account_off": False, "avatar": None},
                      [s["contact"] for s in spans])

    def test_the_tenant_can_be_deleted(self):
        from core.tenant_delete import force_delete_tenant

        self.shift(self.team(members=[self.anna], second=self.bo), self.anna)
        with self.assertRaises(ProtectedError):
            self.anna.delete()
        force_delete_tenant(self.tenant)
        self.assertFalse(OnCallTeam.objects.exists())


class TenantTests(Base):
    def test_no_id_of_another_tenant_is_taken(self):
        team = self.team(members=[self.anna])
        theirs = self.team("Theirs", tenant=self.other, members=[self.foreign])
        site = Site.objects.create(tenant=self.other, name="Far")
        boss, anna, far = (str(c.pk) for c in (self.boss, self.anna, self.foreign))
        when = {"start": "2027-01-02T10:00:00Z", "end": "2027-01-02T12:00:00Z"}
        for url, good, bad in (
            (T, {"name": "A", "fallback_id": boss}, {"fallback_id": far}),
            (T, {"name": "A", "fallback_id": boss}, {"second_id": far}),
            (T, {"name": "A", "fallback_id": boss}, {"site_id": str(site.pk)}),
            (R, {"team_id": str(team.pk), "starts_on": "2027-01-01", "member_ids": [anna]},
             {"member_ids": [anna, far]}),
            (R, {"team_id": str(team.pk), "starts_on": "2027-01-01", "member_ids": [anna]},
             {"team_id": str(theirs.pk)}),
            (S, {"team_id": str(team.pk), "contact_id": anna, **when}, {"contact_id": far}),
            (S, {"team_id": str(team.pk), "contact_id": anna, **when}, {"team_id": str(theirs.pk)}),
            (A, {"contact_id": anna, **when}, {"contact_id": far}),
            (A, {"contact_id": anna, **when}, {"cover_id": far}),
        ):
            with self.subTest(url=url, bad=list(bad)):
                self.assertEqual(list(self.post(url, 400, **{**good, **bad})), list(bad))
                made = self.post(url, **good)
                self.assertEqual(list(self.patch(f"{url}{made['id']}/", 400, **bad)), list(bad))
                self.assertEqual(self.client.delete(f"{url}{made['id']}/").status_code, 204)

    def test_their_rows_are_not_there(self):
        theirs = self.team("Theirs", tenant=self.other, members=[self.foreign])
        shift = self.shift(theirs, self.foreign)
        away = OnCallAbsence.objects.create(
            tenant=self.other, contact=self.foreign, start=shift.start, end=shift.end)
        for url, row in ((T, theirs), (R, theirs.rotations.get()), (S, shift), (A, away)):
            self.assertEqual(self.get(url)["count"], 0)
            self.get(f"{url}{row.pk}/", 404)
            self.assertEqual(self.client.delete(f"{url}{row.pk}/").status_code, 404)
        for url, row in ((T, theirs), (A, away)):
            self.assertEqual(self.post(f"{url}bulk-delete/", 200, ids=[str(row.pk)])["deleted"], 0)
        day = timezone.now().date()
        self.assertEqual(self.get(f"/api/oncall/schedule/?from={day}&to={day}&team={theirs.pk}"),
                         {"teams": [], "spans": [], "holidays": []})
        self.assertEqual(self.get("/api/oncall/gaps/"), [])
        self.assertEqual(self.get("/api/oncall/current/")["teams"], [])

    def test_import(self):
        def load(slug, *rows):
            r = self.client.post(f"/api/io/{slug}/import/", {"rows": list(rows), "format": "json"},
                                 format="json")
            self.assertIn(r.status_code, (200, 201, 400), r.content)
            return r.json()

        load("oncallteam", {"name": "Bad", "fallback": "Foreign"})
        load("oncallteam", {"name": "Bad", "fallback": str(self.foreign.pk)})
        load("oncallteam", {"name": "Bad", "fallback": "Boss", "second": "Foreign"})
        self.assertFalse(OnCallTeam.objects.exists())
        said = load("oncallteam", {"name": "Good", "fallback": "Boss", "step_minutes": 20})
        self.assertEqual(OnCallTeam.objects.get().step_minutes, 20, said)
        when = {"start": "2027-01-02T10:00:00Z", "end": "2027-01-02T12:00:00Z"}
        load("oncallabsence", {"contact": "Foreign", **when})
        load("oncallabsence", {"contact": "Anna", "cover": str(self.foreign.pk), **when})
        self.assertFalse(OnCallAbsence.objects.exists())
        said = load("oncallabsence", {"contact": "Anna", "cover": "Bo", **when})
        self.assertEqual(OnCallAbsence.objects.get().cover, self.bo, said)


class RightsTests(Base):
    def test_who_is_on_call_reads_without_the_right_on_contacts(self):
        team = self.team(members=[self.anna])
        self.login(self.person("reader", (["oncallteam"], ["view"], [])))
        self.get("/api/contacts/", 403)
        self.assertEqual(self.get(f"{T}{team.pk}/")["now"]["contact"]["phone"], "123")
        self.assertEqual(self.get("/api/oncall/current/")["teams"][0]["contact"]["email"],
                         "anna@example.com")
        self.get(A, 403)
        self.patch(f"{T}{team.pk}/", 403, name="B")
        self.post(S, 403, team_id=str(team.pk), contact_id=str(self.anna.pk),
                  start="2027-01-02T10:00:00Z", end="2027-01-02T12:00:00Z")

    def test_nobody_reads_without_the_right(self):
        self.team(members=[self.anna])
        self.login(self.person("none", (["contact"], ["view"], [])))
        day = timezone.now().date()
        for url in (T, R, S, "/api/oncall/gaps/", "/api/oncall/current/",
                    f"/api/oncall/schedule/?from={day}&to={day}"):
            self.get(url, 403)
        self.client.logout()
        self.assertIn(self.client.get("/api/oncall/current/").status_code, (401, 403))

    def test_rotation_and_shift_are_a_change_of_the_team(self):
        team = self.team(members=[self.anna])
        when = {"start": "2027-01-02T10:00:00Z", "end": "2027-01-02T12:00:00Z"}
        self.login(self.person("planner", (["oncallteam"], ["view", "change"], [])))
        row = self.post(S, team_id=str(team.pk), contact_id=str(self.anna.pk), **when)
        self.assertEqual(self.client.delete(f"{S}{row['id']}/").status_code, 204)
        self.post(T, 403, name="B", fallback_id=str(self.anna.pk))
        self.assertEqual(self.client.delete(f"{T}{team.pk}/").status_code, 403)
        # Bo is in no team, and the planner may not see contacts.
        self.assertIn("contact_id", self.post(
            S, 400, team_id=str(team.pk), contact_id=str(self.bo.pk), **when))
        self.login(self.person("adder", (["oncallteam"], ["view", "add"], []),
                               (["contact"], ["view"], [])))
        self.post(S, 403, team_id=str(team.pk), contact_id=str(self.anna.pk), **when)

    def test_people_of_a_site_write_the_teams_of_their_site(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        a, b = (Site.objects.create(tenant=self.tenant, name=n) for n in "AB")
        mine, far, shared = (
            self.team(n, owning_site=s, members=[self.anna]) for n, s in (("Mine", a), ("Far", b), ("All", None)))
        self.login(self.person(
            "local", (["oncallteam", "contact", "site", "oncallabsence"],
                      ["view", "add", "change", "delete"], [a])))
        self.assertEqual([t["name"] for t in self.get(T)["results"]], ["All", "Mine"])
        self.assertEqual({t["name"] for t in self.get("/api/oncall/current/")["teams"]},
                         {"All", "Mine"})
        self.patch(f"{T}{mine.pk}/", description="x")
        self.patch(f"{T}{shared.pk}/", 404, description="x")
        self.patch(f"{T}{far.pk}/", 404, description="x")
        self.patch(f"{T}{mine.pk}/", 400, site_id=str(b.pk))
        self.patch(f"{T}{mine.pk}/", 403, site_id=None)
        made = self.post(T, name="New", fallback_id=str(self.boss.pk))
        self.assertEqual(made["site"], {"id": str(a.pk), "name": "A"})
        when = {"start": "2027-01-02T10:00:00Z", "end": "2027-01-02T12:00:00Z",
                "contact_id": str(self.anna.pk)}
        with self.subTest("two sites"):
            self.login(self.person("two", (["oncallteam", "contact"], ["view", "add"], [a, b])))
            data = {"name": "Two", "fallback_id": str(self.boss.pk)}
            self.assertIn("site_id", self.post(T, 400, **data))
            self.assertEqual(self.post(T, site_id=str(b.pk), **data)["site"]["name"], "B")
            self.login(User.objects.get(username="local"))
        for team, ok in ((mine, True), (shared, False), (far, False)):
            self.post(S, 201 if ok else 400, team_id=str(team.pk), **when)
            url = f"{R}{team.rotations.get().pk}/"
            self.patch(url, 200 if ok else 404, turn_days=3)
            self.assertEqual(self.client.delete(url).status_code, 204 if ok else 404)
        # Time away reaches the teams of every site.
        self.post(A, 403, **when)
        self.assertEqual(self.get(A)["count"], 0)

    def test_people_hidden_from_the_reader(self):
        """Hidden people read in a team, and nowhere else."""
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "people_visibility": "site"})
        a, b = (Site.objects.create(tenant=self.tenant, name=n) for n in "AB")
        zubo = self.person("zubo", (["*"], ["view"], [b]))
        contact = self.contact("Zubo", user=zubo)
        now = timezone.now()
        OnCallAbsence.objects.create(tenant=self.tenant, contact=contact, start=now,
                                     end=now + dt.timedelta(days=1))
        self.login(self.person(
            "ada", (["oncallteam", "oncallabsence", "contact"], ["view", "add", "change"], [a])))
        self.assertEqual(self.get(A)["count"], 0)
        self.assertIn("fallback_id", self.post(T, 400, name="Peek", fallback_id=str(contact.pk)))
        self.team(members=[contact])
        self.assertEqual(self.get(A)["count"], 1)

    def test_a_person_without_a_contact_gets_one(self):
        url = "/api/oncall/people/"
        cleo = self.person("cleo")
        stranger = User.objects.create_user("stranger", password="x")
        UserProfile.objects.create(user=stranger, role="custom").tenants.add(self.other)
        for bad in (stranger.pk, 0, 2**40, "x", None):
            self.assertIn("user_id", self.post(url, 400, user_id=bad))
        made = self.post(url, 200, user_id=cleo.pk)
        self.assertEqual(made, {"id": str(Contact.objects.get(user=cleo).pk), "name": "cleo"})
        self.assertEqual(self.post(url, 200, user_id=cleo.pk)["id"], made["id"])
        self.login(self.person("reader", (["oncallteam", "contact"], ["view"], [])))
        self.post(url, 403, user_id=cleo.pk)
        # May change teams, and may not add contacts.
        self.login(self.person("planner", (["oncallteam", "task"], ["view", "change"], [])))
        self.post(url, 403, user_id=self.person("dora").pk)
        self.assertFalse(Contact.objects.filter(name="dora").exists())

    def test_the_picker_says_whose_account_is_off(self):
        user = self.person("cleo")
        self.contact("Cleo", user=user)
        user.is_active = False
        user.save()
        rows = {c["name"]: c["account_off"] for c in self.get("/api/contacts/?picker=1")["results"]}
        self.assertEqual((rows["Cleo"], rows["Anna"]), (True, False))

    def test_an_api_token_reads_who_is_on_call(self):
        self.team(members=[self.anna])
        self.client.logout()
        user = self.person("bot", (["oncallteam"], ["view"], []))
        key = generate_api_key()
        ApiToken.objects.create(user=user, tenant=self.tenant, name="t",
                                key_hash=hash_api_key(key), prefix=key[:11])
        r = self.client.get("/api/oncall/current/", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["teams"][0]["contact"]["name"], "Anna")


class WhoTests(Base):
    def test_current_puts_gaps_first(self):
        self.team("Beta", members=[self.anna])
        self.team("Alpha", members=[self.bo])
        self.team("Zulu")
        # An hour that is over or far off, whatever the time is now.
        day = str((timezone.now().weekday() + 3) % 7)
        self.team("Aside", members=[self.anna], hours={day: [["10:00", "11:00"]]},
                  outside_hours="fallback")
        got = self.get("/api/oncall/current/")
        self.assertEqual([(t["name"], t["state"], t["uses_fallback"]) for t in got["teams"]], [
            ("Zulu", "gap", True), ("Alpha", "on", False), ("Beta", "on", False),
            ("Aside", "off_hours", True)])
        self.assertEqual((got["enabled"], got["active"]), (True, True))
        # One person for ever: nothing ends, nobody is next.
        self.assertEqual((got["teams"][1]["end"], got["teams"][1]["next"]), (None, None))
        self.assertEqual(got["teams"][3]["next"]["contact"]["name"], "Anna")

    def test_an_account_turned_off_during_its_turn(self):
        user = self.person("cleo")
        cleo = self.contact("Cleo", user=user)
        self.team(members=[cleo, self.anna], description="weekly")
        OnCallRotation.objects.update(starts_on=timezone.now().date() - dt.timedelta(days=2))
        self.assertEqual(self.get("/api/oncall/current/")["teams"][0]["contact"]["name"], "Cleo")
        user.is_active = False
        user.save()
        now = self.get("/api/oncall/current/")["teams"][0]
        self.assertEqual((now["state"], now["reason"], now["contact"]["name"]),
                         ("gap", "account_off", "Cleo"))
        gap = self.get("/api/oncall/gaps/?days=3")[0]
        self.assertEqual((gap["reason"], gap["contact"]["name"], gap["fallback"]["name"]),
                         ("account_off", "Cleo", "Boss"))

    def test_nobody_without_an_address(self):
        self.team(members=[self.contact("Mute", email="")])
        self.assertEqual([g["reason"] for g in self.get("/api/oncall/gaps/")], ["no_email"])
        for days in ("0", "101", "x", "-1"):
            self.get(f"/api/oncall/gaps/?days={days}", 400)

    def test_schedule(self):
        team = self.team(members=[self.anna, self.bo])
        self.team("Servers")
        cover = self.shift(team, self.boss, is_cover=True)
        first = timezone.now().date() - dt.timedelta(days=5)
        last = first + dt.timedelta(days=30)
        got = self.get(f"/api/oncall/schedule/?from={first}&to={last}&team={team.pk}")
        self.assertEqual([(t["name"], t["timezone"]) for t in got["teams"]],
                         [("Network", "Europe/Copenhagen")])
        spans = got["spans"]
        self.assertEqual({s["team_id"] for s in spans}, {str(team.pk)})
        for a, b in zip(spans, spans[1:], strict=False):
            self.assertEqual(a["end"], b["start"])
        mine = next(s for s in spans if s["source"] == "cover")
        self.assertEqual((mine["shift_id"], mine["contact"]["name"]), (str(cover.pk), "Boss"))
        for bad in ("", f"?from={last}&to={first}", "?from=2027-01-01&to=2027-04-11",
                    "?from=x&to=y", "?from=0001-01-01&to=0001-01-02",
                    f"?from={first}&to={last}&team=x"):
            self.get(f"/api/oncall/schedule/{bad}", 400)
        self.get("/api/oncall/schedule/?from=2027-01-01&to=2027-04-10")

    def queries(self, url):
        with CaptureQueriesContext(connection, ) as seen:
            self.get(url)
        return len(seen)

    def test_the_same_queries_for_five_teams_and_fifty(self):
        def more(n, start):
            for i in range(start, start + n):
                team = self.team(f"Team {i:02}", members=[self.anna, self.bo, self.contact(f"C{i}")],
                                 second=self.bo)
                self.shift(team, self.contact(f"S{i}"))
        day = timezone.now().date()
        urls = ("/api/oncall/current/", "/api/oncall/gaps/", f"{T}?page_size=100",
                f"/api/oncall/schedule/?from={day - dt.timedelta(days=9)}&to={day}")
        more(5, 0)
        for url in urls:
            self.get(url)  # what is kept between requests
        few = [self.queries(u) for u in urls]
        more(45, 5)
        self.assertEqual([self.queries(u) for u in urls], few)
        self.assertLessEqual(few[0], 25)


class StandbyApiTests(Base):
    def make(self, **kw):
        self.net = self.team()
        return self.client.post(R, {
            "team_id": str(self.net.pk), "starts_on": "2026-01-05", "turn_days": 7,
            "member_ids": [str(self.anna.pk), str(self.bo.pk)], **kw}, format="json")

    def names(self, res):
        return [(m["name"], m["standby"] and m["standby"]["name"]) for m in res.json()["members"]]

    def test_each_person_has_a_standby(self):
        carla = self.contact("Carla")
        res = self.make(standby_ids=[str(carla.pk), None])
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.names(res), [("Anna", "Carla"), ("Bo", None)])
        now = self.client.get(f"{T}{self.net.pk}/").json()["now"]
        self.assertIn(now["contact"]["name"], ("Anna", "Bo"))
        self.assertEqual(now["standby"] and now["standby"]["name"],
                         "Carla" if now["contact"]["name"] == "Anna" else None)
        # A new order without standbys: everybody keeps theirs.
        res = self.client.patch(f"{R}{res.json()['id']}/", {
            "member_ids": [str(self.bo.pk), str(self.anna.pk)]}, format="json")
        self.assertEqual(self.names(res), [("Bo", None), ("Anna", "Carla")])
        # Standbys alone.
        res = self.client.patch(f"{R}{res.json()['id']}/", {
            "standby_ids": [str(self.boss.pk), None]}, format="json")
        self.assertEqual(self.names(res), [("Bo", "Boss"), ("Anna", None)])

    def test_what_is_refused(self):
        for ids in ([str(self.anna.pk), None], [None], [str(self.foreign.pk), None]):
            res = self.make(standby_ids=ids) if not hasattr(self, "net") else self.client.post(R, {
                "team_id": str(self.net.pk), "starts_on": "2026-01-05",
                "member_ids": [str(self.anna.pk), str(self.bo.pk)], "standby_ids": ids},
                format="json")
            self.assertEqual(res.status_code, 400, ids)
            self.assertIn("standby_ids", res.json())
        self.assertFalse(OnCallRotation.objects.exists())

    def test_a_standby_can_not_be_deleted_while_used(self):
        carla = self.contact("Carla")
        self.make(standby_ids=[str(carla.pk), None])
        with self.assertRaises(ProtectedError):
            carla.delete()


class AvatarTests(Base):
    def test_people_come_with_the_avatar_of_their_account(self):
        user = User.objects.create_user("carla", password="x")
        UserProfile.objects.create(user=user, role="custom", avatar_color="teal")
        carla = self.contact("Carla", user=user)
        team = self.team(members=[carla], fallback=self.boss)
        got = self.client.get(f"{T}{team.pk}/").json()
        self.assertEqual(got["now"]["contact"]["avatar"],
                         {"id": user.pk, "color": "teal", "url": None})
        self.assertIsNone(got["fallback"]["avatar"])
