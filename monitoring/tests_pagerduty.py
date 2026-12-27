"""PagerDuty: the region, the API key, and acknowledging both ways (#245).
Everything goes to a made-up PagerDuty; nothing leaves the test."""
from __future__ import annotations

import datetime as dt
from email.utils import format_datetime
from io import StringIO
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.db import DatabaseError
from django.utils import timezone

from api.models import IPAddress, Prefix
from api.test_utils import status_for
from core.models import ScheduledRun, Tenant
from monitoring import notify
from monitoring import pagerduty_sync as sync
from monitoring.alerts import set_acknowledged
from monitoring.models import Alert, NotificationChannel, PagerDutyIncident
from oncall.tests_steps import Alerts
from problems import work
from problems.models import EVERYBODY, Problem
from problems.tests_base import Base as ProblemBase

CHANNELS = "/api/monitoring/channels/"
KEY = "u+ZZAPIKEY"
ROUTING = "ZZROUTINGKEY"
MIN = dt.timedelta(minutes=1)


class Answer:
    def __init__(self, data=None, status=200, headers=None):
        self.data, self.status_code, self.headers = data, status, headers or {}

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


class PagerDuty:
    """Takes events, by region. Mix in before a TestCase."""

    def listen(self):
        #: ``(host, event)`` of what was sent, and what the next ones answer.
        self.sent, self.answers = [], []
        patch = mock.patch("monitoring.notify.safe_post", side_effect=self._post)
        patch.start()
        self.addCleanup(patch.stop)
        #: What the REST API has, by path, and what it was asked: ``(host, path)``.
        self.has, self.asked = {"/incidents": {"incidents": []}}, []
        patch = mock.patch("monitoring.pagerduty.safe_get", side_effect=self._get)
        patch.start()
        self.addCleanup(patch.stop)

    def _get(self, url, params=None, headers=None, **kw):
        host, path = url.removeprefix("https://").split("/", 1)
        self.assertEqual(headers["Authorization"], f"Token token={KEY}")
        self.asked.append((host, f"/{path}"))
        found = self.has.get((host, f"/{path}"), self.has.get(f"/{path}", 404))
        if callable(found):
            found = found(params)
        if isinstance(found, Exception):
            raise found
        return found if isinstance(found, Answer) else (
            Answer({}, found) if isinstance(found, int) else Answer(found))

    def _post(self, url, json=None, **kw):
        host, path = url.removeprefix("https://").split("/", 1)
        self.assertEqual(path, "v2/enqueue")
        self.sent.append((host, json))
        found = self.answers.pop(0) if self.answers else 202
        if isinstance(found, Exception):
            raise found
        return found if isinstance(found, Answer) else Answer({}, found)

    def pd(self, *teams, name="PagerDuty", tenant=None, api_key=KEY, **kw):
        c = NotificationChannel.objects.create(
            tenant=tenant or self.tenant, name=name, kind="pagerduty",
            secrets={"routing_key": ROUTING, **({"api_key": api_key} if api_key else {})}, **kw)
        c.oncall_teams.set(teams)
        return c


class ChannelTests(PagerDuty, Alerts):
    def setUp(self):
        super().setUp()
        self.listen()
        self.login(self.admin)

    def make(self, want=201, **config):
        return self.post(CHANNELS, want, name="PD", kind="pagerduty",
                         config={"routing_key": ROUTING, **config})

    def test_the_api_key_never_comes_back(self):
        made = self.make(api_key=KEY)
        url = f"{CHANNELS}{made['id']}/"
        for got in (made, self.get(url), self.get(CHANNELS), self.patch(url, name="PD 2")):
            self.assertNotIn(KEY, str(got))
        self.assertTrue(made["api_key_set"])
        self.assertEqual(NotificationChannel.objects.get(pk=made["id"]).secrets,
                         {"routing_key": ROUTING, "api_key": KEY})
        from audit.models import ChangeLogEntry

        self.assertNotIn(KEY, str(list(ChangeLogEntry.objects.values())))

    def test_the_api_key_can_be_kept_and_removed(self):
        url = f"{CHANNELS}{self.make(api_key=KEY)['id']}/"
        self.assertTrue(self.patch(url, config={"region": "eu"})["api_key_set"])
        got = self.patch(url, config={"api_key": ""})
        self.assertEqual((got["api_key_set"], got["routing_key_set"]), (False, True))
        # What isn't sent stays as it was.
        self.assertEqual(got["config"], {"region": "eu"})

    def test_a_key_with_an_odd_character_is_refused_without_repeating_it(self):
        for bad in (f"{KEY}\nX-Other: 1", f"{KEY} x", "nøgle"):
            self.assertNotIn(bad[:5], str(self.make(400, api_key=bad)))

    def test_events_go_to_the_region(self):
        for region, host in (("us", "events.pagerduty.com"), ("eu", "events.eu.pagerduty.com")):
            made = self.make(region=region)
            channel = NotificationChannel.objects.get(pk=made["id"])
            self.assertEqual(made["config"], {"region": region})
            notify._dispatch_to_channel(channel, self.alert(), "firing", "10.0.0.1")
            notify.notify_plain(channel, "Backup failed")
            self.assertEqual([h for h, _e in self.sent[-2:]], [host, host])
            channel.delete()

    def test_only_a_region_is_taken(self):
        for bad in ("evil.example", "eu.pagerduty.com", ["eu"], {"a": 1}):
            self.make(400, region=bad)
        self.assertEqual(self.make()["config"], {"region": "us"})


class Both(PagerDuty, Alerts):
    """One PagerDuty channel and one alert it sent."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.listen()
        self.chan = self.pd()
        self.a = self.alert()
        self.fire(self.a)
        self.sent.clear()

    def fire(self, *alerts, event="firing"):
        with self.captureOnCommitCallbacks(execute=True):
            for a in alerts:
                notify.notify_alert(a, event)

    def ack(self, alert, on=True, **kw):
        with self.captureOnCommitCallbacks(execute=True):
            set_acknowledged(alert, on, **kw)

    def told(self):
        """``(action, key)`` of the events since the last time."""
        out = [(e["event_action"], e["dedup_key"]) for _h, e in self.sent]
        self.sent.clear()
        return out

    def their_alert(self):
        """One of another tenant, with the same key."""
        prefix = Prefix.objects.create(
            tenant=self.other, cidr="10.0.0.0/8", status=status_for(self.other, "container"))
        ip = IPAddress.objects.create(tenant=self.other, ip_address="10.1.0.1", prefix=prefix)
        return self.alert(tenant=self.other, template=None, target_ip=ip,
                          dedup_key=self.a.dedup_key)

    def row(self, alert=None):
        return PagerDutyIncident.objects.filter(alert=alert or self.a).first()


    def acked(self, *keys, at=None, who="Cas Jansen", kind="user_reference", **kw):
        """An incident with these alerts, that somebody acknowledged."""
        self.n_inc = getattr(self, "n_inc", 0) + 1
        pk = f"Q{self.n_inc}"
        self.has[f"/incidents/{pk}/alerts"] = {"alerts": [{"alert_key": k} for k in keys]}
        return {"id": pk, "status": "acknowledged", "incident_key": None,
                "alert_counts": {"all": len(keys)}, "acknowledgements": [{
                    "at": (at or timezone.now()).isoformat(),
                    "acknowledger": {"type": kind, "summary": who}}], **kw}

    def theirs(self, *incidents, **more):
        self.has["/incidents"] = {"incidents": list(incidents), **more}

    def job(self):
        with self.captureOnCommitCallbacks(execute=True):
            return sync.run_all()


class ToPagerDutyTests(Both):
    def test_an_alert_acknowledged_here_is_acknowledged_there(self):
        self.ack(self.a, actor=self.admin)
        self.assertEqual(self.sent, [("events.pagerduty.com", {
            "routing_key": ROUTING, "event_action": "acknowledge", "dedup_key": self.a.dedup_key})])
        self.told()
        sync.push(str(self.tenant.pk))
        self.assertEqual(self.told(), [])

    def test_without_an_api_key_too(self):
        NotificationChannel.objects.filter(pk=self.chan.pk).update(
            secrets={"routing_key": ROUTING})
        self.ack(self.a)
        self.assertEqual(self.told(), [("acknowledge", self.a.dedup_key)])

    def test_only_what_the_channel_sent(self):
        self.chan.min_severity = "critical"
        self.chan.save()
        quiet = self.alert(severity="info")
        self.fire(quiet)
        self.ack(quiet)
        self.assertEqual(self.told(), [])
        # Its filters now don't matter: PagerDuty has the incident.
        self.chan.on_statuses = ["degraded"]
        self.chan.save()
        self.ack(self.a)
        self.assertEqual(self.told(), [("acknowledge", self.a.dedup_key)])

    def test_the_same_key_in_another_tenant(self):
        theirs = self.pd(tenant=self.other, name="Theirs")
        alert = self.their_alert()
        self.fire(alert)
        self.sent.clear()
        self.ack(self.a)
        self.assertEqual(self.told(), [("acknowledge", self.a.dedup_key)])
        self.assertIsNone(self.row(alert).acked_at)
        self.assertEqual(self.row(alert).channel, theirs)

    def test_one_that_is_refused_is_sent_by_the_job(self):
        self.answers = [500]
        self.ack(self.a)
        self.assertIsNone(self.row().acked_at)
        self.told()
        sync.run_all()
        self.assertEqual(self.told(), [("acknowledge", self.a.dedup_key)])
        self.assertIsNotNone(self.row().acked_at)

    def test_one_channel_does_not_stop_the_next(self):
        self.pd(name="Second")
        b = self.alert()
        self.fire(b)
        self.told()
        self.answers = [ConnectionError("no")]
        self.ack(b)
        self.assertEqual(len(self.told()), 2)

    def test_too_many_events_waits_longer_each_time(self):
        self.answers = [Answer({}, 429, {"Retry-After": "5000"})]
        self.ack(self.a)
        self.told()
        with mock.patch.object(cache, "set", wraps=cache.set) as put:
            sync.run_all()
            self.assertEqual(self.told(), [])
            for _n in range(6):
                cache.delete(f"pagerduty:wait:events:{self.chan.pk}")
                self.answers = [429]
                sync.run_all()
        waits = [c.args[2] for c in put.call_args_list if ":wait:" in c.args[0]]
        self.assertEqual(waits, [120, 240, 480, 900, 900, 900])

    def test_taken_back_and_acknowledged_again(self):
        self.ack(self.a)
        self.told()
        self.ack(self.a, False)
        sync.run_all()
        self.assertEqual(self.told(), [])  # PagerDuty can't take it back
        self.ack(self.a)
        self.assertEqual(self.told(), [("acknowledge", self.a.dedup_key)])

    def test_acknowledged_while_it_was_being_sent(self):
        b = self.alert()
        Alert.objects.filter(pk=b.pk).update(acknowledged_at=timezone.now())
        self.fire(b)
        self.assertEqual(self.told(), [("trigger", b.dedup_key), ("acknowledge", b.dedup_key)])

    def test_over_while_it_was_being_sent(self):
        b = self.alert()
        Alert.objects.filter(pk=b.pk).update(status="resolved")
        self.fire(b)
        self.assertEqual(self.told(), [("trigger", b.dedup_key), ("resolve", b.dedup_key)])
        self.assertIsNone(self.row(b))

    def test_an_end_that_is_refused_is_sent_again(self):
        self.resolve(self.a)
        self.answers = [503]
        self.fire(self.a, event="resolved")
        self.told()
        sync.run_all()
        self.assertEqual(self.told(), [])  # not at the same moment as the sender
        PagerDutyIncident.objects.update(over_at=timezone.now() - 2 * MIN)
        sync.run_all()
        self.assertEqual(self.told(), [("resolve", self.a.dedup_key)])
        self.assertIsNone(self.row())

    def test_an_old_end_does_not_close_the_next_outage(self):
        self.resolve(self.a)
        self.answers = [503]
        self.fire(self.a, event="resolved")
        PagerDutyIncident.objects.update(over_at=timezone.now() - 2 * MIN)
        again = self.alert(dedup_key=self.a.dedup_key, target_ip=self.a.target_ip)
        self.fire(again)
        self.told()
        sync.run_all()
        self.assertEqual(self.told(), [])
        self.assertIsNone(self.row())
        self.assertIsNotNone(self.row(again))

    def test_sent_again_after_an_end_that_was_refused(self):
        self.answers = [503]
        self.fire(self.a, event="resolved")
        self.assertIsNotNone(self.row().over_at)
        self.fire(self.a)
        self.assertIsNone(self.row().over_at)

    def test_the_end_takes_the_row(self):
        self.resolve(self.a)
        self.fire(self.a, event="resolved")
        self.assertEqual(self.told(), [("resolve", self.a.dedup_key)])
        self.assertFalse(PagerDutyIncident.objects.exists())

    def test_the_alert_goes_out_when_it_cannot_be_kept(self):
        with mock.patch("monitoring.pagerduty_sync._rows", side_effect=DatabaseError):
            self.fire(b := self.alert())
        self.assertEqual(self.told(), [("trigger", b.dedup_key)])

    def test_a_channel_that_is_off_and_a_tenant_that_is_off(self):
        NotificationChannel.objects.update(enabled=False)
        self.ack(self.a)
        NotificationChannel.objects.update(enabled=True)
        Tenant.objects.filter(pk=self.tenant.pk).update(is_active=False)
        sync.run_all()
        self.assertEqual(self.told(), [])


class FromPagerDutyTests(Both):
    def open(self, alert=None):
        alert = Alert.objects.get(pk=(alert or self.a).pk)
        return alert.status == "firing" and alert.acknowledged_at is None

    def test_an_incident_acknowledged_there(self):
        self.theirs(self.acked(self.a.dedup_key))
        self.assertEqual(self.job()["read"], 1)
        self.a.refresh_from_db()
        self.assertEqual((self.a.status, self.a.acknowledged_by_other),
                         ("firing", "Cas Jansen (PagerDuty)"))
        self.login(self.admin)
        row = self.get("/api/monitoring/alerts/")["results"][0]
        self.assertEqual((row["acknowledged"], row["acknowledged_by_name"]),
                         (True, "Cas Jansen (PagerDuty)"))

    def test_it_does_not_go_round(self):
        self.theirs(self.acked(self.a.dedup_key))
        for _n in range(3):
            self.job()
        self.assertEqual(self.told(), [])
        self.asked.clear()
        self.job()
        self.assertEqual(self.asked, [])  # nothing is open, so nothing is asked

    def test_our_own_event_there_is_nobody(self):
        self.ack(self.a)
        self.ack(self.a, False)
        self.theirs(self.acked(self.a.dedup_key, who="Danbyte", kind="service_reference",
                               at=timezone.now() + MIN))
        self.job()
        self.assertTrue(self.open())

    def test_taken_back_here_stays_open_until_somebody_does_it_again(self):
        self.theirs(self.acked(self.a.dedup_key))
        self.job()
        self.a.refresh_from_db()
        self.ack(self.a, False)
        self.told()
        self.job()
        self.assertTrue(self.open())
        self.theirs(self.acked(self.a.dedup_key, at=timezone.now() + MIN))
        self.job()
        self.assertFalse(self.open())
        self.assertEqual(self.told(), [])

    def test_only_what_this_channel_sent(self):
        """Not what another channel or tenant sent, also with the same key."""
        never = self.alert()
        other = self.their_alert()
        self.pd(tenant=self.other, name="Theirs", api_key="")
        self.fire(other)
        PagerDutyIncident.objects.filter(alert=self.a).delete()
        b = self.alert()
        self.fire(b)
        self.theirs(self.acked(never.dedup_key), self.acked(other.dedup_key))
        self.assertEqual(self.job()["read"], 0)
        for alert in (never, other, self.a, b):
            self.assertTrue(self.open(alert))

    def test_the_same_key_in_another_tenant(self):
        other = self.their_alert()
        self.pd(tenant=self.other, name="Theirs", api_key="")
        self.fire(other)
        self.theirs(self.acked(self.a.dedup_key))
        self.assertEqual(self.job()["read"], 1)
        self.assertEqual((self.open(), self.open(other)), (False, True))

    def test_one_that_closed_meanwhile(self):
        def closes(params):
            self.resolve(self.a)
            return {"incidents": [self.acked(self.a.dedup_key)]}

        self.has["/incidents"] = closes
        self.assertEqual(self.job()["read"], 0)
        self.a.refresh_from_db()
        self.assertEqual((self.a.status, self.a.acknowledged_at), ("resolved", None))

    def test_one_from_the_outage_before(self):
        self.theirs(self.acked(self.a.dedup_key, at=self.now - MIN))
        self.assertEqual(self.job()["read"], 0)

    def test_a_clock_that_is_ahead(self):
        """Ours, by an hour: the times of PagerDuty all look too old."""
        there = timezone.now() - 60 * MIN
        self.has["/incidents"] = Answer(
            {"incidents": [self.acked(self.a.dedup_key, at=there)]},
            headers={"Date": format_datetime(there)})
        self.assertEqual(self.job()["read"], 1)

    def test_several_alerts_in_one_incident(self):
        b, c = self.alert(), self.alert()
        self.fire(b)
        self.theirs(self.acked(self.a.dedup_key, b.dedup_key, incident_key=self.a.dedup_key))
        self.assertEqual(self.job()["read"], 2)
        self.assertEqual([self.open(x) for x in (self.a, b, c)], [False, False, True])

    def test_an_incident_of_something_else_is_looked_into_once(self):
        self.theirs(self.acked("x"))
        self.job()
        self.job()
        self.assertEqual(sum(p.endswith("/alerts") for _h, p in self.asked), 1)
        self.theirs(self.acked("x", incident_key="x"))
        self.asked.clear()
        self.job()
        self.assertEqual(len(self.asked), 1)

    def test_not_more_than_so_many_questions(self):
        def full(params):
            return {"incidents": [self.acked("x") for _n in range(100)], "more": True}

        self.has["/incidents"] = full
        self.job()
        self.assertEqual(len(self.asked), sync.PAGES + sync.LOOKUPS)
        self.asked.clear()
        with mock.patch("monitoring.pagerduty_sync.BUDGET", 0):
            self.job()
        self.assertEqual(self.asked, [])

    def test_the_next_page(self):
        first = [self.acked("x", at=self.now - 9 * MIN)]
        self.has["/incidents"] = lambda p: (
            {"incidents": first, "more": True} if not p["offset"]
            else {"incidents": [self.acked(self.a.dedup_key)], "more": False})
        self.assertEqual(self.job()["read"], 1)

    def test_without_a_key_or_open_alerts_nothing_is_asked(self):
        NotificationChannel.objects.update(secrets={"routing_key": ROUTING})
        self.job()
        NotificationChannel.objects.update(secrets={"routing_key": ROUTING, "api_key": KEY})
        self.resolve(self.a)
        self.job()
        self.assertEqual(self.asked, [])

    def test_odd_answers_change_nothing(self):
        good = self.acked(self.a.dedup_key)
        for odd in (None, [], "x", {}, {"incidents": None}, {"incidents": ["x", None, {}]},
                    ValueError("no JSON"),
                    *({"incidents": [{**good, **change}]} for change in (
                        {"status": "resolved"}, {"status": None}, {"acknowledgements": None},
                        {"acknowledgements": ["x"]}, {"id": "../users"}, {"id": None},
                        {"acknowledgements": [{"at": "yesterday", "acknowledger": {
                            "type": "user_reference"}}]},
                        {"acknowledgements": [{"at": "2099-99-99T00:00:00Z", "acknowledger": {
                            "type": "user_reference"}}]},
                        {"acknowledgements": [{"at": timezone.now().isoformat()}]}))):
            cache.clear()
            self.has["/incidents"] = Answer(odd)
            self.assertEqual(self.job()["read"], 0, odd)
            self.assertTrue(self.open())
        for bad in (400, 404, 500, 302, ConnectionError(KEY)):
            cache.clear()
            self.has["/incidents"] = bad
            self.assertEqual(self.job()["failed"], 1)
            self.assertTrue(self.open())

    def test_what_went_wrong_is_on_the_channel_until_it_works(self):
        def said():
            self.login(self.admin)
            return self.get(f"{CHANNELS}{self.chan.pk}/")["sync_error"]

        for status, words in ((401, "doesn't accept the API key"), (403, "no right to read"),
                              (ConnectionError(KEY), "could not be reached")):
            cache.clear()
            self.has["/incidents"] = status
            with self.assertLogs("monitoring.pagerduty") as log:
                self.job()
            self.assertIn(words, said())
            self.assertNotIn(KEY, said() + str(log.output))
        self.theirs()
        self.job()
        self.assertEqual(said(), "")

    def test_a_new_key_is_tried_at_once(self):
        self.has["/incidents"] = 401
        self.job()
        self.theirs(self.acked(self.a.dedup_key))
        self.assertEqual(self.job()["read"], 0)
        self.login(self.admin)
        got = self.patch(f"{CHANNELS}{self.chan.pk}/", config={"api_key": KEY})
        self.assertEqual(got["sync_error"], "")
        self.assertEqual(self.job()["read"], 1)

    def test_asked_too_often_waits(self):
        self.has["/incidents"] = Answer({}, 429, {"ratelimit-reset": "200"})
        with mock.patch.object(cache, "set", wraps=cache.set) as put:
            self.job()
        self.assertIn(200, [c.args[2] for c in put.call_args_list if ":wait:" in c.args[0]])
        self.asked.clear()
        self.job()
        self.assertEqual(self.asked, [])
        # Telling PagerDuty goes on.
        self.ack(self.a)
        self.assertEqual(self.told(), [("acknowledge", self.a.dedup_key)])

    def test_one_bad_channel_does_not_stop_the_other(self):
        for region in ("us", "eu"):
            NotificationChannel.objects.filter(pk=self.chan.pk).update(config={"region": region})
            second = self.pd(name=f"Second {region}", config={
                "region": "eu" if region == "us" else "us"})
            b = self.alert()
            self.fire(b)
            bad = "api.pagerduty.com" if region == "us" else "api.eu.pagerduty.com"
            good = "api.eu.pagerduty.com" if region == "us" else "api.pagerduty.com"
            self.has[bad, "/incidents"] = RuntimeError("boom")
            self.has[good, "/incidents"] = {"incidents": [self.acked(b.dedup_key)]}
            self.assertEqual(self.job()["read"], 1)
            second.delete()

    def test_the_other_channels_hear_of_it(self):
        second = self.pd(name="Second", api_key="")
        b = self.alert()
        self.fire(b)
        self.told()
        self.theirs(self.acked(b.dedup_key))
        self.job()
        self.assertIn(("acknowledge", b.dedup_key), self.told())
        self.assertFalse(PagerDutyIncident.objects.filter(alert=b, acked_at=None).exists())
        self.assertTrue(PagerDutyIncident.objects.filter(alert=b, channel=second).exists())
        self.job()
        self.assertEqual(self.told(), [])

    def test_a_name_is_plain_and_hidden_where_names_are(self):
        from auth_api.people_scope import People
        from monitoring.alerts import acknowledged_by

        self.theirs(self.acked(self.a.dedup_key, who="Cas\n\x00" + "x" * 300))
        self.job()
        self.a.refresh_from_db()
        self.assertTrue(self.a.acknowledged_by_other.startswith("Cas xxx"))
        self.assertLess(len(self.a.acknowledged_by_other), 140)
        self.assertEqual(acknowledged_by(self.a, People(None, self.tenant, everyone=False)),
                         "Another user")

    def test_the_command_says_what_it_did(self):
        self.theirs(self.acked(self.a.dedup_key))
        call_command("pagerduty_sync", stdout=StringIO())
        run = ScheduledRun.objects.get(name="pagerduty")
        self.assertEqual((run.status, run.detail["read"]), ("ok", 1))
        self.assertIn("1 acknowledged in PagerDuty", run.summary)


class ProblemTests(PagerDuty, ProblemBase):
    """Reported problems on a channel that has their team."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.listen()
        self.chan = self.pd(self.net)

    told, acked, theirs, job = Both.told, Both.acked, Both.theirs, Both.job

    def reported(self, **kw):
        self.report(self.uma, **kw)
        self.key = PagerDutyIncident.objects.get().dedup_key
        return self.the_problem()

    def change(self, what, *args, **kw):
        with self.captureOnCommitCallbacks(execute=True):
            return what(*args, **kw)

    def test_from_report_to_solved(self):
        p = self.reported(affected=EVERYBODY, text="secret words")
        ((host, event),) = self.sent
        self.assertEqual(host, "events.pagerduty.com")
        self.assertEqual(event["payload"], {
            "summary": f"Reported problem {p.code}: srv1 at South. Affected: Everybody.",
            "source": "srv1", "severity": "critical", "component": "problem"})
        self.assertEqual(event["links"][0]["href"],
                         f"https://d.example/monitoring/problems/{p.pk}")
        self.assertNotIn("secret", str(event))
        self.told()
        self.job()
        self.assertEqual(self.told(), [])
        self.change(work.take, p, work.Actor(self.admin))
        self.assertEqual(self.told(), [("acknowledge", self.key)])
        self.change(work.solve, p, work.Actor(self.admin))
        self.assertEqual(self.told(), [("resolve", self.key)])
        self.assertFalse(PagerDutyIncident.objects.exists())

    def test_taken_in_pagerduty(self):
        p = self.reported()
        self.told()
        self.theirs(self.acked(self.key))
        self.assertEqual(self.job()["read"], 1)
        p.refresh_from_db()
        self.assertEqual((p.status, p.taken_by_name), (Problem.TAKEN, "Cas Jansen (PagerDuty)"))
        self.job()
        self.assertEqual(self.told(), [])
        self.login(self.admin)
        got = self.get(f"/api/problems/{p.pk}/")
        self.assertIn("Cas Jansen (PagerDuty)", str(got["taken_by"]))

    def test_handed_over_is_another_incident(self):
        p = self.reported()
        servers = self.team("Servers", members=[self.bo])
        self.chan.oncall_teams.add(servers)
        self.change(work.take, p, work.Actor(self.admin))
        self.told()
        self.change(work.hand_over, p, work.Actor(self.admin), servers)
        first = self.key
        self.key = PagerDutyIncident.objects.get().dedup_key
        self.assertNotEqual(first, self.key)
        self.assertEqual(self.told(), [("resolve", first), ("trigger", self.key)])
        # The acknowledgement of the first one says nothing about this one.
        self.theirs(self.acked(first))
        self.assertEqual(self.job()["read"], 0)

    def test_handed_over_to_a_team_that_is_not_here(self):
        p = self.reported()
        self.told()
        self.change(work.hand_over, p, work.Actor(self.admin),
                    self.team("Servers", members=[self.bo]))
        self.assertEqual(self.told(), [("resolve", self.key)])

    def test_opened_again(self):
        p = self.reported()
        self.change(work.solve, p, work.Actor(self.admin))
        self.told()
        self.change(work.reopen, p, work.Actor(self.admin))
        self.assertEqual([a for a, _k in self.told()], ["trigger"])

    def test_solved_while_it_was_being_sent(self):
        real = self._post

        def solved(url, **kw):
            Problem.objects.update(status=Problem.SOLVED)
            return real(url, **kw)

        with mock.patch("monitoring.notify.safe_post", side_effect=solved):
            self.report(self.uma)
        self.assertEqual([a for a, _k in self.told()], ["trigger", "resolve"])

    def test_solved_while_it_was_being_read(self):
        self.reported()

        def solves(params):
            Problem.objects.update(status=Problem.SOLVED)
            return {"incidents": [self.acked(self.key)]}

        self.has["/incidents"] = solves
        self.assertEqual(self.job()["read"], 0)
        self.assertEqual(self.the_problem().status, Problem.SOLVED)

    def test_refused_is_sent_by_the_job(self):
        self.answers = [500]
        self.report(self.uma)
        self.assertIsNone(PagerDutyIncident.objects.get().sent_at)
        self.told()
        self.job()
        self.assertEqual([a for a, _k in self.told()], ["trigger"])

    def test_not_when_the_channel_is_for_another_team_or_tenant(self):
        self.chan.oncall_teams.set([self.team("Servers")])
        self.pd(self.team("Theirs", tenant=self.other), tenant=self.other, name="Theirs")
        self.report(self.uma)
        self.assertEqual(self.told(), [])
        self.chan.oncall_teams.set([self.net])
        self.chan.oncall_problems = False
        self.chan.save()
        self.job()
        self.assertEqual(self.told(), [])

    def test_the_hours_are_waited_for_and_old_ones_are_left(self):
        self.reported()
        PagerDutyIncident.objects.all().delete()
        self.told()
        Problem.objects.update(looked_at=timezone.now() + 5 * MIN)
        self.job()
        self.assertEqual(self.told(), [])
        Problem.objects.update(looked_at=timezone.now() - 61 * MIN)
        self.job()
        self.assertEqual(self.told(), [])


class ButtonTests(PagerDuty, Alerts):
    """What the test button says."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.listen()
        self.login(self.admin)

    def press(self, want=502, routing=True, **kw):
        c = self.pd(**kw)
        if not routing:
            NotificationChannel.objects.update(secrets={})
        got = self.post(f"{CHANNELS}{c.pk}/test/", want)
        self.assertNotIn(KEY, str(got))
        self.assertNotIn(ROUTING, str(got))
        c.delete()
        return got.get("detail")

    def test_it_works(self):
        self.press(200)
        self.assertEqual([h for h, _e in self.sent], ["events.pagerduty.com"])
        self.assertEqual(self.asked, [("api.pagerduty.com", "/incidents")])
        self.assertFalse(PagerDutyIncident.objects.exists())

    def test_without_an_api_key_it_only_sends(self):
        self.press(200, api_key="")
        self.assertEqual(self.asked, [])

    def test_a_wrong_integration_key(self):
        self.answers = [400, 400]
        self.assertIn("doesn't accept the integration key", self.press())
        self.assertEqual([h for h, _e in self.sent],
                         ["events.pagerduty.com", "events.eu.pagerduty.com"])

    def test_the_wrong_region(self):
        self.answers = [400]
        self.assertIn("The integration key is of an account in Europe", self.press())
        self.assertEqual(self.sent[-1][1]["event_action"], "resolve")
        self.answers = [400]
        self.assertIn("in the United States", self.press(config={"region": "eu"}))

    def test_the_api_key(self):
        self.has["/incidents"] = 401
        self.assertEqual(self.press(), "The test alert was sent, but acknowledgements can't be "
                                       "read. PagerDuty doesn't accept the API key.")
        self.has["api.eu.pagerduty.com", "/incidents"] = {"incidents": []}
        self.assertIn("The API key is of an account in Europe", self.press())
        self.has["/incidents"] = 403
        self.assertIn("no right to read incidents", self.press())
        self.has["/incidents"] = ConnectionError(KEY)
        self.assertIn("could not be reached", self.press())

    def test_other_trouble(self):
        for answer, words in ((429, "asked too often"), (500, "HTTP 500"),
                              (ConnectionError(ROUTING), "could not be reached")):
            self.answers = [answer]
            self.assertIn(words, self.press())

    def test_no_integration_key(self):
        self.assertIn("no integration key", self.press(routing=False))
