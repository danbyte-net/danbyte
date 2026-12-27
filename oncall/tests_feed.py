"""The calendar link: what is in the file, and everybody it must not open for."""
from __future__ import annotations

import datetime as dt
import logging
import re
import runpy
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Contact, Site
from auth_api.models import ApiToken, ObjectPermission, generate_api_key, hash_api_key
from core.ical import calendar, escape
from core.models import TenantSettings
from monitoring.models import HolidayCalendar

from . import feed
from .models import CalendarLink, OnCallAbsence, OnCallShift, OnCallTeam, OnCallTurn
from .tests_api import Base, T

OWN = "/api/oncall/calendar-link/"
VIEW = (["oncallteam"], ["view"], [])
UTC = dt.UTC
CPH = ZoneInfo("Europe/Copenhagen")


def utc(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=UTC)


def _plain(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], text)


def _value(name: str, raw: str):
    if ";VALUE=DATE" in name:
        return dt.datetime.strptime(raw, "%Y%m%d").date()
    return dt.datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def parse(body: bytes) -> tuple[dict, list[dict]]:
    """``(the calendar, its events)``, as strict as the standard: lines end in
    CRLF, have at most 75 bytes, and each is ``NAME[;PARAM]:value``."""
    assert body.endswith(b"\r\n")
    raw = body[:-2].split(b"\r\n")
    for line in raw:
        assert len(line) <= 75, line
        assert not re.search(rb"[\x00-\x08\x0a-\x1f\x7f]", line), line
        line.decode()  # never cut inside a character
    lines: list[str] = []
    for line in raw:
        if line[:1] == b" ":
            lines[-1] += line[1:].decode()
        else:
            lines.append(line.decode())
    assert (lines[0], lines[1], lines[-1]) == ("BEGIN:VCALENDAR", "VERSION:2.0", "END:VCALENDAR")
    top, events, event = {}, [], None
    for line in lines[1:-1]:
        name, value = line.split(":", 1)
        assert re.fullmatch(r"[A-Z-]+(;[A-Z]+=[A-Z]+)?", name), line
        if line == "BEGIN:VEVENT":
            assert event is None
            event = {}
        elif line == "END:VEVENT":
            assert {"UID", "DTSTAMP", "DTSTART", "DTEND", "SUMMARY"} <= set(event)
            assert event["DTEND"] > event["DTSTART"]
            events.append(event)
            event = None
        else:
            into = top if event is None else event
            key = name.split(";")[0]
            assert key not in into, f"{key} twice"
            into[key] = _value(name, value) if key.startswith("DT") else _plain(value)
    assert event is None
    uids = [e["UID"] for e in events]
    assert len(uids) == len(set(uids)), "a UID twice"
    return top, events


class Links(Base):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.anybody = APIClient(enforce_csrf_checks=True)

    def make(self, url) -> str:
        return self.post(url)["path"]

    def read(self, path, now=None, want=200):
        with mock.patch("django.utils.timezone.now", return_value=now or timezone.now()):
            r = self.anybody.get(path)
        self.assertEqual(r.status_code, want, r.content)
        self.assertEqual(r["Cache-Control"], "private, no-store")
        self.assertFalse(r.cookies)
        return parse(r.content) if want == 200 else r

    def events(self, path, now=None) -> list[tuple]:
        """``(summary, start, end)`` from first to last."""
        return sorted(((e["SUMMARY"], e["DTSTART"], e["DTEND"]) for e in self.read(path, now)[1]),
                      key=lambda e: (str(e[1]), e[0]))

    def of(self, team) -> str:
        return self.make(f"{T}{team.pk}/calendar-link/")

    def own_of(self, contact, name="mate", grants=(VIEW,)) -> str:
        """The link to the shifts of ``contact``, made by its account."""
        user = self.person(name, *grants)
        Contact.objects.filter(pk=contact.pk).update(user=user)
        contact.refresh_from_db()
        self.login(user)
        path = self.make(OWN)
        self.login(self.admin)
        return path


class ContentTests(Links):
    """2027 in Copenhagen: the clocks change on 28 March and 31 October."""

    NOW = utc("2027-03-20T12:00")

    def setUp(self):
        super().setUp()
        self.net = self.team()
        self.turns = self.rotation(self.net, self.anna, self.bo, first=dt.date(2027, 3, 1))

    def test_turns_keep_the_clock_of_the_team_over_a_clock_change(self):
        got = self.events(self.of(self.net), self.NOW)
        self.assertEqual([e for e in got if utc("2027-03-20") < e[1] < utc("2027-04-10")], [
            ("On call: Bo, Network", utc("2027-03-22T07:00"), utc("2027-03-29T06:00")),
            ("On call: Anna, Network", utc("2027-03-29T06:00"), utc("2027-04-05T06:00")),
            ("On call: Bo, Network", utc("2027-04-05T06:00"), utc("2027-04-12T06:00"))])
        for _, start, end in got:
            self.assertEqual({t.astimezone(CPH).hour for t in (start, end)}, {8})
        autumn = self.events(self.of(self.net), utc("2027-10-20T12:00"))
        week = next(e for e in autumn if e[1] == utc("2027-10-25T06:00"))
        self.assertEqual(week[2], utc("2027-11-01T07:00"))

    def test_the_clock_is_that_of_the_team_not_of_the_reader(self):
        OnCallTeam.objects.update(timezone="America/New_York")
        got = self.events(self.of(self.net), self.NOW)
        self.assertIn(("On call: Bo, Network", utc("2027-03-08T13:00"), utc("2027-03-15T12:00")), got)

    def test_it_says_what_the_page_says(self):
        """Every turn of the schedule is in the file, at the same time."""
        eve = self.contact("Eve")
        self.turns.name, self.turns.hours = "Day", {str(d): [["08:00", "20:00"]] for d in range(7)}
        self.turns.save()
        self.rotation(self.net, eve, self.bo, first=dt.date(2027, 3, 1), name="Night")
        OnCallShift.objects.create(
            tenant=self.tenant, team=self.net, contact=self.boss, is_cover=True,
            start=utc("2027-03-23T10:00"), end=utc("2027-03-23T15:00"))
        OnCallAbsence.objects.create(
            tenant=self.tenant, contact=self.bo, cover=eve,
            start=utc("2027-03-25T00:00"), end=utc("2027-03-27T00:00"))
        path = self.of(self.net)
        with mock.patch("django.utils.timezone.now", return_value=self.NOW):
            self.login(self.admin)  # the session is as old as the clock
            page = self.get("/api/oncall/schedule/?from=2027-03-20&to=2027-05-20")["spans"]
        want = [(f"On call: {s['contact']['name']}, Network", dt.datetime.fromisoformat(s["start"]),
                 dt.datetime.fromisoformat(s["end"])) for s in page[1:-1]]
        self.assertGreater(len(want), 100)
        got = self.events(path, self.NOW)
        self.assertEqual([e for e in got if want[0][1] <= e[1] <= want[-1][1]], want)
        said = {(e["DTSTART"], e.get("DESCRIPTION")) for e in self.read(path, self.NOW)[1]}
        self.assertIn((utc("2027-03-23T10:00"), "Cover"), said)
        self.assertIn((utc("2027-03-23T15:00"), "Rotation Day"), said)
        self.assertIn((utc("2027-03-25T07:00"), "Cover for Bo"), said)

    def test_a_swap_is_in_the_calendars_of_both(self):
        anna, bo = self.own_of(self.anna), self.own_of(self.bo, "bo")
        before = self.events(anna, self.NOW)
        self.assertIn(("On call: Network", utc("2027-03-29T06:00"), utc("2027-04-05T06:00")), before)
        self.assertEqual({e[0] for e in before}, {"On call: Network"})
        for who, day in ((self.bo, "2027-03-29"), (self.anna, "2027-04-05")):
            start = utc(f"{day}T06:00")
            OnCallShift.objects.create(tenant=self.tenant, team=self.net, contact=who,
                                       is_cover=True, start=start, end=start + dt.timedelta(days=7))
        starts = [e[1] for e in self.events(anna, self.NOW)]
        self.assertNotIn(utc("2027-03-29T06:00"), starts)
        self.assertIn(utc("2027-04-05T06:00"), starts)
        self.assertIn(utc("2027-03-29T06:00"), [e[1] for e in self.events(bo, self.NOW)])

    def test_a_take_over_changes_events_and_doubles_none(self):
        path = self.of(self.net)
        before = {e["UID"]: e for e in self.read(path, self.NOW)[1]}
        OnCallShift.objects.create(
            tenant=self.tenant, team=self.net, contact=self.bo, is_cover=True,
            start=utc("2027-03-17T10:00"), end=utc("2027-03-22T07:00"))
        after = {e["UID"]: e for e in self.read(path, self.NOW + dt.timedelta(minutes=5))[1]}
        turn = next(u for u, e in before.items() if e["DTSTART"] == utc("2027-03-15T07:00"))
        self.assertEqual(after[turn]["DTEND"], utc("2027-03-17T10:00"))
        new = [e for u, e in after.items() if u not in before]
        self.assertEqual([(e["SUMMARY"], e["DTSTART"], e["DTEND"]) for e in new], [
            ("On call: Bo, Network", utc("2027-03-17T10:00"), utc("2027-03-22T07:00"))])
        # Somebody else in the same turn is the same event with another name.
        self.turns.members.filter(contact=self.anna).update(contact=self.boss)
        names = {e["UID"]: e["SUMMARY"] for e in self.read(path, self.NOW)[1]}
        turn = next(u for u, e in before.items() if e["DTSTART"] == utc("2027-03-29T06:00"))
        self.assertEqual(names[turn], "On call: Boss, Network")

    def test_nothing_moves_from_one_day_to_the_next(self):
        path = self.of(self.net)

        def of(day):
            return [{k: v for k, v in e.items() if k != "DTSTAMP"}
                    for e in self.read(path, utc(f"{day}T09:30"))[1]]

        self.assertEqual(of("2027-03-02"), of("2027-03-30"))
        # The months go on: turns are added, and those of the past keep their name.
        march, april = of("2027-03-30"), of("2027-04-01")
        kept = {e["UID"] for e in march} & {e["UID"] for e in april}
        self.assertGreater(len(kept), 20)
        self.assertEqual([e for e in march if e["UID"] in kept], [e for e in april if e["UID"] in kept])

    def test_one_person_for_ever_is_one_event(self):
        self.turns.members.filter(contact=self.bo).delete()
        path = self.of(self.net)
        got = self.read(path, utc("2028-06-10T09:00"))[1]
        self.assertEqual(len(got), 1)
        self.assertEqual(self.read(path, utc("2028-06-30T09:00"))[1][0]["DTEND"], got[0]["DTEND"])
        self.assertEqual(self.read(path, utc("2028-09-10T09:00"))[1][0]["UID"], got[0]["UID"])

    def test_standby(self):
        self.turns.members.filter(contact=self.anna).update(standby=self.boss)
        got = self.events(self.of(self.net), self.NOW)
        self.assertIn(("Standby: Boss, Network", utc("2027-03-29T06:00"), utc("2027-04-05T06:00")), got)
        self.assertEqual(sum(e[0].startswith("Standby") and e[1] < utc("2027-04-20") for e in got), 3)
        path = self.own_of(self.boss)
        self.assertEqual({e[0] for e in self.events(path, self.NOW)}, {"Standby: Network"})
        # Away: whoever covers for them has it.
        OnCallAbsence.objects.create(
            tenant=self.tenant, contact=self.boss, start=utc("2027-03-28T00:00"),
            end=utc("2027-04-06T00:00"))
        self.assertNotIn(utc("2027-03-29T06:00"), [e[1] for e in self.events(path, self.NOW)])
        # On call by a cover: not on standby for themselves.
        OnCallShift.objects.create(
            tenant=self.tenant, team=self.net, contact=self.boss, is_cover=True,
            start=utc("2027-04-13T06:00"), end=utc("2027-04-14T06:00"))
        week = [e for e in self.events(path, self.NOW) if utc("2027-04-12") < e[1] < utc("2027-04-19")]
        self.assertEqual(week, [
            ("Standby: Network", utc("2027-04-12T06:00"), utc("2027-04-13T06:00")),
            ("On call: Network", utc("2027-04-13T06:00"), utc("2027-04-14T06:00")),
            ("Standby: Network", utc("2027-04-14T06:00"), utc("2027-04-19T06:00"))])

    def test_a_gap_to_come_shows_and_one_that_is_over_does_not(self):
        nobody = Contact.objects.create(tenant=self.tenant, name="No address")
        for start in ("2027-03-10T08:00", "2027-04-01T08:00"):
            OnCallShift.objects.create(
                tenant=self.tenant, team=self.net, start=utc(start),
                end=utc(start) + dt.timedelta(hours=2), contact=nobody)
        gaps = [e for e in self.events(self.of(self.net), self.NOW) if e[0].startswith("Nobody")]
        self.assertEqual(gaps, [
            ("Nobody on call, Network", utc("2027-04-01T08:00"), utc("2027-04-01T10:00"))])

    def test_hours_and_holidays(self):
        days = HolidayCalendar.objects.create(tenant=self.tenant, name="DK", dates=[
            {"date": "2027-03-26", "name": "Good Friday"}, {"date": "2027-05-12", "name": "In the week of Anna"}])
        self.net.hours = {str(d): [["08:00", "16:00"]] for d in range(5)}
        self.net.holiday_calendar = days
        self.net.save()
        got = self.events(self.of(self.net), self.NOW)
        self.assertIn(("Holiday: Good Friday", dt.date(2027, 3, 26), dt.date(2027, 3, 27)), got)
        # A holiday changes nothing in who is on call.
        self.assertIn(("On call: Bo, Network", utc("2027-03-26T07:00"), utc("2027-03-26T15:00")), got)
        self.assertNotIn(utc("2027-03-27").date(), {e[1].date() for e in got if e[0][:2] == "On"})
        # In their own calendar, the ones on a day they have a turn.
        mine = [e[0] for e in self.events(self.own_of(self.bo), self.NOW) if "Holiday" in e[0]]
        self.assertEqual(mine, ["Holiday: Good Friday"])

    def test_the_past_is_what_was_written_down(self):
        OnCallTurn.objects.create(
            tenant=self.tenant, team=self.net, start=utc("2027-03-08T07:00"),
            end=utc("2027-03-09T07:00"), state="on", contact_name="Somebody gone")
        self.assertIn(
            ("On call: Somebody gone, Network", utc("2027-03-08T07:00"), utc("2027-03-09T07:00")),
            self.events(self.of(self.net), self.NOW))

    def test_every_team_in_ones_own(self):
        other = self.team("Servers", members=[self.anna])
        path = self.own_of(self.anna)
        self.assertEqual({e[0] for e in self.events(path, self.NOW)},
                         {"On call: Network", "On call: Servers"})
        other.delete()
        self.assertEqual({e[0] for e in self.events(path, self.NOW)}, {"On call: Network"})

    def test_names_and_times_only(self):
        self.anna.notes = "secret note"
        self.anna.save()
        OnCallShift.objects.create(
            tenant=self.tenant, team=self.net, contact=self.boss, note="secret reason",
            start=utc("2027-03-23T10:00"), end=utc("2027-03-23T15:00"))
        path = self.of(self.net)
        with mock.patch("django.utils.timezone.now", return_value=self.NOW):
            r = self.anybody.get(path)
        self.assertIn("On call: Boss", r.content.decode())
        for word in ("@example.com", "123", "secret", str(self.anna.pk)):
            self.assertNotIn(word, re.sub(r"(UID|DT\w+)[^\r]*(\r\n [^\r]*)*", "", r.content.decode()))

    def test_a_name_stays_in_its_line(self):
        nasty = "Æ;,\\ \r\nEND:VEVENT\rBEGIN:X\n\x1b[1m\u2028" + "ø" * 90
        OnCallTeam.objects.update(name=nasty[:128])
        Contact.objects.filter(pk=self.bo.pk).update(name="Bo\r\nATTENDEE:mailto:x@example.com")
        top, events = self.read(self.of(self.net), self.NOW)
        self.assertNotIn("ATTENDEE", {k for e in events for k in e} | set(top))
        self.assertIn("Æ;,\\ \nEND:VEVENT\nBEGIN:X\n[1mø", top["NAME"])
        self.assertTrue(any(e["SUMMARY"].startswith("On call: Bo\nATTENDEE:mailto") for e in events))

    def test_the_queries_do_not_grow(self):
        path, counts = self.own_of(self.anna), []
        for n in (1, 8):
            for i in range(n):
                self.team(f"T{n}{i}", members=[self.anna, self.bo])
            with CaptureQueriesContext(connection) as q:
                self.read(path)
            counts.append(len(q))
        self.assertEqual(counts[0], counts[1])


class SafetyTests(Links):
    def setUp(self):
        super().setUp()
        self.net = self.team(members=[self.anna, self.bo])

    def ended(self, path):
        r = self.read(path, want=404)
        self.assertEqual(r.content, b'{"detail": "This link has ended."}')

    def test_only_a_hash_is_kept_and_it_is_shown_once(self):
        url = f"{T}{self.net.pk}/calendar-link/"
        self.assertEqual(self.get(url), {"made_at": None})
        r = self.client.post(url)
        self.assertEqual((r.status_code, r["Cache-Control"]), (201, "no-store"))
        key = r.json()["path"].split("?key=")[1]
        self.assertRegex(key, r"^[\w-]{43}$")
        row = CalendarLink.objects.get()
        self.assertNotIn(key, str(list(CalendarLink.objects.values())))
        self.assertEqual(row.key_hash, hash_api_key(key))
        self.assertEqual(set(self.get(url)), {"made_at"})

    def test_a_new_one_ends_the_old_and_it_can_be_removed(self):
        for url in (OWN, f"{T}{self.net.pk}/calendar-link/"):
            first, second = self.make(url), self.make(url)
            self.ended(first)
            self.read(second)
            self.assertEqual(self.client.delete(url).status_code, 204)
            self.ended(second)
            self.assertEqual(self.get(url), {"made_at": None})
            self.assertEqual(self.client.delete(url).status_code, 204)

    def test_whatever_is_wrong_reads_the_same(self):
        for key in ("", "?key=", "?key=x", f"?key={'a' * 43}", f"?key={'a' * 5000}",
                    "?key=%0d%0aSet-Cookie:x=1", f"?key={'b' * 64}"):
            self.ended(f"{feed.PATH}{key}")

    def test_it_only_reads(self):
        path = self.of(self.net)
        for method in ("post", "put", "patch", "delete"):
            self.assertEqual(getattr(APIClient(), method)(path).status_code, 405)
        self.assertEqual(self.anybody.head(path).status_code, 200)

    def test_it_opens_nothing_else(self):
        key = self.of(self.net).split("?key=")[1]
        for r in (self.anybody.get(f"{T}?key={key}"), self.anybody.get(f"{T}?token={key}"),
                  self.anybody.get(T, HTTP_AUTHORIZATION=f"Token {key}")):
            self.assertIn(r.status_code, (401, 403))

    def test_the_session_of_the_reader_counts_for_nothing(self):
        r = self.client.get(f"{feed.PATH}?key={'a' * 43}")
        self.assertEqual(r.status_code, 404)

    def test_the_link_of_somebody_else_stays(self):
        path = self.of(self.net)
        self.login(self.person("mate", VIEW))
        url = f"{T}{self.net.pk}/calendar-link/"
        self.assertEqual(self.get(url), {"made_at": None})
        self.make(url)
        self.client.delete(url)
        self.read(path)

    def test_it_ends_with_the_account_the_tenant_and_the_right(self):
        user = self.person("mate", VIEW)
        self.login(user)
        paths = [self.make(OWN), self.of(self.net)]

        def all_(check):
            for path in paths:
                check(path)

        all_(self.read)
        user.is_active = False
        user.save()
        all_(self.ended)
        user.is_active = True
        user.save()
        grant = ObjectPermission.objects.get(users=user)
        ObjectPermission.objects.filter(pk=grant.pk).update(enabled=False)
        all_(self.ended)
        ObjectPermission.objects.filter(pk=grant.pk).update(enabled=True)
        all_(self.read)
        user.profile.tenants.clear()
        grant.tenants.clear()
        all_(self.ended)
        user.profile.tenants.add(self.tenant)
        for field, value in (("is_active", False), ("deleting_at", timezone.now())):
            old = getattr(self.tenant, field)
            type(self.tenant).objects.filter(pk=self.tenant.pk).update(**{field: value})
            all_(self.ended)
            type(self.tenant).objects.filter(pk=self.tenant.pk).update(**{field: old})
        all_(self.read)
        # Removing it needs no right.
        ObjectPermission.objects.filter(pk=grant.pk).update(enabled=False)
        self.login(user)
        self.assertEqual(self.client.delete(OWN).status_code, 204)
        user.delete()
        self.assertFalse(CalendarLink.objects.exists())

    def test_a_team_they_may_no_longer_see(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        south, north = (Site.objects.create(tenant=self.tenant, name=n) for n in ("South", "North"))
        OnCallTeam.objects.filter(pk=self.net.pk).update(owning_site=south)
        self.team("Everybody's", members=[self.anna])
        user = self.person("mate", (["oncallteam"], ["view"], [south]))
        Contact.objects.filter(pk=self.anna.pk).update(user=user)
        self.login(user)
        path, own = self.of(self.net), self.make(OWN)
        self.assertIn("On call: Network", {e[0] for e in self.events(own)})
        OnCallTeam.objects.filter(pk=self.net.pk).update(owning_site=north)
        self.ended(path)
        self.assertNotIn("On call: Network", {e[0] for e in self.events(own)})
        self.post(f"{T}{self.net.pk}/calendar-link/", 404)

    def test_who_may_make_one(self):
        url = f"{T}{self.net.pk}/calendar-link/"
        theirs = self.team("Theirs", tenant=self.other)
        self.post(f"{T}{theirs.pk}/calendar-link/", 404)
        self.login(self.person("none"))
        self.post(url, 403)
        self.post(OWN, 403)
        self.client.logout()
        self.assertIn(self.client.post(OWN).status_code, (401, 403))
        # A token that ends soon must not leave a link that doesn't.
        key = generate_api_key()
        ApiToken.objects.create(user=self.admin, tenant=self.tenant, name="t",
                                key_hash=hash_api_key(key), prefix=key[:11])
        client = APIClient(HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual([client.post(u).status_code for u in (OWN, url)], [403, 403])

    def test_ones_own_shifts_in_this_tenant_only(self):
        there = self.team("There", tenant=self.other, members=[self.foreign])
        user = self.person("mate", VIEW)
        user.profile.tenants.add(self.other)
        Contact.objects.filter(pk__in=[self.anna.pk, self.foreign.pk]).update(user=user)
        self.login(user)
        self.assertEqual({e[0] for e in self.events(self.make(OWN))}, {"On call: Network"})
        self.assertTrue(there.pk)
        # In no team: an empty calendar, not somebody else's.
        self.login(self.admin)
        self.assertEqual(self.events(self.make(OWN)), [])

    def test_many_tries_are_slowed_down(self):
        path = self.of(self.net)
        for _ in range(feed.PER_MINUTE):
            self.anybody.get(f"{feed.PATH}?key=wrong")
        r = self.read(path, want=429)
        self.assertEqual(r["Retry-After"], "60")
        r = self.anybody.get(path, REMOTE_ADDR="198.51.100.7")
        self.assertEqual(r.status_code, 200)


class LogTests(SimpleTestCase):
    """The key stands in no log that Danbyte sets up."""

    def test_django(self):
        with self.assertLogs("django.request") as got:
            logging.getLogger("django.request").warning("other")
            with mock.patch("oncall.feed._file", return_value=None), mock.patch(
                    "auth_api.login_api._count_attempt", return_value=1):
                self.client.get(f"{feed.PATH}?key=SECRET", secure=True)
        self.assertGreater(len(got.output), 1)
        self.assertNotIn("SECRET", str(got.output))

    def test_gunicorn(self):
        log = logging.getLogger("gunicorn.access")
        had = list(log.filters)
        self.addCleanup(lambda: [setattr(logging.getLogger(n), "filters", list(had))
                                 for n in ("gunicorn.access", "gunicorn.error")])
        runpy.run_path(str(Path(settings.BASE_DIR) / "deploy/gunicorn.conf.py"))
        for name in ("gunicorn.access", "gunicorn.error"):
            with self.assertLogs(name, "INFO") as got:
                logging.getLogger(name).info(
                    '%(h)s "%(r)s" %(s)s "%(f)s"', {
                        "h": "192.0.2.1", "s": 200, "f": "-",
                        "r": f"GET {feed.PATH}?key=SECRET-_1 HTTP/1.1"})
                logging.getLogger(name).info("GET /api/devices/?key=kept")
            self.assertIn(f'192.0.2.1 "GET {feed.PATH}?*** HTTP/1.1" 200', got.output[0])
            self.assertIn("key=kept", got.output[1])

    def test_nginx(self):
        for path in ("deploy/nginx/danbyte.prod.conf.template", "deploy/nginx/danbyte.conf.template",
                     "deploy/docker/nginx.conf"):
            text = (Path(settings.BASE_DIR) / path).read_text()
            block = re.search(rf"location = {re.escape(feed.PATH)} \{{([^}}]*)\}}", text)
            self.assertIsNotNone(block, path)
            for line in ("access_log off;", "error_log /dev/null crit;", "X-Forwarded-For"):
                self.assertIn(line, block[1], path)


class TextTests(SimpleTestCase):
    def test_a_long_line_goes_on_in_the_next(self):
        for text in ("a" * 75, "a" * 76, "æ" * 200, "x" * 74 + "🙂" * 40, "e\u0301" * 90):
            body = calendar([f"X:{text}"])
            lines = body[:-2].split(b"\r\n")
            self.assertTrue(all(len(line) <= 75 for line in lines))
            self.assertEqual(body.decode().replace("\r\n ", ""), f"X:{text}\r\n")
        self.assertEqual(calendar(["X" * 75]), b"X" * 75 + b"\r\n")

    def test_escape(self):
        self.assertEqual(escape("a;b,c\\d\r\ne\rf\ng\x00\x07\th"), "a\\;b\\,c\\\\d\\ne\\nf\\ng\th")
