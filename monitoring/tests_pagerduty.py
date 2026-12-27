"""PagerDuty: the region, the API key, and acknowledging both ways (#245).
Everything goes to a made-up PagerDuty; nothing leaves the test."""
from __future__ import annotations

import datetime as dt
from unittest import mock

from django.core.cache import cache
from django.db import DatabaseError
from django.utils import timezone

from api.models import IPAddress, Prefix
from api.test_utils import status_for
from core.models import Tenant
from monitoring import notify
from monitoring import pagerduty_sync as sync
from monitoring.alerts import set_acknowledged
from monitoring.models import Alert, NotificationChannel, PagerDutyIncident
from oncall.tests_steps import Alerts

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
