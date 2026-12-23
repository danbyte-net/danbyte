"""A person's page shows a reader nothing they could not already find: who
opens it, what is on it, and that every number is the length of a list that
same reader gets (docs/features/people-pages.md)."""
from __future__ import annotations

import datetime as dt
from unittest import mock

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.business_hours import availability, describe
from api.contact_people import contact_for_user
from api.models import Contact
from audit.models import ChangeLogEntry
from core.models import DeploymentSettings, TenantSettings
from deliveries.models import Delivery
from planning.models import (
    Board,
    ChangeSet,
    ChangeSetApproval,
    ChangeSetEvent,
    PlannedChange,
    Task,
    TaskStatus,
)

from . import last_seen
from .models import (
    ApiToken,
    LastSeen,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from .tests_people_scope import Base as PeopleBase
from .tests_people_scope import User

NIGHTS = {"0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]]}


class Base(PeopleBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.set_visibility("tenant")
        # Ada works at site A, Zubo at site B: the page read is Zubo's.
        cls.bo = cls.person("bo", "Bo Colleague", cls.b)
        cls.approver = cls.member("vera", "Vera Approver")
        cls.grant([], ["changeset"], ["view", "approve"]).users.add(cls.approver)
        cls.admin = cls.member("adam", "Adam Admin")
        cls.grant([], ["user", "group", "objectpermission", "*"],
                  ["view", "add", "change", "delete"]).users.add(cls.admin)
        cls.url = f"/api/people/{cls.zubo.pk}/page/"
        cls.access = f"/api/people/{cls.zubo.pk}/access/"
        cls.make_work()

    @classmethod
    def make_set(cls, name, sites, state="open", back=0, unapproved=False, **kw):
        cs = ChangeSet.objects.create(
            tenant=cls.tenant, name=name, state=state, created_by=cls.zubo, **kw)
        for n, site in enumerate(sites):
            PlannedChange.objects.create(
                tenant=cls.tenant, change_set=cs, position=n, kind="update", title="x",
                object_type="api.site", object_id=site.pk, object_site_id=site.pk,
                created_by=cls.zubo)
        for _ in range(back):
            ChangeSetEvent.objects.create(change_set=cs, kind="sent_back", user=cls.zubo)
        if unapproved:
            ChangeSetEvent.objects.create(change_set=cs, kind="merged_unapproved")
        return cs

    @classmethod
    def make_work(cls):
        now = timezone.now()
        cls.make_set("At A", [cls.a])
        cls.make_set("At B", [cls.b], back=2)
        cls.make_set("Both", [cls.a, cls.b], state="submitted", submitted_by=cls.zubo)
        cls.make_set("Live B", [cls.b], state="merged", merged_at=now, unapproved=True)
        cls.make_set("Undone B", [cls.b], state="merged", merged_at=now, undone_at=now)
        theirs = ChangeSet.objects.create(tenant=cls.tenant, name="Hedda's", created_by=cls.head)
        ChangeSetApproval.objects.create(change_set=theirs, kind="technical", user=cls.zubo)
        # Another tenant's never counts.
        ChangeSet.objects.create(tenant=cls.other, name="Elsewhere", created_by=cls.zubo)
        board = Board.objects.create(tenant=cls.tenant, name="Board")
        todo = TaskStatus.objects.create(
            tenant=cls.tenant, board=board, name="To do", semantic_group="unstarted")
        done = TaskStatus.objects.create(
            tenant=cls.tenant, board=board, name="Done", semantic_group="completed")
        for title, status, due in (("Undated", todo, None), ("Closed", done, None),
                                   ("Late", todo, dt.date(2020, 1, 1))):
            t = Task.objects.create(tenant=cls.tenant, board=board, status=status, title=title,
                                    due_date=due)
            t.assignees.add(cls.zubo)
        for site in (cls.a, cls.b):
            Delivery.objects.create(tenant=cls.tenant, origin=site, destination=site,
                                    origin_name="x", destination_name="y", state="sent",
                                    responsible=cls.zubo)
            ChangeLogEntry.objects.create(
                tenant=cls.tenant, user=cls.zubo, user_name="zubo", action="update",
                object_type="api.site", object_label="Site", object_id=str(site.pk),
                object_repr=site.name, object_site_id=site.pk)

    def count(self, url) -> int | None:
        r = self.client.get(url)
        return r.json()["count"] if r.status_code == 200 else None

    def numbers_match(self, page):
        """Each number on ``page`` against the list it leads to."""
        who, sets = self.zubo.pk, page["change_sets"]
        mine = f"/api/change-sets/?author={who}"
        if sets is None:
            self.assertIsNone(self.count(mine))
        else:
            for state in ("open", "submitted", "approved", "merged", "closed", "undone"):
                self.assertEqual(sets[state], self.count(f"{mine}&state={state}"), state)
            rows = self.client.get(mine).json()["results"]
            self.assertEqual(sets["sent_back"], sum(r["sent_back"] > 0 for r in rows))
            self.assertEqual(sets["unapproved"], sum(r["unapproved"] for r in rows))
            self.assertEqual(sets["approved_by_them"],
                             self.count(f"/api/change-sets/?approver={who}"))
        listed = self.client.get(
            f"/api/planning/planned/?person={who}&undated=1").json()["kinds"]
        for kind in ("task", "change", "delivery"):
            there = page["work"].get(kind)
            self.assertEqual(there["count"] if there else 0, listed[kind], kind)

    def token(self, user):
        key = generate_api_key()
        ApiToken.objects.create(user=user, tenant=self.tenant, name="ci", scope="read",
                                key_hash=hash_api_key(key), prefix=key[:11])
        return key


class WhoSeesWhatTests(Base):
    def test_the_table(self):
        """One row a reader: page, access, change sets by them, deliveries and
        tasks open for them, where they work, the address."""
        email = "zubo@example.com"
        b = [self.b.name]
        table = [
            # reader, names,    page, access, sets, deliveries, tasks, sites, email
            (self.bo, "site", 200, 403, 4, 1, 2, b, ""),
            (self.ada, "site", 404, 404, None, None, None, None, None),
            (self.ada, "tenant", 200, 403, 2, 1, 2, None, ""),
            (self.approver, "tenant", 200, 403, 5, None, None, None, ""),
            (self.admin, "tenant", 200, 200, 5, 2, 2, b, email),
            (self.root, "site", 200, 200, 5, 2, 2, b, email),
            (self.nomad, "tenant", 200, 403, None, None, None, None, ""),
            (self.zubo, "site", 200, 403, 5, 1, 2, b, email),
        ]
        for reader, names, page, access, sets, deliveries, tasks, sites, address in table:
            with self.subTest(reader=reader.username, names=names):
                self.set_visibility(names)
                self.as_(User.objects.get(pk=reader.pk))
                r = self.client.get(self.url)
                self.assertEqual(r.status_code, page)
                self.assertEqual(self.client.get(self.access).status_code, access)
                if page == 404:
                    self.assertNotIn("zubo", r.content.decode().lower())
                    self.assertEqual(self.count(f"/api/change-sets/?author={self.zubo.pk}"), 0)
                    self.assertEqual(self.count(f"/api/changelog/?user_id={self.zubo.pk}"), 0)
                    continue
                body = r.json()
                self.numbers_match(body)
                states = ("open", "submitted", "approved", "merged", "closed", "undone")
                got = body["change_sets"] and sum(body["change_sets"][s] for s in states)
                self.assertEqual(got, sets)
                for kind, want in (("delivery", deliveries), ("task", tasks)):
                    self.assertEqual((body["work"].get(kind) or {}).get("count"), want, kind)
                self.assertEqual(
                    body["sites"] and [s["name"] for s in body["sites"]["sites"]], sites)
                self.assertEqual(body["email"], address)
                self.assertEqual(body["can_view_access"], access == 200)

    def test_a_token_sees_what_its_person_sees(self):
        self.as_(self.ada)
        page = self.client.get(self.url).json()
        self.client.logout()
        auth = {"HTTP_AUTHORIZATION": f"Token {self.token(self.ada)}"}
        self.assertEqual(self.client.get(self.url, **auth).json(), page)
        self.assertEqual(self.client.get(self.access, **auth).status_code, 403)
        self.set_visibility("site")
        self.assertEqual(self.client.get(self.url, **auth).status_code, 404)

    def test_a_superuser_reads_one_tenant_at_a_time(self):
        self.as_(self.root)
        s = self.client.session
        s["current_tenant_id"] = str(self.other.pk)
        s.save()
        for url in (self.url, self.access):
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_deactivated_and_deleted(self):
        UserProfile.objects.filter(user=self.zubo).update(
            working_hours={"0": [["08:00", "16:00"]]}, working_hours_tz="UTC")
        LastSeen.objects.create(user=self.zubo, at=timezone.now())
        self.as_(self.bo)
        self.assertIsNotNone(self.client.get(self.url).json()["hours"])
        User.objects.filter(pk=self.zubo.pk).update(is_active=False)
        body = self.client.get(self.url).json()
        self.assertFalse(body["is_active"])
        self.assertIsNone(body["hours"])
        self.assertIsNone(body["last_seen"])
        User.objects.get(pk=self.zubo.pk).delete()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_nobody_reads_the_same_as_hidden(self):
        self.set_visibility("site")
        self.as_(self.ada)
        hidden = self.client.get(self.url)
        for who in ("1", "@nobody", "@zubo", "x", "99999999999999999999", "٣"):
            r = self.client.get(f"/api/people/{who}/page/")
            self.assertEqual((r.status_code, r.content), (404, hidden.content), who)

    def test_by_username(self):
        self.as_(self.bo)
        self.assertEqual(self.client.get("/api/people/@zubo/page/").json()["id"], self.zubo.pk)

    def test_switched_off(self):
        TenantSettings.objects.filter(tenant=self.tenant).update(people_pages=False)
        for reader, page, opens in ((self.bo, 404, False), (self.approver, 404, False),
                                    (self.admin, 200, True), (self.zubo, 200, False)):
            with self.subTest(reader=reader.username):
                self.as_(User.objects.get(pk=reader.pk))
                self.assertEqual(self.client.get(self.url).status_code, page)
                self.assertEqual(self.client.get("/api/me/").json()["people_pages"], opens)

    def test_the_contact_follows_the_right_to_contacts(self):
        contact, _ = contact_for_user(self.tenant, self.zubo)
        Contact.objects.filter(pk=contact.pk).update(phone="+45 1", title="Engineer")
        self.as_(self.ada)
        body = self.client.get(self.url).json()
        self.assertEqual(body["contact"]["title"], "Engineer")
        self.assertEqual(body["email"], "zubo@example.com")
        self.as_(self.approver)
        body = self.client.get(self.url).json()
        self.assertIsNone(body["contact"])
        self.assertEqual(body["email"], "")

    def test_access(self):
        team = Group.objects.create(name="Local IT")
        self.zubo.groups.add(team)
        self.grant([self.b], ["device"], ["view"]).groups.add(team)
        self.token(self.zubo)
        ApiToken.objects.create(user=self.zubo, tenant=self.other, name="elsewhere",
                                key_hash="x", prefix="y")
        elsewhere = ObjectPermission.objects.create(
            name="Elsewhere", object_types=["*"], actions=["view"])
        elsewhere.tenants.add(self.other)
        elsewhere.users.add(self.zubo)
        self.as_(self.admin)
        r = self.client.get(self.access)
        body = r.json()
        self.assertEqual([t["name"] for t in body["tokens"]], ["ci"])
        self.assertNotIn("key", r.content.decode().replace("rackey", "").split("tokens")[1])
        self.assertEqual([g["name"] for g in body["groups"]], ["Local IT"])
        self.assertNotIn("Elsewhere", [g["name"] for g in body["grants"]])
        self.assertIn(["Local IT"], [g["through"] for g in body["grants"]])

    def test_the_change_log_by_person(self):
        url = f"/api/changelog/?user_id={self.zubo.pk}"
        for reader, n in ((self.ada, 1), (self.bo, 1), (self.admin, 2), (self.approver, 0)):
            self.as_(User.objects.get(pk=reader.pk))
            self.assertEqual(self.count(url), n, reader.username)

    def test_reading_a_page_leaves_no_entry(self):
        self.as_(self.admin)
        n = ChangeLogEntry.objects.count()
        self.client.get(self.url)
        self.client.get(self.access)
        self.assertEqual(ChangeLogEntry.objects.count(), n)


class ChangeSetFilterTests(Base):
    def test_filters(self):
        self.as_(self.root)
        me, zubo = self.root.pk, self.zubo.pk
        for query, n in ((f"author={zubo}", 5), (f"submitted_by={zubo}", 1),
                         (f"approver={zubo}", 1), (f"author={me}", 0), ("author=me", 0),
                         ("author=x", 0), (f"author={zubo}&state=open,undone", 3)):
            self.assertEqual(self.count(f"/api/change-sets/?{query}"), n, query)

    @override_settings(API_STRICT_QUERY_PARAMS=True)
    def test_they_are_known_parameters(self):
        self.as_(self.root)
        for url in ("change-sets/?author=1&approver=1&submitted_by=1&sites=1",
                    "deliveries/?responsible=1", "changelog/?user_id=1"):
            self.assertEqual(self.client.get(f"/api/{url}").status_code, 200, url)

    def sites(self):
        rows = self.client.get(
            f"/api/change-sets/?author={self.zubo.pk}&sites=1").json()["results"]
        return {r["name"]: r["sites"] for r in rows}

    def test_only_the_sites_the_reader_may_see(self):
        self.as_(self.root)
        self.assertEqual(self.sites()["Both"], ["Site A", "Site B"])
        self.as_(self.ada)
        self.assertEqual(self.sites(), {"At A": ["Site A"], "Both": ["Site A"]})
        # May see the sets, none of the objects in them.
        self.as_(self.approver)
        self.assertEqual(set(map(tuple, self.sites().values())), {()})

    def test_the_list_does_not_grow_a_query_a_row(self):
        self.as_(self.ada)
        url = f"/api/change-sets/?author={self.zubo.pk}&sites=1"
        self.client.get(url)
        with CaptureQueriesContext(connection) as few:
            self.client.get(url)
        for n in range(6):
            self.make_set(f"More {n}", [self.a])
        with CaptureQueriesContext(connection) as many:
            self.client.get(url)
        self.assertLessEqual(len(many), len(few) + 1)


class LastSeenTests(Base):
    def setUp(self):
        self.reset()

    def reset(self):
        last_seen._told.clear()
        cache.delete(f"last-seen:{self.ada.pk}")

    def at(self):
        return LastSeen.objects.filter(user=self.ada).values_list("at", flat=True).first()

    def test_only_somebody_at_the_page(self):
        self.as_(self.ada)
        self.client.get("/api/me/")
        self.assertIsNone(self.at())  # a page refreshing by itself
        auth = {"HTTP_AUTHORIZATION": f"Token {self.token(self.ada)}"}
        self.client.get("/api/me/", HTTP_X_DANBYTE_ACTIVE="1", **auth)
        self.client.logout()
        self.client.get("/api/sites/", HTTP_X_DANBYTE_ACTIVE="1", **auth)
        self.assertIsNone(self.at())
        self.as_(self.ada)
        self.client.get("/api/me/", HTTP_X_DANBYTE_ACTIVE="1")
        self.assertIsNotNone(self.at())

    def test_at_most_once_a_minute_and_nothing_kept(self):
        self.as_(self.ada)
        entries = ChangeLogEntry.objects.count()
        with mock.patch.object(last_seen, "_write", wraps=last_seen._write) as write:
            for _ in range(5):
                self.client.get("/api/me/", HTTP_X_DANBYTE_ACTIVE="1")
            self.assertEqual(write.call_count, 1)
            last_seen._told.clear()  # another process, the same minute
            self.client.get("/api/me/", HTTP_X_DANBYTE_ACTIVE="1")
            self.assertEqual(write.call_count, 1)
            self.reset()
            self.client.get("/api/me/", HTTP_X_DANBYTE_ACTIVE="1")
            self.assertEqual(write.call_count, 2)
        self.assertEqual(LastSeen.objects.count(), 1)
        self.assertEqual(ChangeLogEntry.objects.count(), entries)

    def test_off_stores_nothing_and_clears(self):
        LastSeen.objects.create(user=self.zubo, at=timezone.now())
        self.as_(self.ada)
        self.assertIsNotNone(self.client.get(self.url).json()["last_seen"])
        ds = DeploymentSettings.load()
        ds.show_last_seen = False
        ds.save()
        self.assertEqual(LastSeen.objects.count(), 0)
        self.client.get("/api/me/", HTTP_X_DANBYTE_ACTIVE="1")
        self.assertEqual(LastSeen.objects.count(), 0)
        body = self.client.get(self.url).json()
        self.assertEqual((body["last_seen"], body["last_seen_shown"]), (None, False))

    def test_only_a_superuser_switches_it(self):
        lead = self.member("dep", "Dep Admin")
        p = ObjectPermission.objects.create(
            name="all users", object_types=["user"], actions=["view", "change"])
        p.users.add(lead)
        self.as_(lead)
        url = "/api/deployment/email/"
        self.assertEqual(self.client.put(
            url, {"show_last_seen": False}, format="json").status_code, 400)
        self.assertEqual(self.client.put(
            url, {"show_last_seen": True, "people_pages": True}, format="json").status_code, 200)
        self.as_(self.root)
        self.assertEqual(self.client.put(
            url, {"show_last_seen": False}, format="json").status_code, 200)
        self.assertFalse(DeploymentSettings.load().show_last_seen)


class OwnHoursTests(Base):
    URL = "/api/me/working-hours/"
    WEEK = {"0": [["08:00", "16:00"]]}

    def put(self, hours, tz="Europe/Copenhagen"):
        return self.client.put(self.URL, {"hours": hours, "tz": tz}, format="json")

    def test_on_the_profile_without_a_contact(self):
        self.as_(self.zubo)
        self.assertEqual(self.put(self.WEEK).status_code, 200)
        self.assertEqual(self.client.get(self.URL).json(),
                         {"hours": self.WEEK, "tz": "Europe/Copenhagen"})
        self.assertEqual(self.client.get(self.url).json()["hours"]["display"],
                         "Mon 08:00-16:00 Europe/Copenhagen")
        contact, _ = contact_for_user(
            self.tenant, User.objects.get(pk=self.zubo.pk))  # linked later
        self.assertEqual(contact.business_hours, self.WEEK)

    def test_a_linked_contact_is_the_one_source(self):
        contact, _ = contact_for_user(self.tenant, self.zubo)
        self.as_(self.zubo)
        self.put(self.WEEK)
        contact.refresh_from_db()
        self.assertEqual(contact.business_hours, self.WEEK)
        contact.business_hours = {"1": [["09:00", "12:00"]]}
        contact.save()
        for reader in (self.zubo, self.ada):
            self.as_(reader)
            self.assertIn("Tue 09:00-12:00", self.client.get(self.url).json()["hours"]["display"])
        self.as_(self.zubo)
        self.assertEqual(self.client.get(self.URL).json()["hours"], contact.business_hours)

    def test_refused(self):
        self.as_(self.zubo)
        self.assertEqual(self.put({"0": [["16:00", "08:00"]]}).status_code, 400)
        self.assertEqual(self.put(self.WEEK, "").status_code, 400)
        self.assertEqual(self.put(self.WEEK, "Mars/Olympus").status_code, 400)
        self.assertEqual(self.put({}, "").status_code, 200)


class AvailabilityTests(SimpleTestCase):
    def ask(self, schedule, tz, *when):
        r = availability(schedule, tz, dt.datetime(*when, tzinfo=dt.UTC))
        return r and (r["open"], r["changes_at"] and r["changes_at"].strftime("%d %H:%M"))

    def test_another_zone(self):
        week = {"0": [["08:00", "16:00"]]}
        # Monday 1 June 2026: 08:00 in New York is 12:00 UTC.
        self.assertEqual(self.ask(week, "America/New_York", 2026, 6, 1, 11), (False, "01 12:00"))
        self.assertEqual(self.ask(week, "America/New_York", 2026, 6, 1, 13), (True, "01 20:00"))
        self.assertEqual(self.ask(week, "America/New_York", 2026, 6, 1, 20), (False, "08 12:00"))

    def test_a_night_is_one_stretch(self):
        self.assertEqual(self.ask(NIGHTS, "UTC", 2026, 6, 1, 23), (True, "02 06:00"))
        self.assertEqual(self.ask(NIGHTS, "UTC", 2026, 6, 2, 5), (True, "02 06:00"))
        self.assertEqual(self.ask(NIGHTS, "UTC", 2026, 6, 2, 7), (False, "08 22:00"))
        sunday = {"6": [["22:00", "24:00"]], "0": [["00:00", "06:00"]]}
        self.assertEqual(self.ask(sunday, "UTC", 2026, 6, 7, 23), (True, "08 06:00"))

    def test_the_night_the_clocks_change(self):
        # Copenhagen, 25 October 2026: that night has an hour more.
        nights = {"5": [["22:00", "24:00"]], "6": [["00:00", "06:00"]]}
        self.assertEqual(self.ask(nights, "Europe/Copenhagen", 2026, 10, 24, 21),
                         (True, "25 05:00"))

    def test_always_and_unknown(self):
        always = {str(d): [["00:00", "24:00"]] for d in range(7)}
        self.assertEqual(self.ask(always, "UTC", 2026, 6, 1, 1), (True, None))
        self.assertIsNone(self.ask({}, "UTC", 2026, 6, 1, 1))
        self.assertIsNone(self.ask({"0": [["08:00", "16:00"]]}, "", 2026, 6, 1, 1))

    def test_a_night_reads_as_one(self):
        self.assertEqual(describe(NIGHTS, "UTC"), "Mon 22:00-06:00 UTC")
        week = {str(d): [["00:00", "06:00"], ["22:00", "24:00"]] for d in range(7)}
        self.assertEqual(describe(week, "UTC"), "Mon-Sun 22:00-06:00 UTC")
        days = {str(d): [["00:00", "24:00"]] for d in range(5)}
        self.assertEqual(describe(days, "UTC"), "Mon-Fri 00:00-24:00 UTC")
