"""PagerDuty: the region, the API key, and acknowledging both ways (#245).
Everything goes to a made-up PagerDuty; nothing leaves the test."""
from __future__ import annotations

from unittest import mock

from monitoring import notify
from monitoring.models import NotificationChannel
from oncall.tests_steps import Alerts

CHANNELS = "/api/monitoring/channels/"
KEY = "u+ZZAPIKEY"
ROUTING = "ZZROUTINGKEY"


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
