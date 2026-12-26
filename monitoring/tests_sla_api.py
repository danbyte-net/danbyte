"""The SLA API: revisions, groups, members, exclusions, and figures a
site-scoped viewer may see."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Device, DeviceRole, DeviceType, IPAddress, Manufacturer, Prefix, Site
from api.test_utils import status_for
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from . import sla
from .models import (
    CheckState,
    CheckTemplate,
    HolidayCalendar,
    SlaAgreement,
    SlaCheckGroup,
    SlaMember,
    SlaPeriodResult,
    StateTransition,
)

A = "/api/monitoring/sla-agreements/"
H = "/api/monitoring/holiday-calendars/"


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.site_a = Site.objects.create(tenant=self.tenant, name="Alpha")
        self.site_b = Site.objects.create(tenant=self.tenant, name="Bravo")
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.0.0.0/24", status=status_for(self.tenant, "container")
        )
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="M", slug="m")
        self.dtype = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr, model="X")
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="R", slug="r")
        self.ping = CheckTemplate.objects.create(
            tenant=self.tenant, name="Ping", slug="ping", kind="icmp"
        )
        self.dev_a = self.device("a1", 1, self.site_a)
        self.dev_b = self.device("b1", 2, self.site_b)
        self.admin = User.objects.create_superuser("admin", "a@b.c", "pw")
        self.login(self.admin)

    def device(self, name, n, site):
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address=f"10.0.0.{n}", prefix=self.prefix
        )
        dev = Device.objects.create(
            tenant=self.tenant, name=name, device_type=self.dtype, role=self.role, site=site,
            status=status_for(self.tenant), primary_ip=ip,
        )
        ip.assigned_device = dev
        ip.save()
        CheckState.objects.create(
            tenant=self.tenant, target_ip=ip, template=self.ping, kind="icmp", status="up"
        )
        StateTransition.objects.create(
            tenant=self.tenant, target_ip=ip, template=self.ping, kind="icmp",
            from_status="up", to_status="up", at=timezone.now() - timedelta(days=90),
        )
        return dev

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def agreement(self, **kw):
        r = self.client.post(A, {"name": "Gold", "target_pct": "99.9", "timezone": "UTC", **kw},
                             format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def group(self, agreement_id, **kw):
        r = self.client.post(
            "/api/monitoring/sla-check-groups/",
            {"agreement": agreement_id, "name": "Leafs",
             "items": [{"template": str(self.ping.id)}], **kw},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()


class AgreementTests(_Base):
    def test_rule_changes_write_a_revision_and_names_do_not(self):
        a = self.agreement()
        self.assertEqual(a["revision"], 1)
        self.client.patch(f"{A}{a['id']}/", {"description": "Renamed"}, format="json")
        r = self.client.patch(f"{A}{a['id']}/", {"target_pct": "99.95"}, format="json")
        self.assertEqual(r.json()["revision"], 2)
        revs = self.client.get(f"{A}{a['id']}/revisions/").json()
        self.assertEqual([x["number"] for x in revs], [2, 1])

    def test_validation(self):
        bad = [
            {"target_pct": "101"},
            {"timezone": "Mars/Olympus"},
            {"service_hours": {"funday": [["08:00", "17:00"]]}},
            {"service_hours": {"mon": [["17:00", "08:00"]]}},
            {"warning_pct": "99.0"},  # below the 99.9 target
        ]
        for extra in bad:
            r = self.client.post(A, {"name": "X", "target_pct": "99.9", **extra}, format="json")
            self.assertEqual(r.status_code, 400, extra)

    def test_group_items_are_written_and_foreign_templates_refused(self):
        a = self.agreement()
        g = self.group(a["id"])
        self.assertEqual([i["template_name"] for i in g["items"]], ["Ping"])
        org = Organization.objects.create(name="O", slug="o")
        other = Tenant.objects.create(org=org, name="O", slug="o")
        foreign = CheckTemplate.objects.create(tenant=other, name="P", slug="p", kind="icmp")
        r = self.client.patch(
            f"/api/monitoring/sla-check-groups/{g['id']}/",
            {"items": [{"template": str(foreign.id)}]}, format="json",
        )
        self.assertEqual(r.status_code, 400)


class AgreementListQueryTests(_Base):
    """The list costs the same queries whatever the number of agreements
    (#460): the sites and notification channels come prefetched."""

    def _list_queries(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(f"{A}?page_size=50")
        self.assertEqual(r.status_code, 200)
        return len(ctx.captured_queries), r.json()

    def test_query_count_is_flat(self):
        from .models import NotificationChannel

        channel = NotificationChannel.objects.create(
            tenant=self.tenant, name="noc", kind="email",
            config={"recipients": ["noc@example.com"]},
        )

        def add(n):
            for i in range(n):
                a = self.agreement(name=f"A{SlaAgreement.objects.count()}-{i}",
                                   sites=[str(self.site_a.id)])
                SlaAgreement.objects.get(pk=a["id"]).notify_channels.add(channel)

        add(2)
        few, _ = self._list_queries()
        add(6)
        many, body = self._list_queries()
        self.assertEqual(many, few)
        rows = body["results"] if isinstance(body, dict) else body
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(row["notify_channels"] == [str(channel.id)] for row in rows))


class MemberTests(_Base):
    def test_bulk_add_skip_and_leave(self):
        a = self.agreement()
        g = self.group(a["id"])
        body = {"agreement": a["id"], "group": g["id"], "objects": [
            {"object_type": "api.device", "object_id": str(self.dev_a.id)},
            {"object_type": "api.device", "object_id": str(self.dev_b.id)},
        ]}
        r = self.client.post("/api/monitoring/sla-members/bulk-add/", body, format="json")
        self.assertEqual(r.json(), {"created": 2, "skipped": 0})
        r = self.client.post("/api/monitoring/sla-members/bulk-add/", body, format="json")
        self.assertEqual(r.json(), {"created": 0, "skipped": 2})
        m = SlaMember.objects.get(object_id=self.dev_a.id)
        self.assertEqual(m.object_site_id, self.site_a.id)
        # Removing keeps the row, marked as left.
        self.client.delete(f"/api/monitoring/sla-members/{m.id}/")
        m.refresh_from_db()
        self.assertIsNotNone(m.left_at)

    def test_a_foreign_object_is_refused(self):
        a = self.agreement()
        g = self.group(a["id"])
        org = Organization.objects.create(name="O", slug="o")
        other = Tenant.objects.create(org=org, name="O", slug="o")
        site = Site.objects.create(tenant=other, name="Z")
        mfr = Manufacturer.objects.create(tenant=other, name="M", slug="m")
        dev = Device.objects.create(
            tenant=other, name="z", site=site, status=status_for(other),
            device_type=DeviceType.objects.create(tenant=other, manufacturer=mfr, model="X"),
            role=DeviceRole.objects.create(tenant=other, name="R", slug="r"),
        )
        r = self.client.post("/api/monitoring/sla-members/", {
            "agreement": a["id"], "group": g["id"], "object_type": "api.device",
            "object_id": str(dev.id),
        }, format="json")
        self.assertEqual(r.status_code, 400)

    def test_a_group_of_another_agreement_is_refused(self):
        a = self.agreement()
        b = self.agreement(name="Silver")
        g = self.group(b["id"])
        r = self.client.post("/api/monitoring/sla-members/", {
            "agreement": a["id"], "group": g["id"], "object_type": "api.device",
            "object_id": str(self.dev_a.id),
        }, format="json")
        self.assertEqual(r.status_code, 400)


class ExclusionTests(_Base):
    def test_reason_required_and_frozen_periods_locked(self):
        a = self.agreement()
        agreement = SlaAgreement.objects.get(pk=a["id"])
        now = timezone.now()
        body = {"agreement": a["id"], "starts_at": (now - timedelta(hours=2)).isoformat(),
                "ends_at": (now - timedelta(hours=1)).isoformat(), "reason": " "}
        r = self.client.post("/api/monitoring/sla-exclusions/", body, format="json")
        self.assertEqual(r.status_code, 400)
        body["reason"] = "Provider fibre cut"
        self.assertEqual(
            self.client.post("/api/monitoring/sla-exclusions/", body, format="json").status_code,
            201,
        )
        prev = sla.previous_period(agreement, now)
        SlaPeriodResult.objects.create(
            tenant=self.tenant, agreement=agreement, period_key=prev[0],
            period_start=prev[1], period_end=prev[2], state="frozen",
        )
        body["starts_at"] = (prev[1] + timedelta(days=1)).isoformat()
        body["ends_at"] = (prev[1] + timedelta(days=2)).isoformat()
        r = self.client.post("/api/monitoring/sla-exclusions/", body, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("frozen", str(r.json()))


class HolidayCalendarTests(_Base):
    def create(self, dates, name="Denmark"):
        return self.client.post(H, {"name": name, "dates": dates}, format="json")

    def test_days_are_normalised_and_merged(self):
        r = self.create([
            "2026-12-26",
            {"date": "2026-12-24", "name": "  Christmas Eve "},
            {"date": "2026-12-26", "name": ""},
            {"date": "2026-12-26", "name": "Boxing Day"},
            {"date": "2026-12-26", "name": "Second"},
            {"date": "2027-01-01", "name": "New Year"},
            {"date": "2020-01-01", "yearly": True},
            "2028-01-01",
        ])
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["dates"], [
            {"date": "2020-01-01", "name": "New Year", "yearly": True},
            {"date": "2026-12-24", "name": "Christmas Eve", "yearly": False},
            {"date": "2026-12-26", "name": "Boxing Day", "yearly": False},
        ])

    def test_bad_days_are_refused_by_position(self):
        r = self.create(["2026-12-24", "2026-02-30", {"date": "2026-01-01", "yearly": "yes"}])
        self.assertEqual(r.status_code, 400)
        errors = r.json()["dates"]
        self.assertEqual(len(errors), 2)
        self.assertTrue(errors[0].startswith("Day 2: "), errors)
        self.assertTrue(errors[1].startswith("Day 3: "), errors)
        self.assertEqual(self.create("2026-12-24").status_code, 400)

    def test_limits(self):
        many = [f"{2000 + i // 365:04d}-01-01" for i in range(1001)]
        r = self.create(many)
        self.assertEqual(r.status_code, 400)
        self.assertIn("1,000", r.json()["dates"][0])
        r = self.create([{"date": "2026-12-24", "name": "x" * 101}])
        self.assertEqual(r.status_code, 400)
        self.assertIn("100 characters", r.json()["dates"][0])

    def test_years_outside_the_editor_are_refused(self):
        r = self.create(["1970-01-01", "2099-12-31", "0001-01-01",
                         {"date": "2206-12-25", "yearly": True}])
        self.assertEqual(r.status_code, 400)
        errors = r.json()["dates"]
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(errors[0].startswith("Day 3: "), errors)
        self.assertIn("1970-2099", errors[1])

    def test_plain_strings_read_as_days(self):
        cal = HolidayCalendar.objects.create(
            tenant=self.tenant, name="Old", dates=["2026-09-01"]
        )
        r = self.client.get(f"{H}{cal.id}/")
        self.assertEqual(r.json()["dates"], [{"date": "2026-09-01", "name": "", "yearly": False}])

    def test_names_are_unique_in_the_tenant(self):
        first = self.create(["2026-12-24"]).json()
        r = self.create([], name="Denmark")
        self.assertEqual(r.status_code, 400)
        self.assertIn("name", r.json())
        # Saving a calendar under its own name is not a clash.
        r = self.client.patch(f"{H}{first['id']}/", {"name": "Denmark"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_agreement_count(self):
        cal = self.create(["2026-12-24"]).json()
        self.agreement(holiday_calendar=cal["id"])
        rows = self.client.get(H).json()["results"]
        self.assertEqual(rows[0]["agreement_count"], 1)


class _WithFigures(_Base):
    """Two devices in one agreement, b1 down the last hour, computed."""

    def setUp(self):
        super().setUp()
        a = self.agreement()
        g = self.group(a["id"])
        self.agreement_id = a["id"]
        for dev in (self.dev_a, self.dev_b):
            SlaMember.objects.create(
                tenant=self.tenant, agreement_id=a["id"], group_id=g["id"],
                object_type="api.device", object_id=dev.id, object_site=dev.site,
                joined_at=timezone.now() - timedelta(days=60),
            )
        # b1 has been down the last hour.
        StateTransition.objects.create(
            tenant=self.tenant, target_ip=self.dev_b.primary_ip, template=self.ping,
            kind="icmp", from_status="up", to_status="down",
            at=timezone.now() - timedelta(hours=1),
        )
        r = self.client.post(f"{A}{a['id']}/recompute/")
        self.assertEqual(r.status_code, 200, r.content)


class FiguresScopeTests(_WithFigures):

    def test_everything_for_an_unscoped_viewer(self):
        body = self.client.get(f"{A}{self.agreement_id}/figures/").json()
        self.assertTrue(body["computed"])
        self.assertIsNone(body["limited"])
        self.assertEqual(body["figures"]["members"], 2)
        self.assertLess(body["figures"]["availability"], 100)
        self.assertEqual(len(body["members"]), 2)

    def test_a_site_scoped_viewer_sees_only_their_members(self):
        viewer = User.objects.create_user("viewer", password="x")
        UserProfile.objects.create(user=viewer, role="custom").tenants.add(self.tenant)
        sla_perm = ObjectPermission.objects.create(
            name="sla", object_types=["slaagreement"], actions=["view"]
        )
        sla_perm.users.add(viewer)
        sla_perm.tenants.add(self.tenant)
        dev_perm = ObjectPermission.objects.create(
            name="dev", object_types=["device"], actions=["view"]
        )
        dev_perm.users.add(viewer)
        dev_perm.tenants.add(self.tenant)
        dev_perm.sites.add(self.site_a)
        self.login(viewer)
        body = self.client.get(f"{A}{self.agreement_id}/figures/").json()
        self.assertEqual(body["limited"], {"hidden_members": 1})
        self.assertEqual([m["name"] for m in body["members"]], ["a1"])
        # b1's outage is not in the figure a1's viewer gets.
        self.assertEqual(body["figures"]["availability"], 100.0)
        self.assertEqual(body["incidents"], [])
        self.assertEqual(body["days"], [])
        listed = self.client.get(A).json()["results"][0]
        self.assertEqual(listed["current"]["figures"]["availability"], 100.0)

    def test_no_sla_permission_no_access(self):
        user = User.objects.create_user("nobody", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(name="v", object_types=["vlan"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        self.assertEqual(self.client.get(A).status_code, 403)
        self.assertEqual(
            self.client.get(f"/api/monitoring/sla-members/?agreement={self.agreement_id}").status_code,
            403,
        )
        self.assertEqual(SlaCheckGroup.objects.count(), 1)


class StatusColumnTests(_WithFigures):
    """The list columns' batch: SLA figure per member, availability for all."""

    def post(self, **body):
        return self.client.post("/api/monitoring/sla-status/", body, format="json")

    def test_sla_and_availability_per_device(self):
        from .models import CheckRollupHourly
        from .rollups import HOUR, _floor

        CheckRollupHourly.objects.create(
            tenant=self.tenant, target_ip=self.dev_a.primary_ip, template=self.ping,
            kind="icmp", bucket=_floor(timezone.now(), HOUR), up_s=3000, down_s=600,
        )
        r = self.post(kind="device", ids=[str(self.dev_a.id), str(self.dev_b.id)], frame="7d")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["frame"], "7d")
        a = body["results"][str(self.dev_a.id)]
        b = body["results"][str(self.dev_b.id)]
        self.assertAlmostEqual(a["availability"]["availability"], 100 * 3000 / 3600, places=2)
        self.assertEqual(a["lowest"]["agreement"]["name"], "Gold")
        self.assertEqual(a["lowest"]["state"], "ok")
        self.assertEqual(b["lowest"]["state"], "breached")
        r = self.post(kind="device", ids=[str(self.dev_a.id)], availability=False)
        a = r.json()["results"][str(self.dev_a.id)]
        self.assertIsNone(a["availability"])
        self.assertEqual(a["lowest"]["agreement"]["name"], "Gold")
        self.assertIsNone(b["availability"])

    def test_default_frame_is_the_tenant_setting(self):
        from .models import MonitoringSettings

        MonitoringSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"availability_frame": "mtd"}
        )
        body = self.post(kind="ip", ids=[str(self.dev_a.primary_ip_id)]).json()
        self.assertEqual(body["frame"], "mtd")

    def test_hidden_objects_and_agreements_stay_out(self):
        viewer = User.objects.create_user("v2", password="x")
        UserProfile.objects.create(user=viewer, role="custom").tenants.add(self.tenant)
        dev_perm = ObjectPermission.objects.create(
            name="dev", object_types=["device"], actions=["view"]
        )
        dev_perm.users.add(viewer)
        dev_perm.tenants.add(self.tenant)
        dev_perm.sites.add(self.site_a)
        self.login(viewer)
        body = self.post(kind="device", ids=[str(self.dev_a.id), str(self.dev_b.id)]).json()
        self.assertEqual(list(body["results"]), [str(self.dev_a.id)])
        # No SLA permission: no agreements named.
        self.assertEqual(body["results"][str(self.dev_a.id)]["sla"], [])


class FrameTests(APITestCase):
    def test_to_date_frames(self):
        from datetime import UTC, datetime

        from .figures import frame_window

        now = datetime(2026, 8, 20, 12, tzinfo=UTC)
        self.assertEqual(frame_window("mtd", "UTC", now).since.day, 1)
        self.assertEqual(frame_window("qtd", "UTC", now).since.month, 7)
        self.assertEqual(frame_window("ytd", "UTC", now).since.month, 1)
        self.assertFalse(frame_window("24h", "UTC", now).daily)

    def test_to_date_frames_start_at_local_midnight(self):
        """Wherever the UTC date differs from the local one (#270): the
        edges come from hourly rows, the whole UTC days from daily rows."""
        from datetime import UTC, datetime

        from .figures import frame_window
        from .models import CheckRollupDaily as D
        from .models import CheckRollupHourly as H

        def at(*a):
            return datetime(*a, tzinfo=UTC)

        ny, ams = "America/New_York", "Europe/Amsterdam"
        # 1 Oct 21:00 in New York: the 21 hours of October so far.
        win = frame_window("mtd", ny, at(2026, 10, 2, 1))
        self.assertEqual(win.since, at(2026, 10, 1, 4))
        self.assertEqual(win.parts, ((H, at(2026, 10, 1, 4), at(2026, 10, 2, 1)),))
        # 30 Sep 21:00 in New York: September from its first local hour.
        win = frame_window("mtd", ny, at(2026, 10, 1, 1))
        self.assertEqual(win.since, at(2026, 9, 1, 4))
        self.assertEqual(win.parts, (
            (H, at(2026, 9, 1, 4), at(2026, 9, 2)),
            (D, at(2026, 9, 2), at(2026, 10, 1)),
            (H, at(2026, 10, 1), at(2026, 10, 1, 1)),
        ))
        # 1 Oct 01:00 in Amsterdam: October's first hour, none of September.
        win = frame_window("mtd", ams, at(2026, 9, 30, 23))
        self.assertEqual(win.since, at(2026, 9, 30, 22))
        self.assertEqual(win.parts, ((H, at(2026, 9, 30, 22), at(2026, 9, 30, 23)),))
        # Quarter and year to date start the same way.
        self.assertEqual(frame_window("qtd", ny, at(2026, 10, 2, 1)).since, at(2026, 10, 1, 4))
        self.assertEqual(frame_window("ytd", ny, at(2026, 10, 2, 1)).since, at(2026, 1, 1, 5))
        self.assertEqual(frame_window("ytd", ams, at(2026, 9, 30, 23)).since, at(2025, 12, 31, 23))
