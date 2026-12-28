"""What the mails of notification channels say: the facts, the page, the
tenant's time, and why the address gets them."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from api.models import Device, DeviceType, Manufacturer, Site
from core.models import DeploymentSettings, TenantSettings

from . import notify
from .models import Alert, NotificationChannel
from .tests_notify import Base

AT = datetime(2026, 12, 22, 23, 30, tzinfo=UTC)


class ChannelMailTests(Base):
    def setUp(self):
        super().setUp()
        self.dep = DeploymentSettings.load()
        self.dep.email_enabled, self.dep.public_base_url = True, "https://d.example"
        self.dep.save()
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_datetime": True, "display_timezone": "Europe/Copenhagen",
            "date_format": "DD.MM.YYYY"})
        self.site = Site.objects.create(tenant=self.tenant, name="South")
        maker = Manufacturer.objects.create(tenant=self.tenant, name="M", slug="m")
        self.device = Device.objects.create(
            tenant=self.tenant, name="sw & one", site=self.site,
            device_type=DeviceType.objects.create(tenant=self.tenant, manufacturer=maker,
                                                  model="X", name="X"))
        self.ip.assigned_device = self.device
        self.ip.save()
        self.channel = NotificationChannel.objects.create(
            tenant=self.tenant, name="NOC", kind="email", config={"recipients": ["n@x.test"]},
            send_status_changes=True)

    def alert(self, **kw):
        return Alert.objects.create(**{
            "tenant": self.tenant, "target_ip": self.ip, "template": self.template,
            "kind": "icmp", "severity": "critical", "check_status": "down", "dedup_key": "k",
            "opened_at": AT, **kw})

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend")
    def test_without_a_mail_server_nothing_is_only_printed(self):
        with mock.patch("core.email.send_mail") as send, self.assertLogs("monitoring", "ERROR"):
            notify.notify_alert(self.alert(), "firing")
            notify.notify_plain(self.channel, "Backup failed")
            with self.assertRaisesMessage(RuntimeError, "There is no mail server."):
                notify.send_test(self.channel)
        send.assert_not_called()
        self.channel.refresh_from_db()
        self.assertEqual(self.channel.last_error, "There is no mail server.")
        self.assertIsNotNone(self.channel.last_error_at)

    def test_the_test_of_a_channel_with_only_teams(self):
        from api.models import Contact
        from oncall.models import OnCallShift, OnCallTeam

        self.channel.config = {}
        self.channel.save()
        anna, boss = (Contact.objects.create(tenant=self.tenant, name=n, email=f"{n}@x.test")
                      for n in ("anna", "boss"))
        team = OnCallTeam.objects.create(tenant=self.tenant, name="Net", fallback=boss)
        self.channel.oncall_teams.set([team])
        now = timezone.now()
        OnCallShift.objects.create(
            tenant=self.tenant, team=team, contact=anna, start=now - timedelta(hours=1),
            end=now + timedelta(hours=1))
        notify.send_test(self.channel)
        self.assertEqual(mail.outbox[0].to, ["anna@x.test"])
        Contact.objects.update(email="")
        with self.assertRaisesMessage(RuntimeError, "Nobody is on call in the teams"):
            notify.send_test(self.channel)

    def test_an_alert(self):
        notify.notify_alert(self.alert(), "firing")
        [m] = mail.outbox
        self.assertEqual(m.subject, "[FIRING] CRITICAL: 127.0.0.1 - ping is down, "
                                    "sw & one at South")
        html = m.alternatives[0][0]
        for part in (m.body, html):
            self.assertIn("23.12.2026 00:30 CET", part)
            self.assertIn("South", part)
            self.assertIn(f"https://d.example/ips/{self.ip.pk}?tab=monitoring", part)
            self.assertIn("on the notification channel NOC", part)
            self.assertIn("https://d.example/notifications?tab=subscriptions", part)
        self.assertIn("sw &amp; one", html)
        self.assertNotIn("&amp;amp;", html)

    def test_without_an_address(self):
        self.dep.public_base_url = ""
        self.dep.save()
        notify.notify_alert(self.alert(), "firing")
        [m] = mail.outbox
        self.assertNotIn("href", m.alternatives[0][0])
        self.assertIn("Device: sw & one", m.body)
        self.assertIn("under Notifications, Subscriptions", m.body)

    def test_a_status_change_names_the_device_and_the_time(self):
        row = self._transition()
        type(row).objects.filter(pk=row.pk).update(at=AT)
        notify._send_email(self.channel, [row])
        [m] = mail.outbox
        self.assertEqual(m.subject, "Down: 127.0.0.1, ping, sw & one at South")
        self.assertIn("sw & one", m.body)
        self.assertIn("up → down, 00:30", m.body)
        self.assertIn("Europe/Copenhagen", m.body + m.alternatives[0][0])

    def test_a_plain_message_keeps_its_lines(self):
        notify.notify_event(self.tenant.pk, "Something", "First line\nSecond <line>", {})
        [m] = mail.outbox
        self.assertIn("First line<br>Second &lt;line&gt;", m.alternatives[0][0])
        self.assertIn("First line\nSecond <line>", m.body)

    def test_the_channel_test_says_that_links_are_missing(self):
        notify.send_test(self.channel)
        self.assertNotIn("Links:", mail.outbox[0].body)
        self.assertIn("nothing is down", mail.outbox[0].body)
        # The logo came as a broken picture.
        kinds = [p.get("Content-ID") for p in mail.outbox[0].message().walk()]
        self.assertIn("<logo>", kinds)
        self.dep.public_base_url = ""
        self.dep.save()
        notify.send_test(self.channel)
        self.assertIn("The address of Danbyte is not set", mail.outbox[1].body)

    def test_a_prefix_that_fills_up(self):
        from .utilization import prefix_about

        self.prefix.site = self.site
        got = notify.channel_mail(self.channel, prefix_about(self.prefix, 92, 90))
        self.assertEqual(got.subject, "Nearly full: 127.0.0.0/8, 92% used, South")
        self.assertIn(f"https://d.example/prefixes/{self.prefix.pk}", got.text)

    def test_an_engine_that_is_away(self):
        from types import SimpleNamespace

        from .scheduler import engine_about

        eng = SimpleNamespace(name="Outpost", last_seen_at=AT)
        got = notify.channel_mail(self.channel, engine_about(eng, basis=AT, stalled=1))
        self.assertEqual(got.subject, "No answer: monitoring engine Outpost, 1 check not running")
        self.assertIn("Last seen: 23.12.2026 00:30 CET", got.text)
        got = notify.channel_mail(self.channel, engine_about(eng, minutes=74))
        self.assertIn("1 h 14 min", got.text)

    def test_the_digest_in_the_tenants_time(self):
        from .digest import build_digest, digest_mail

        self.alert()
        row = self._transition()
        type(row).objects.filter(pk=row.pk).update(at=AT)
        got = digest_mail(build_digest(self.tenant, AT - timedelta(days=1)))
        self.assertEqual(got.subject, "1 alert: monitoring summary for Acme")
        self.assertIn("23.12.2026 00:30 CET", got.text)
        self.assertIn("00:30", got.html)
        self.assertIn("https://d.example/alerts", got.text)
        self.assertIn("the summary email of Acme", got.text)

    def test_the_certificate_digest_leads_to_a_page_that_exists(self):
        from .cert_digest import cert_summary, digest_mail

        got = digest_mail(cert_summary(self.tenant), "Acme", tenant=self.tenant)
        self.assertEqual(got.subject, "None expiring: certificate summary for Acme")
        self.assertIn("https://d.example/certificates", got.text)
