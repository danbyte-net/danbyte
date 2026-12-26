"""Certificate alerts of watched endpoints and assigned certificates (one alert
for each certificate and place)."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import IPAddress, Prefix, Site
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from monitoring import cert_expiry, notify
from monitoring import watched_endpoints as we
from monitoring.cert_digest import cert_summary
from monitoring.models import (
    Alert,
    Certificate,
    CertificateAssignment,
    CertificateBinding,
    MonitoringSettings,
    NotificationChannel,
    Silence,
    WatchedEndpoint,
)

DAY = timedelta(days=1)


class Base:
    def setUp(self):
        super().setUp()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="A", slug="a")
        self.site = Site.objects.create(tenant=self.tenant, name="S")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="192.0.2.0/24", site=self.site)
        self.ip = IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address="192.0.2.10", site=self.site,
            dns_name="www.example.com")
        self.now = timezone.now()
        self.one = self.enterContext(mock.patch("monitoring.notify.notify_alert"))
        self.many = self.enterContext(mock.patch("monitoring.notify.notify_alert_group"))

    def cert(self, days, seed="a", **kw):
        return Certificate.objects.create(
            tenant=self.tenant, fingerprint_sha256=(seed * 64)[:64], subject_cn=f"{seed}.example",
            not_before=self.now - 300 * DAY, not_after=self.now + days * DAY,
            last_seen=self.now, **{"observed": True, **kw})

    def endpoint(self, host="shop.example.com", **kw):
        return WatchedEndpoint.objects.create(tenant=self.tenant, host=host, **kw)

    def read(self, ep, cert, now=None):
        """A run that gets this certificate; None: it gets nothing."""
        obs = {"validity": "verified", "chain": [{"fingerprint_sha256": cert.fingerprint_sha256}]} \
            if cert else {"validity": "unknown", "error_kind": "connect", "error": "refused"}
        with mock.patch.object(we, "observe_endpoint", return_value=(obs, [cert] if cert else [])):
            return we.run_watched_endpoint(ep, now=now or self.now)

    def bind(self, cert, port=443, name="", seen=None):
        return CertificateBinding.objects.create(
            tenant=self.tenant, certificate=cert, target_ip=self.ip, port=port, server_name=name,
            endpoint_key=f"{self.ip.pk}:{port}:{name}"[:80], first_seen=seen or self.now,
            last_seen=seen or self.now)

    def firing(self):
        return list(Alert.objects.filter(status="firing").order_by("opened_at"))


class WatchedEndpointAlertTests(Base, TestCase):
    def test_warning_critical_expired_renewed(self):
        ep = self.endpoint()
        self.read(ep, self.cert(60))
        self.assertEqual(self.firing(), [])
        for days, state, severity in ((20, "expiring_warning", "warning"),
                                      (3, "expiring_critical", "critical"),
                                      (-1, "expired", "critical")):
            later = self.now + (60 - days) * DAY
            self.read(ep, Certificate.objects.get(), now=later)
            alert, = self.firing()
            self.assertEqual((alert.detail["cert_state"], alert.severity), (state, severity))
        self.assertEqual((alert.watched_endpoint, alert.target_ip), (ep, None))
        self.assertEqual(alert.where, "shop.example.com:443")
        self.assertEqual(self.one.call_count, 3)
        self.read(ep, self.cert(400, "b"), now=later)
        self.assertEqual(self.firing(), [])
        self.assertEqual(self.one.call_args.args[1], "resolved")

    def test_time_alone_is_enough(self):
        self.read(self.endpoint(), self.cert(40))
        cert_expiry.sweep(self.now + 15 * DAY)
        self.assertEqual(len(self.firing()), 1)

    def test_it_could_not_be_read_for_long(self):
        ep = self.endpoint()
        self.read(ep, self.cert(200))
        self.read(ep, None, now=self.now + 6 * DAY)
        self.assertEqual(self.firing(), [])
        self.read(ep, None, now=self.now + 8 * DAY)
        alert, = self.firing()
        self.assertEqual((alert.detail["cert_state"], alert.severity), ("unread", "warning"))
        self.assertIn("could not be read since", notify._alert_summary(alert, "firing", alert.where))
        self.read(ep, Certificate.objects.get(), now=self.now + 9 * DAY)
        self.assertEqual(self.firing(), [])

    def test_a_server_that_was_off_blames_no_endpoint(self):
        ep = self.endpoint()
        self.read(ep, self.cert(200))
        cert_expiry.sweep(self.now + 30 * DAY)
        self.assertEqual(self.firing(), [])

    def test_a_failed_read_does_not_hide_an_expiry(self):
        ep = self.endpoint()
        self.read(ep, self.cert(5))
        self.read(ep, None, now=self.now + DAY)
        self.assertEqual(self.firing()[0].detail["cert_state"], "expiring_critical")

    def test_switched_off_or_alerts_off(self):
        ep = self.endpoint()
        self.read(ep, self.cert(5))
        WatchedEndpoint.objects.update(enabled=False)
        cert_expiry.sweep(self.now)
        self.assertEqual(self.firing(), [])
        WatchedEndpoint.objects.update(enabled=True)
        MonitoringSettings.objects.create(tenant=self.tenant, cert_expiry_alerts_enabled=False)
        cert_expiry.sweep(self.now)
        self.assertEqual(self.firing(), [])

    def test_the_first_pass_is_one_message(self):
        """After the upgrade: fifty endpoints within the window."""
        cert = self.cert(5)
        for n in range(50):
            self.endpoint(f"h{n}.example.com", last_certificate=cert, last_read_at=self.now,
                          last_run_at=self.now - 2 * DAY)
        declared = self.cert(9, "d", uploaded=True, observed=True)
        CertificateAssignment.objects.create(
            tenant=self.tenant, certificate=declared, object_type="api.ipaddress",
            object_id=str(self.ip.pk))
        obs = {"validity": "verified", "chain": [{"fingerprint_sha256": cert.fingerprint_sha256}]}
        with mock.patch.object(we, "observe_endpoint", return_value=(obs, [cert])):
            we.run_due_watched_endpoints(self.now)
        self.assertEqual(len(self.firing()), 51)
        self.one.assert_not_called()
        (_, alerts, event), = [c.args for c in self.many.call_args_list]
        self.assertEqual((len(alerts), event), (51, "firing"))


class OnlyOneTests(Base, TestCase):
    def test_a_check_of_the_same_place_goes_first(self):
        cert = self.cert(5)
        self.read(self.endpoint("www.example.com"), cert)
        self.assertEqual(len(self.firing()), 1)
        binding = self.bind(cert)
        cert_expiry.evaluate_endpoints(
            tenant_ids=[self.tenant.pk], endpoint_keys=[binding.endpoint_key], now=self.now)
        alert, = self.firing()
        self.assertEqual(alert.target_ip, self.ip)
        # Nobody hears that the first one is over: the problem is not.
        self.assertEqual([c.args[1] for c in self.one.call_args_list], ["firing", "firing"])

    def test_another_port_or_name_is_another_place(self):
        cert = self.cert(5)
        self.bind(cert)
        self.read(self.endpoint("www.example.com", port=8443), cert)
        self.read(self.endpoint("other.example.com"), cert)
        cert_expiry.sweep(self.now)
        self.assertEqual(len(self.firing()), 3)

    def test_a_check_that_stopped_seeing_it_no_longer_counts(self):
        cert = self.cert(5)
        self.bind(cert, seen=self.now - 9 * DAY)
        self.read(self.endpoint("www.example.com"), cert)
        self.assertEqual([a.where for a in self.firing()], ["www.example.com:443"])

    def test_an_assigned_certificate(self):
        """Seen once is not enough: something has to see it now."""
        cert = self.cert(5, uploaded=True)
        CertificateAssignment.objects.create(
            tenant=self.tenant, certificate=cert, object_type="api.ipaddress",
            object_id=str(self.ip.pk))
        cert_expiry.sweep(self.now)
        self.assertEqual([a.target_ip for a in self.firing()], [self.ip])
        ep = self.endpoint()
        self.read(ep, cert)
        self.assertEqual([a.watched_endpoint for a in self.firing()], [ep])
        ep.delete()
        cert_expiry.sweep(self.now)
        self.assertEqual([a.target_ip for a in self.firing()], [self.ip])

    def test_the_summary_email_has_it_once(self):
        cert = self.cert(5)
        self.read(self.endpoint("www.example.com"), cert)
        self.read(self.endpoint(), cert)
        self.assertEqual(cert_summary(self.tenant, self.now)["expiring_critical"], 2)
        self.bind(cert)
        rows = cert_summary(self.tenant, self.now)["buckets"]["expiring_critical"]
        self.assertEqual(sorted(r["endpoint"] for r in rows),
                         ["192.0.2.10:443", "shop.example.com:443"])


class WithoutAnAddressTests(Base, APITestCase):
    def setUp(self):
        super().setUp()
        self.read(self.endpoint(), self.cert(5))
        self.alert, = self.firing()

    def test_an_alert_is_about_something(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Alert.objects.create(tenant=self.tenant, kind="tls_cert", dedup_key="x",
                                 check_status="down")

    def silence(self, **kw):
        return Silence.objects.create(tenant=self.tenant, reason="x", starts_at=self.now - DAY,
                                      ends_at=self.now + DAY, **kw)

    def test_silences(self):
        for match, covers in (({}, True), ({"match_kinds": ["tls_cert"]}, True),
                              ({"match_kinds": ["icmp"]}, False), ({"match_ip": self.ip}, False),
                              ({"match_prefix": self.ip.prefix}, False),
                              ({"match_tag_slugs": ["x"]}, False)):
            with self.subTest(match):
                self.assertIs(notify.silence_covers(self.silence(**match), self.alert), covers)
        by_address = Alert(tenant=self.tenant, kind="tls_cert",
                           watched_endpoint=self.endpoint("192.0.2.77"))
        self.assertTrue(notify.silence_covers(self.silence(match_prefix=self.ip.prefix), by_address))

    def test_channels(self):
        every = NotificationChannel.objects.create(tenant=self.tenant, name="all", kind="webhook")
        NotificationChannel.objects.create(tenant=self.tenant, name="ip", kind="webhook",
                                           match_ip=self.ip)
        NotificationChannel.objects.create(tenant=self.tenant, name="net", kind="webhook",
                                           match_prefix=self.ip.prefix)
        with mock.patch.object(notify, "_dispatch_to_channel") as sent:
            _notify_alert(self.alert, "firing")
        self.assertEqual([c.args[0] for c in sent.call_args_list], [every])
        said = notify._alert_payload(self.alert, "firing", self.alert.where)
        self.assertEqual((said["ip"], said["target"]), (None, "shop.example.com:443"))
        about = notify.alert_about(self.alert, "firing", self.alert.where)
        self.assertIn("shop.example.com:443", about.subject)
        self.assertEqual(about.path, "/watched-endpoints")
        self.assertIn("shop.example.com", str(notify.alert_group_about([self.alert], "firing").parts))

    def as_user(self, types, sites=()):
        user = User.objects.create_user(f"u{User.objects.count()}", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for t in types:
            p = ObjectPermission.objects.create(name=t, object_types=[t], actions=["view"])
            p.users.add(user)
            p.tenants.add(self.tenant)
            p.sites.set(sites)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def wheres(self, **params):
        r = self.client.get("/api/monitoring/alerts/", params)
        self.assertEqual(r.status_code, 200, r.content)
        return [a["where"] for a in r.json()["results"]]

    def test_who_sees_it(self):
        other = Tenant.objects.create(org=self.tenant.org, name="B", slug="b")
        foreign = WatchedEndpoint.objects.create(tenant=other, host="secret.example.com")
        Alert.objects.create(tenant=other, kind="tls_cert", dedup_key="y", check_status="down",
                             watched_endpoint=foreign)
        self.bind(self.cert(4, "c"))
        cert_expiry.sweep(self.now)
        both = {"shop.example.com:443", "192.0.2.10"}
        self.as_user(["ipaddress", "watchedendpoint"])
        self.assertEqual(set(self.wheres()), both)
        self.assertEqual(self.wheres(q="shop"), ["shop.example.com:443"])
        self.as_user(["ipaddress"])
        self.assertEqual(self.wheres(), ["192.0.2.10"])
        self.as_user(["ipaddress"], [self.site])
        self.assertEqual(self.wheres(), ["192.0.2.10"])
        self.as_user(["watchedendpoint"])
        self.assertEqual(self.wheres(), ["shop.example.com:443"])
        r = self.client.post(f"/api/monitoring/alerts/{self.alert.pk}/ack/", {}, format="json")
        self.assertIn(r.status_code, (200, 403))

    def test_the_digest_and_the_minute_job(self):
        from monitoring.digest import build_digest, render_text
        from monitoring.escalation import run_alert_maintenance

        MonitoringSettings.objects.create(tenant=self.tenant, renotify_enabled=True)
        run_alert_maintenance(self.now + DAY)
        self.assertEqual(self.one.call_args.args[1], "reminder")
        self.assertIn("shop.example.com:443",
                      render_text(build_digest(self.tenant, self.now - DAY)))

    def root(self):
        User.objects.create_superuser("root", password="x")
        self.client.force_login(User.objects.get(username="root"))
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def test_the_days_in_the_settings(self):
        self.root()
        url = "/api/monitoring/settings/"
        now = self.client.get(url).json()
        self.assertEqual((now["cert_expiry_alerts_enabled"], now["cert_expiry_warning_days"],
                          now["cert_expiry_critical_days"], now["cert_binding_stale_days"]),
                         (True, 30, 7, 7))
        r = self.client.patch(url, {"cert_expiry_critical_days": 31}, format="json")
        self.assertIn("cert_expiry_critical_days", r.json())
        self.assertEqual(self.client.patch(url, {"cert_expiry_warning_days": 60},
                                           format="json").status_code, 200)

    def test_another_host_starts_anew(self):
        self.root()
        ep = self.alert.watched_endpoint
        r = self.client.patch(f"/api/monitoring/watched-endpoints/{ep.pk}/",
                              {"host": "new.example.com"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["last_certificate"])
        self.assertEqual(self.firing(), [])


#: Before Base puts a mock in its place.
_notify_alert = notify.notify_alert
