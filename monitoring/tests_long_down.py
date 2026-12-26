"""A host that doesn't answer is down for as long as that lasts, and every page
says the same: stale is a label for it, not a third answer."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone

from . import rollups, uptime
from .checkers import CheckOutcome
from .models import CheckState, StateTransition
from .state import apply_outcome
from .tests_sla import _Base


class PagesAgreeTests(_Base):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        self.dev, self.ip = self.device("dead", 1)
        CheckState.objects.exclude(template=self.ping).delete()
        StateTransition.objects.all().delete()
        self.state = CheckState.objects.get()
        self.tr(self.ip, self.ping, self.now - timedelta(days=40), "up")
        user = User.objects.create_superuser("chief", "r@a.c", "x")
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()

    def fails_from(self, at):
        """Every five minutes since ``at``, through the real state machine."""
        while at < self.now:
            change = apply_outcome(
                self.state, rise=1, fall=3, outcome=CheckOutcome("down", None), now=at,
                stale_after_scans=10)
            if change is not None:
                change.save()
            at += timedelta(minutes=5)
        self.state.save()

    def get(self, path, **params):
        r = self.client.get(f"/api/monitoring/{path}", params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_ten_days_down_is_the_same_everywhere(self):
        self.fails_from(self.now - timedelta(days=10))
        self.assertEqual(self.state.status, "stale")
        rollups.backfill(32, self.now)
        column = self.client.post(
            "/api/monitoring/sla-status/",
            {"kind": "prefix", "ids": [str(self.prefix.pk)], "frame": "30d"},
            content_type="application/json").json()["results"][str(self.prefix.pk)]
        check = self.get(f"checks/{self.state.pk}/", days=30)["figures"]
        figures = {
            "address": self.get(f"ips/{self.ip.pk}/timeline/", days=30)["summary"]["uptime_pct"],
            "device": self.get(f"devices/{self.dev.pk}/timeline/", days=30)["summary"]["uptime_pct"],
            "uptime": uptime.ip_uptime(self.ip, 30)["overall_uptime_pct"],
            "check": check["availability"],
            "performance": self.get("explore/", group_by="device", days=30)["rows"][0][
                "availability"],
            "prefix list": column["availability"]["availability"],
        }
        for page, figure in figures.items():
            # Stored figures count whole days, so up to one of thirty.
            self.assertAlmostEqual(figure, 66.7, delta=1.5, msg=page)
        self.assertEqual((check["coverage"], check["incidents"]), (100.0, 1))
