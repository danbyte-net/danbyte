from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APITestCase

from api.models import (
    Cable,
    CableTermination,
    Device,
    DeviceRole,
    Interface,
    RearPort,
)
from core.models import Organization, Tenant

from .models import PortUtilizationRule
from .port_utilization import evaluate_port_rules

User = get_user_model()


class PortRuleEvalTests(APITestCase):
    """evaluate_port_rules: conditions, scoping and hysteresis."""

    def setUp(self):
        cache.clear()
        self.org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        self.role = DeviceRole.objects.create(
            tenant=self.tenant, name="Panel", slug="panel"
        )
        # pp-full: 1/1 cabled (100%); pp-empty: 0/1 (0%); cam: no ports.
        self.full = Device.objects.create(
            tenant=self.tenant, name="pp-full", role=self.role
        )
        i = Interface.objects.create(device=self.full, name="P1")
        c = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=c, end="A", interface=i)
        self.empty = Device.objects.create(
            tenant=self.tenant, name="pp-empty", role=self.role
        )
        Interface.objects.create(device=self.empty, name="P1")
        self.cam = Device.objects.create(tenant=self.tenant, name="cam-01")

    def _events(self, **rule_kwargs):
        PortUtilizationRule.objects.create(tenant=self.tenant, **rule_kwargs)
        with patch("monitoring.port_utilization.notify_event") as mock:
            result = evaluate_port_rules()
        return result, [c.args for c in mock.call_args_list]

    def test_above_fires_only_over_threshold(self):
        r, events = self._events(name="Full", condition="above", threshold_pct=90)
        self.assertEqual(r["fired"], 1)
        self.assertIn("pp-full", events[0][1])

    def test_below_fires_only_under_threshold(self):
        r, events = self._events(name="Idle", condition="below", threshold_pct=10)
        self.assertEqual(r["fired"], 1)
        self.assertIn("pp-empty", events[0][1])

    def test_no_ports_fires_for_portless_devices(self):
        r, events = self._events(name="Bare", condition="no_ports")
        self.assertEqual(r["fired"], 1)
        self.assertIn("cam-01", events[0][1])

    def test_role_scope_excludes_other_devices(self):
        # cam-01 has no role, so a role-scoped no_ports rule stays quiet.
        r, _ = self._events(name="Bare", condition="no_ports", role=self.role)
        self.assertEqual(r["fired"], 0)

    def test_device_scope_hits_only_that_device(self):
        r, events = self._events(
            name="One", condition="above", threshold_pct=50, device=self.full
        )
        self.assertEqual(r["fired"], 1)
        self.assertIn("pp-full", events[0][1])

    def test_hysteresis_no_refire_until_cleared(self):
        rule = PortUtilizationRule.objects.create(
            tenant=self.tenant, name="Full", condition="above", threshold_pct=90
        )
        with patch("monitoring.port_utilization.notify_event") as mock:
            evaluate_port_rules()
            evaluate_port_rules()
        self.assertEqual(mock.call_count, 1)
        # Condition stops holding → re-armed, next crossing fires again.
        CableTermination.objects.all().delete()
        with patch("monitoring.port_utilization.notify_event") as mock:
            r = evaluate_port_rules()
        self.assertEqual(r["rearmed"], 1)
        i = Interface.objects.get(device=self.full)
        c = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=c, end="A", interface=i)
        with patch("monitoring.port_utilization.notify_event") as mock:
            evaluate_port_rules()
        self.assertEqual(mock.call_count, 1)
        self.assertTrue(rule.enabled)

    def test_disabled_rule_is_ignored(self):
        r, _ = self._events(
            name="Off", condition="above", threshold_pct=1, enabled=False
        )
        self.assertEqual(r["fired"], 0)


class PortRuleIsolationTests(APITestCase):
    """One rule that can't be evaluated is logged and skipped; the others,
    in every tenant, still run (#555)."""

    def setUp(self):
        cache.clear()
        self.tenants = []
        for slug in ("acme", "globex"):
            org = Organization.objects.create(name=slug, slug=slug)
            t = Tenant.objects.create(org=org, name=slug, slug=slug)
            d = Device.objects.create(tenant=t, name=f"{slug}-pp")
            i = Interface.objects.create(device=d, name="P1")
            c = Cable.objects.create(tenant=t)
            CableTermination.objects.create(cable=c, end="A", interface=i)
            self.tenants.append(t)
        acme, globex = self.tenants
        # Name order puts the broken rule between the good ones. A NULL
        # threshold can no longer be stored (0127), so the failure is forced.
        for tenant, name in ((acme, "aaa-good"), (globex, "mmm-bad"),
                             (globex, "nnn-good"), (acme, "zzz-good")):
            PortUtilizationRule.objects.create(tenant=tenant, name=name,
                                               condition="above", threshold_pct=0)
        from . import port_utilization

        real = port_utilization._evaluate_rule

        def evaluate(rule, count_virtual):
            if rule.name == "mmm-bad":
                raise TypeError("'>=' not supported between 'float' and 'NoneType'")
            return real(rule, count_virtual)

        patcher = patch("monitoring.port_utilization._evaluate_rule", side_effect=evaluate)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_broken_rule_is_skipped_and_the_rest_fire(self):
        with patch("monitoring.port_utilization.notify_event") as mock, \
                self.assertLogs("monitoring.port_utilization", "ERROR") as logs:
            r = evaluate_port_rules()
        self.assertEqual(r, {"fired": 3, "rearmed": 0, "rules": 4, "skipped": 1})
        rules = sorted((c.args[0], c.args[3]["rule_name"]) for c in mock.call_args_list)
        acme, globex = self.tenants
        self.assertEqual(rules, sorted([(acme.id, "aaa-good"), (globex.id, "nnn-good"),
                                        (acme.id, "zzz-good")]))
        self.assertIn(str(PortUtilizationRule.objects.get(name="mmm-bad").pk),
                      logs.output[0])

    def test_the_scheduled_run_finishes_and_counts_the_skip(self):
        from io import StringIO

        from django.core.management import call_command

        from core.models import ScheduledRun

        with patch("monitoring.port_utilization.notify_event"), \
                self.assertLogs("monitoring.port_utilization", "ERROR"):
            call_command("check_utilization", stdout=StringIO())
        run = ScheduledRun.objects.get(name="utilization")
        self.assertEqual(run.status, ScheduledRun.OK)
        self.assertIn("3 port alert(s) fired", run.summary)
        self.assertIn("4 rule(s), 1 skipped", run.summary)


class PortRuleCountingTests(APITestCase):
    """The sweep reads the device card's counts (0.17): physical interfaces
    and front ports, virtual interfaces only when the deployment counts
    them, rear ports never."""

    def setUp(self):
        cache.clear()
        self.org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        # sw: 1 of 1 physical port cabled, plus two SVIs (100% counted, 33%
        # with the SVIs counted); vr: only a loopback; pp: only a rear port.
        self.sw = Device.objects.create(tenant=self.tenant, name="sw")
        i = Interface.objects.create(device=self.sw, name="Gi1")
        c = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=c, end="A", interface=i)
        Interface.objects.create(device=self.sw, name="Vlan10", virtual=True)
        Interface.objects.create(device=self.sw, name="Vlan20", type="virtual")
        self.vr = Device.objects.create(tenant=self.tenant, name="vr")
        Interface.objects.create(device=self.vr, name="lo0", virtual=True)
        self.pp = Device.objects.create(tenant=self.tenant, name="pp")
        RearPort.objects.create(device=self.pp, name="R1", positions=12)
        self.cam = Device.objects.create(tenant=self.tenant, name="cam")

    def _run(self, **rule_kwargs):
        PortUtilizationRule.objects.create(tenant=self.tenant, **rule_kwargs)
        with patch("monitoring.port_utilization.notify_event") as mock:
            result = evaluate_port_rules()
        return result, {c.args[1].split()[1]: c.args for c in mock.call_args_list}

    def test_no_ports_still_means_no_port_of_any_kind(self):
        r, events = self._run(name="Bare", condition="no_ports")
        # vr has only a virtual port and pp only a rear one: both have ports.
        self.assertEqual(list(events), ["cam"])
        self.assertEqual(r["fired"], 1)

    def test_threshold_rules_skip_devices_with_nothing_counted(self):
        r, events = self._run(name="Idle", condition="below", threshold_pct=50)
        self.assertEqual(r["fired"], 0, events)

    def test_setting_on_counts_virtual_interfaces(self):
        from core.models import DeploymentSettings

        ds = DeploymentSettings.load()
        ds.port_count_virtual = True
        ds.save()
        r, events = self._run(name="Idle", condition="below", threshold_pct=50)
        # sw: 1 of 3 (33%); vr: 0 of 1. pp's rear port still does not count.
        self.assertEqual(sorted(events), ["sw", "vr"])
        _, _, body, payload = events["sw"]
        self.assertIn("uses 1 of 3 ports (33%)", body)
        self.assertNotIn("Virtual interfaces not counted", body)
        self.assertIs(payload["count_virtual"], True)

    def test_message_and_payload_state_the_basis(self):
        Device.objects.create(tenant=self.tenant, name="plain")
        plain = Device.objects.get(name="plain")
        j = Interface.objects.create(device=plain, name="Gi1")
        c = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=c, end="A", interface=j)
        r, events = self._run(name="Full", condition="above", threshold_pct=90)
        self.assertEqual(sorted(events), ["plain", "sw"])
        _, _, body, payload = events["sw"]
        self.assertIn("uses 1 of 1 ports (100%)", body)
        self.assertIn("Virtual interfaces not counted.", body)
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["virtual"], 2)
        self.assertIs(payload["count_virtual"], False)
        self.assertNotIn("Virtual interfaces", events["plain"][2])

    def test_no_ports_and_zero_percent_do_not_refire(self):
        """The hysteresis flag stores the pct, and 0 is one: it must still
        read as "already alerted"."""
        PortUtilizationRule.objects.create(
            tenant=self.tenant, name="Bare", condition="no_ports"
        )
        Interface.objects.create(device=self.pp, name="Gi1")  # 0% used
        PortUtilizationRule.objects.create(
            tenant=self.tenant, name="Idle", condition="below", threshold_pct=10
        )
        with patch("monitoring.port_utilization.notify_event") as mock:
            evaluate_port_rules()
            evaluate_port_rules()
        names = sorted(c.args[1].split()[1] for c in mock.call_args_list)
        self.assertEqual(names, ["cam", "pp"])


class PortRuleApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_crud_and_threshold_validation(self):
        r = self.client.post(
            "/api/monitoring/port-utilization-rules/",
            {"name": "Panels near full", "condition": "above",
             "threshold_pct": 90},
            format="json",
        )
        self.assertEqual(r.status_code, 201, r.content)
        rule_id = r.json()["id"]
        r = self.client.patch(
            f"/api/monitoring/port-utilization-rules/{rule_id}/",
            {"threshold_pct": 80},
            format="json",
        )
        self.assertEqual(r.json()["threshold_pct"], 80)
        # above/below without a threshold is rejected with a field error.
        r = self.client.post(
            "/api/monitoring/port-utilization-rules/",
            {"name": "Broken", "condition": "below"},
            format="json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("threshold_pct", r.json())


class PortRuleThresholdRequiredTests(APITestCase):
    """An above/below rule always has a threshold (#555): the API answers a
    field error, the database refuses an enabled row without one, and the
    upgrade switches off rows saved before the rule existed."""

    URL = "/api/monitoring/port-utilization-rules/"

    def setUp(self):
        self.org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _post(self, **body):
        return self.client.post(self.URL, {"name": "R", **body}, format="json")

    def _patch(self, rule, **body):
        return self.client.patch(f"{self.URL}{rule.pk}/", body, format="json")

    def test_create_needs_a_threshold_for_above_and_below(self):
        for condition in ("above", "below"):
            for body in ({}, {"threshold_pct": None}):
                r = self._post(condition=condition, **body)
                self.assertEqual(r.status_code, 400, (condition, body))
                self.assertIn("threshold_pct", r.json())
        self.assertEqual(self._post(condition="no_ports").status_code, 201)
        self.assertEqual(PortUtilizationRule.objects.count(), 1)

    def test_put_and_patch_cannot_drop_the_threshold(self):
        rule = PortUtilizationRule.objects.create(
            tenant=self.tenant, name="R", condition="above", threshold_pct=90
        )
        r = self._patch(rule, threshold_pct=None)
        self.assertEqual(r.status_code, 400)
        self.assertIn("threshold_pct", r.json())
        r = self.client.put(f"{self.URL}{rule.pk}/",
                            {"name": "R", "condition": "below", "threshold_pct": None},
                            format="json")
        self.assertEqual(r.status_code, 400)
        rule.refresh_from_db()
        self.assertEqual((rule.condition, rule.threshold_pct), ("above", 90))

    def test_patch_switching_to_a_threshold_condition_needs_one(self):
        rule = PortUtilizationRule.objects.create(
            tenant=self.tenant, name="R", condition="no_ports"
        )
        r = self._patch(rule, condition="below")
        self.assertEqual(r.status_code, 400)
        self.assertIn("threshold_pct", r.json())
        r = self._patch(rule, condition="below", threshold_pct=5)
        self.assertEqual(r.status_code, 200, r.content)

    def test_the_database_refuses_an_enabled_rule_without_a_threshold(self):
        from django.db import IntegrityError, transaction

        for condition in ("above", "below"):
            with self.assertRaises(IntegrityError), transaction.atomic():
                PortUtilizationRule.objects.create(
                    tenant=self.tenant, name="R", condition=condition
                )
        # no_ports needs none; a disabled rule may wait for one.
        PortUtilizationRule.objects.create(tenant=self.tenant, name="N",
                                           condition="no_ports")
        PortUtilizationRule.objects.create(tenant=self.tenant, name="D",
                                           condition="above", enabled=False)

    def test_the_migration_disables_rules_without_a_threshold(self):
        import importlib

        from django.apps import apps
        from django.db import connection

        mod = importlib.import_module(
            "monitoring.migrations.0126_disable_port_rules_without_threshold"
        )
        # Rows from before 0127: drop the constraint inside the test's
        # transaction (rolled back with it) to store them.
        with connection.cursor() as cur:
            cur.execute("ALTER TABLE monitoring_portutilizationrule "
                        "DROP CONSTRAINT portutilrule_threshold_required")
        make = PortUtilizationRule.objects.create
        bad = make(tenant=self.tenant, name="a", condition="above")
        make(tenant=self.tenant, name="b", condition="below")
        make(tenant=self.tenant, name="g", condition="above", threshold_pct=80)
        make(tenant=self.tenant, name="n", condition="no_ports")

        for _ in range(2):  # idempotent
            mod.disable_rules_without_threshold(apps, None)

        enabled = dict(PortUtilizationRule.objects.values_list("name", "enabled"))
        self.assertEqual(enabled, {"a": False, "b": False, "g": True, "n": True})
        # Kept, not deleted, with its settings intact.
        bad.refresh_from_db()
        self.assertEqual((bad.condition, bad.threshold_pct), ("above", None))
