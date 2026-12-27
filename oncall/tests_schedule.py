"""Who is on call, from the rules alone (oncall.schedule)."""
from __future__ import annotations

import datetime as dt
import random
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from . import schedule as sc
from .schedule import Absence, Rotation, Rules, Shift

CPH = ZoneInfo("Europe/Copenhagen")
NYC = ZoneInfo("America/New_York")
UTC = dt.UTC


def utc(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text).replace(tzinfo=UTC)


def rotation(first, members, days=1, at="08:00"):
    return Rotation(dt.date.fromisoformat(first), dt.time.fromisoformat(at), days, tuple(members))


def read(spans):
    """``[(start, who or why)]``: enough to compare most answers."""
    return [(s.start.strftime("%m-%d %H:%M"), s.contact if s.state == sc.ON else s.reason or s.state)
            for s in spans]


class ClockTests(SimpleTestCase):
    def test_a_time_that_does_not_exist_is_the_moment_of_the_jump(self):
        # 2027-03-28 02:00 becomes 03:00 in Copenhagen, at 01:00 UTC.
        day = dt.date(2027, 3, 28)
        for minutes in (120, 121, 150, 179, 180):
            self.assertEqual(sc.instant(day, minutes, CPH), utc("2027-03-28T01:00"), minutes)
        self.assertEqual(sc.instant(day, 119, CPH), utc("2027-03-28T00:59"))
        # New York jumps on another day: 2027-03-14 02:00, at 07:00 UTC.
        self.assertEqual(sc.instant(dt.date(2027, 3, 14), 150, NYC), utc("2027-03-14T07:00"))

    def test_a_time_that_comes_twice_is_the_first(self):
        # 2027-10-31 03:00 becomes 02:00; 02:30 is at 00:30 and 01:30 UTC.
        self.assertEqual(sc.instant(dt.date(2027, 10, 31), 150, CPH), utc("2027-10-31T00:30"))
        self.assertEqual(sc.instant(dt.date(2027, 11, 7), 90, NYC), utc("2027-11-07T05:30"))

    def test_a_zone_that_skipped_a_whole_day(self):
        apia = ZoneInfo("Pacific/Apia")
        self.assertEqual(sc.instant(dt.date(2011, 12, 30), 600, apia), utc("2011-12-30T10:00"))

    def test_handover_keeps_to_the_wall_clock_in_spring(self):
        rules = Rules(CPH, (rotation("2027-03-27", "ab"),))
        self.assertEqual(read(rules.spans(utc("2027-03-27T07:00"), utc("2027-03-30T06:00"))), [
            ("03-27 07:00", "a"), ("03-28 06:00", "b"), ("03-29 06:00", "a")])

    def test_handover_in_the_hour_that_is_skipped_and_the_one_that_repeats(self):
        rules = Rules(CPH, (rotation("2027-03-27", "ab", at="02:30"),))
        self.assertEqual(read(rules.spans(utc("2027-03-27T12:00"), utc("2027-03-29T12:00"))), [
            ("03-27 12:00", "a"), ("03-28 01:00", "b"), ("03-29 00:30", "a")])
        rules = Rules(CPH, (rotation("2027-10-30", "ab", at="02:30"),))
        self.assertEqual(read(rules.spans(utc("2027-10-30T12:00"), utc("2027-11-01T12:00"))), [
            ("10-30 12:00", "a"), ("10-31 00:30", "b"), ("11-01 01:30", "a")])

    def test_another_zone_hands_over_on_its_own_clock(self):
        rules = Rules(NYC, (rotation("2027-03-13", "ab"),))
        self.assertEqual(read(rules.spans(utc("2027-03-13T13:00"), utc("2027-03-16T00:00"))), [
            ("03-13 13:00", "a"), ("03-14 12:00", "b"), ("03-15 12:00", "a")])


class OrderTests(SimpleTestCase):
    base = rotation("2027-01-04", "ab", days=7)

    def test_cover_in_a_shift_in_a_rotation(self):
        rules = Rules(UTC, (self.base,), (
            Shift(1, "s", utc("2027-01-05T10:00"), utc("2027-01-05T20:00")),
            Shift(2, "c", utc("2027-01-05T12:00"), utc("2027-01-05T14:00"), cover=True)))
        got = rules.spans(utc("2027-01-05T00:00"), utc("2027-01-06T00:00"))
        self.assertEqual(read(got), [
            ("01-05 00:00", "a"), ("01-05 10:00", "s"), ("01-05 12:00", "c"),
            ("01-05 14:00", "s"), ("01-05 20:00", "a")])
        self.assertEqual([s.source for s in got],
                         ["rotation", "shift", "cover", "shift", "rotation"])
        self.assertEqual([s.shift for s in got], [None, 1, 2, 1, None])

    def test_two_of_one_kind_the_last_to_start_then_the_newest(self):
        long = Shift(1, "x", utc("2027-01-05T08:00"), utc("2027-01-05T20:00"), made=utc("2027-01-04T09:00"))
        late = Shift(2, "y", utc("2027-01-05T10:00"), utc("2027-01-05T12:00"), made=utc("2027-01-01T00:00"))
        rules = Rules(UTC, shifts=(long, late))
        self.assertEqual(read(rules.spans(long.start, long.end)), [
            ("01-05 08:00", "x"), ("01-05 10:00", "y"), ("01-05 12:00", "x")])
        same = Shift(3, "z", long.start, long.end, made=utc("2027-01-04T10:00"))
        for shifts in ((long, same), (same, long)):
            self.assertEqual(read(Rules(UTC, shifts=shifts).spans(long.start, long.end)),
                             [("01-05 08:00", "z")])

    def test_a_rotation_changed_from_a_later_day(self):
        """The turn before runs until the handover of that day."""
        rules = Rules(UTC, (self.base, rotation("2027-01-13", "cd", at="12:00")))
        self.assertEqual(read(rules.spans(utc("2027-01-04T08:00"), utc("2027-01-15T00:00"))), [
            ("01-04 08:00", "a"), ("01-11 08:00", "b"), ("01-13 12:00", "c"),
            ("01-14 12:00", "d")])

    def test_nothing_planned(self):
        self.assertEqual(read(Rules(UTC).spans(utc("2027-01-01T00:00"), utc("2027-01-02T00:00"))),
                         [("01-01 00:00", "nobody")])
        before = Rules(UTC, (self.base,)).spans(utc("2027-01-04T00:00"), utc("2027-01-05T00:00"))
        self.assertEqual(read(before), [("01-04 00:00", "nobody"), ("01-04 08:00", "a")])

    def test_one_person_is_one_span(self):
        rules = Rules(UTC, (rotation("2027-01-01", "a"),))
        self.assertEqual(len(rules.spans(utc("2027-01-02T00:00"), utc("2027-02-02T00:00"))), 1)


class AwayTests(SimpleTestCase):
    def rules(self, *absences, members="abc", **more):
        return Rules(UTC, (rotation("2027-01-04", members),), absences=absences, **more)

    window = (utc("2027-01-04T08:00"), utc("2027-01-07T08:00"))

    def test_the_next_takes_over_for_the_part_away(self):
        """Away over a handover: the end of one turn; the next is b's anyway."""
        got = self.rules(Absence("a", utc("2027-01-04T20:00"), utc("2027-01-05T12:00"))).spans(*self.window)
        self.assertEqual(read(got), [
            ("01-04 08:00", "a"), ("01-04 20:00", "b"), ("01-05 08:00", "b"), ("01-06 08:00", "c")])
        self.assertEqual((got[1].source, got[1].instead_of), ("rotation", "a"))
        self.assertIsNone(got[2].instead_of)

    def test_two_away_over_a_handover(self):
        away = [Absence(p, utc("2027-01-04T20:00"), utc("2027-01-05T20:00")) for p in "ab"]
        got = self.rules(*away).spans(*self.window)
        self.assertEqual(read(got), [
            ("01-04 08:00", "a"), ("01-04 20:00", "c"), ("01-05 08:00", "c"),
            ("01-05 20:00", "b"), ("01-06 08:00", "c")])

    def test_a_cover_named_with_the_absence(self):
        got = self.rules(Absence("a", *self.window, cover="z")).spans(*self.window)
        self.assertEqual((got[0].contact, got[0].source, got[0].instead_of), ("z", "away_cover", "a"))

    def test_a_cover_who_is_away_too(self):
        got = self.rules(Absence("a", *self.window, cover="b"), Absence("b", *self.window),
                         ).spans(*self.window)
        self.assertEqual(read(got), [("01-04 08:00", "c"), ("01-05 08:00", "c"), ("01-06 08:00", "c")])

    def test_everybody_away_is_a_gap(self):
        got = self.rules(*(Absence(p, *self.window) for p in "abc")).spans(*self.window)
        self.assertEqual([(s.state, s.reason, s.contact) for s in got],
                         [("gap", "away", "a"), ("gap", "away", "b"), ("gap", "away", "c")])

    def test_a_shift_by_hand_goes_to_its_cover_or_nobody(self):
        shift = Shift(1, "a", *self.window)
        got = self.rules(Absence("a", *self.window), shifts=(shift,)).spans(*self.window)
        self.assertEqual([(s.state, s.reason, s.contact, s.shift) for s in got], [("gap", "away", "a", 1)])
        got = self.rules(Absence("a", *self.window, cover="z"), shifts=(shift,)).spans(*self.window)
        self.assertEqual(read(got), [("01-04 08:00", "z")])

    def test_who_cannot_be_reached_is_not_skipped(self):
        for reason in ("account_off", "no_email"):
            got = self.rules(unreachable={"b": reason}).spans(*self.window)
            self.assertEqual(read(got), [
                ("01-04 08:00", "a"), ("01-05 08:00", reason), ("01-06 08:00", "c")])
            self.assertEqual(got[1].contact, "b")
        # Nor when standing in for somebody.
        got = self.rules(Absence("a", *self.window), unreachable={"b": "no_email"}).spans(*self.window)
        self.assertEqual((got[0].state, got[0].contact, got[0].instead_of), ("gap", "b", "a"))


class HoursTests(SimpleTestCase):
    def test_a_night_over_midnight_is_one_span(self):
        rules = Rules(CPH, (rotation("2027-01-01", "a"),),
                      hours={"0": [["22:00", "24:00"]], "1": [["00:00", "06:00"]]})
        got = rules.spans(utc("2027-01-04T00:00"), utc("2027-01-06T00:00"))
        self.assertEqual(read(got), [
            ("01-04 00:00", "off_hours"), ("01-04 21:00", "a"), ("01-05 05:00", "off_hours")])

    def test_hours_on_the_night_the_clocks_change(self):
        hours = {"6": [["01:00", "02:30"], ["03:30", "05:00"]]}
        rules = Rules(CPH, (rotation("2027-01-01", "a"),), hours=hours)
        spring = rules.spans(utc("2027-03-28T00:00"), utc("2027-03-28T12:00"))
        self.assertEqual(read(spring), [("03-28 00:00", "a"), ("03-28 01:00", "off_hours"),
                                        ("03-28 01:30", "a"), ("03-28 03:00", "off_hours")])
        autumn = rules.spans(utc("2027-10-30T23:00"), utc("2027-10-31T12:00"))
        self.assertEqual(read(autumn), [("10-30 23:00", "a"), ("10-31 00:30", "off_hours"),
                                        ("10-31 02:30", "a"), ("10-31 04:00", "off_hours")])

    def test_always_open_has_no_seams(self):
        rules = Rules(CPH, (rotation("2027-01-01", "a"),),
                      hours={str(d): [["00:00", "24:00"]] for d in range(7)})
        self.assertEqual(len(rules.spans(utc("2027-03-01T00:00"), utc("2027-04-20T00:00"))), 1)


class NowTests(SimpleTestCase):
    def test_now_and_next(self):
        rules = Rules(UTC, (rotation("2027-01-04", "ab", days=30),))
        span, ends, after = rules.at(utc("2027-02-10T00:00"))
        self.assertEqual((span.contact, span.start, span.end, ends),
                         ("b", utc("2027-02-03T08:00"), utc("2027-03-05T08:00"), True))
        self.assertEqual((after.contact, after.start), ("a", span.end))

    def test_one_person_for_ever(self):
        span, ends, after = Rules(UTC, (rotation("2026-01-04", "a"),)).at(utc("2027-02-10T00:00"))
        self.assertEqual((span.contact, ends, after), ("a", False, None))

    def test_next_skips_the_evening_of_the_same_person(self):
        hours = {str(d): [["08:00", "16:00"]] for d in range(5)}
        rules = Rules(UTC, (rotation("2027-01-04", "ab", days=7),), hours=hours)
        span, _, after = rules.at(utc("2027-01-05T10:00"))
        self.assertEqual((span.contact, span.end), ("a", utc("2027-01-05T16:00")))
        self.assertEqual((after.contact, after.start), ("b", utc("2027-01-11T08:00")))
        # In the evening it is whoever begins next, the same person or not.
        span, _, after = rules.at(utc("2027-01-05T20:00"))
        self.assertEqual((span.state, after.contact, after.start),
                         ("off_hours", "a", utc("2027-01-06T08:00")))


class RandomTests(SimpleTestCase):
    def rules(self, rnd, begin):
        def moment():
            return begin + dt.timedelta(minutes=rnd.randrange(-20000, 80000))

        def period():
            a = moment()
            return a, a + dt.timedelta(minutes=rnd.randrange(1, 20000))

        def hours():
            if rnd.random() < 0.5:
                return {}
            out = {}
            for d in range(7):
                a, b, c, e = sorted(rnd.sample(range(0, 1441, 30), 4))
                out[str(d)] = [[f"{x // 60:02}:{x % 60:02}" for x in p] for p in ((a, b), (c, e))]
            return out

        zone = rnd.choice([CPH, NYC, UTC, ZoneInfo("Australia/Lord_Howe"), ZoneInfo("Asia/Kathmandu")])
        return Rules(
            zone,
            tuple(Rotation(begin.date() + dt.timedelta(days=n * 11 - rnd.randrange(12)),
                           dt.time(rnd.randrange(24), rnd.choice([0, 30])), rnd.randrange(1, 9),
                           tuple(rnd.sample("abcdef", rnd.randrange(1, 6))),
                           name=rnd.choice(["", "", "Day", "Night"]), hours=hours())
                  for n in range(rnd.randrange(4))),
            tuple(Shift(n, rnd.choice("abcdef"), *period(), cover=rnd.random() < 0.4, made=moment())
                  for n in range(rnd.randrange(6))),
            tuple(Absence(rnd.choice("abcdef"), *period(), cover=rnd.choice([None, *"abc"]), made=moment())
                  for _ in range(rnd.randrange(6))),
            hours(), {"f": "no_email"} if rnd.random() < 0.3 else {})

    def test_spans_cover_the_window_and_say_what_holds_at_each_moment(self):
        for seed in range(400):
            rnd = random.Random(seed)
            begin = rnd.choice([utc("2027-03-20T00:00"), utc("2027-10-25T00:00"), utc("2027-03-10T00:00")])
            rules = self.rules(rnd, begin)
            end = begin + dt.timedelta(minutes=rnd.randrange(1, 60000))
            spans = rules.spans(begin, end)
            with self.subTest(seed=seed):
                self.assertEqual((spans[0].start, spans[-1].end), (begin, end))
                for a, b in zip(spans, spans[1:], strict=False):
                    self.assertEqual(a.end, b.start)
                    self.assertNotEqual(a.answer, b.answer)
                self.assertTrue(all(s.start < s.end for s in spans))
                # Asked about one minute alone, the answer is the same: nothing
                # changes inside a span without a cut.
                for _ in range(12):
                    t = begin + dt.timedelta(
                        minutes=rnd.randrange(int((end - begin).total_seconds()) // 60))
                    one = rules.spans(t, t + dt.timedelta(minutes=1))
                    held = next(s for s in spans if s.start <= t < s.end)
                    self.assertEqual(one[0].answer, held.answer)
                    if one[0].start != t or len(one) > 1:
                        self.assertEqual(held.end, one[0].end)
                now, _, _ = rules.at(begin + (end - begin) / 2)
                self.assertTrue(now.start <= begin + (end - begin) / 2 < now.end)


class StandbyTests(SimpleTestCase):
    """Anna with Carla on standby, then Bo with David; each has a day."""

    def rules(self, *absences):
        r = Rotation(dt.date(2027, 1, 4), dt.time(8), 1, ("anna", "bo"), ("carla", "david"))
        return Rules(UTC, (r,), absences=absences)

    def away(self, who, cover=None):
        return Absence(who, utc("2027-01-01T00:00"), utc("2027-02-01T00:00"), cover)

    def test_the_standby_changes_with_the_turn(self):
        rules = self.rules()
        self.assertEqual([rules.standby(utc(f"2027-01-0{d}T09:00")) for d in (4, 5, 6)],
                         ["carla", "david", "carla"])
        self.assertIsNone(rules.standby(utc("2027-01-04T07:00")))

    def test_a_standby_who_is_away(self):
        day = utc("2027-01-04T09:00")
        self.assertIsNone(self.rules(self.away("carla")).standby(day))
        self.assertEqual(self.rules(self.away("carla", "eva")).standby(day), "eva")
        both = self.rules(self.away("carla", "eva"), self.away("eva"))
        self.assertIsNone(both.standby(day))

    def test_the_standby_takes_the_turn_of_somebody_away(self):
        day = utc("2027-01-04T09:00")
        span, _, _ = self.rules(self.away("anna")).at(day)
        self.assertEqual((span.contact, span.instead_of), ("carla", "anna"))
        span, _, _ = self.rules(self.away("anna", "eva")).at(day)
        self.assertEqual(span.contact, "eva")
        span, _, _ = self.rules(self.away("anna"), self.away("carla")).at(day)
        self.assertEqual(span.contact, "bo")

    def test_a_standby_is_part_of_the_team(self):
        self.assertEqual(self.rules().part_of(utc("2027-01-04T09:00")),
                         {"anna", "bo", "carla", "david"})


class SeveralRotationsTests(SimpleTestCase):
    """Days for a week with Anna and Bo, nights with Carla and David."""

    DAYS = {str(d): [["08:00", "20:00"]] for d in range(7)}
    NIGHTS = {str(d): [["00:00", "08:00"], ["20:00", "24:00"]] for d in range(7)}

    def rules(self, *more, day=None, **kw):
        first = dt.date(2027, 1, 4)
        return Rules(CPH, (
            Rotation(first, dt.time(8), 7, ("anna", "bo"), ("eva", None), "Day", day or self.DAYS),
            Rotation(first, dt.time(20), 7, ("carla", "david"), (), "Night", self.NIGHTS),
            *more), **kw)

    def test_day_and_night(self):
        spans = self.rules().spans(utc("2027-01-09T07:00"), utc("2027-01-12T07:00"))
        self.assertEqual([(*r, s.rotation) for r, s in zip(read(spans), spans, strict=True)], [
            ("01-09 07:00", "anna", "Day"), ("01-09 19:00", "carla", "Night"),
            ("01-10 07:00", "anna", "Day"), ("01-10 19:00", "carla", "Night"),
            ("01-11 07:00", "bo", "Day"), ("01-11 19:00", "david", "Night")])

    def test_who_is_next_and_the_standby_are_of_the_rotation_that_counts(self):
        rules, day, night = self.rules(), utc("2027-01-05T12:00"), utc("2027-01-05T22:00")
        self.assertEqual(rules.order(day), ["anna", "bo"])
        self.assertEqual(rules.order(night), ["carla", "david"])
        self.assertEqual((rules.standby(day), rules.standby(night)), ("eva", None))
        self.assertEqual(rules.part_of(day), {"anna", "bo", "carla", "david", "eva"})
        span, _, after = rules.at(day)
        self.assertEqual((span.contact, after.contact), ("anna", "carla"))

    def test_hours_that_leave_a_gap(self):
        rules = self.rules(day={str(d): [["10:00", "20:00"]] for d in range(7)})
        spans = rules.spans(utc("2027-01-05T07:00"), utc("2027-01-05T10:00"))
        self.assertEqual(read(spans), [("01-05 07:00", "nobody"), ("01-05 09:00", "anna")])

    def test_one_with_hours_goes_before_one_without(self):
        always = Rotation(dt.date(2027, 1, 4), dt.time(8), 1, ("zoe",))
        rules = Rules(UTC, (always, Rotation(
            dt.date(2027, 1, 4), dt.time(8), 1, ("carla",), (), "Night", self.NIGHTS)))
        spans = rules.spans(utc("2027-01-05T08:00"), utc("2027-01-06T08:00"))
        self.assertEqual(read(spans), [("01-05 08:00", "zoe"), ("01-05 20:00", "carla")])

    def test_a_new_order_replaces_only_its_own(self):
        later = Rotation(dt.date(2027, 1, 6), dt.time(8), 1, ("eva",), (), "Day", self.DAYS)
        rules = self.rules(later)
        self.assertEqual([rules.at(utc(t))[0].contact for t in (
            "2027-01-05T12:00", "2027-01-05T22:00", "2027-01-06T12:00", "2027-01-06T22:00")],
            ["anna", "carla", "eva", "carla"])

    def test_away_is_covered_from_the_same_rotation(self):
        away = Absence("carla", utc("2027-01-01T00:00"), utc("2027-02-01T00:00"))
        span, _, _ = self.rules(absences=(away,)).at(utc("2027-01-05T22:00"))
        self.assertEqual((span.contact, span.instead_of, span.rotation), ("david", "carla", "Night"))

    def test_the_night_the_clocks_change(self):
        spans = self.rules().spans(utc("2027-03-27T12:00"), utc("2027-03-28T12:00"))
        self.assertEqual([s.start for s in spans[1:]], [utc("2027-03-27T19:00"), utc("2027-03-28T06:00")])
