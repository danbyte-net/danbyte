"""Scheduled config-drift dispatch tests - Settings toggle, throttle, fan-out."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from core.models import DeploymentSettings, Organization, Tenant
from integrations import dispatch_drift as DD
from integrations.models import AutomationTarget, DeployRun


class _Base(TestCase):
    def setUp(self):
        from api.models import Device, DeviceType, Manufacturer, Site

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        site = Site.objects.create(tenant=self.tenant, name="AMS")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="C", slug="c")
        dt = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=mfr, model="X"
        )
        self.dev = Device.objects.create(
            tenant=self.tenant, name="sw1", device_type=dt, site=site
        )
        self.target = AutomationTarget.objects.create(
            tenant=self.tenant, name="awx", kind="awx",
            base_url="https://awx.test", job_template_id="7", token="tok", drift_check=True,
        )

        # AWX is asked whether the template takes a job type.
        asked = mock.patch("integrations.dispatch.safe_get", return_value=mock.Mock(
            status_code=200, json=lambda: {"ask_job_type_on_launch": False}))
        asked.start()
        self.addCleanup(asked.stop)

    def _enable(self, **kw):
        ds = DeploymentSettings.load()
        ds.config_drift_enabled = True
        for k, v in kw.items():
            setattr(ds, k, v)
        ds.save()
        return ds


class ScheduledDriftDispatchTests(_Base):
    def test_disabled_does_nothing(self):
        with mock.patch("integrations.dispatch.enqueue_deploy") as enq:
            res = DD.run_scheduled_drift_dispatch()
        self.assertEqual(res, {"enabled": False})
        enq.assert_not_called()
        self.assertEqual(DeployRun.objects.count(), 0)

    def test_enabled_dispatches_drift_run(self):
        self._enable()
        with mock.patch("requests.post") as post:
            post.return_value = mock.Mock(status_code=201, json=lambda: {"id": 9})
            res = DD.run_scheduled_drift_dispatch()
        self.assertEqual(res["runs"], 1)
        self.assertEqual(res["tenants"], 1)
        run = DeployRun.objects.get()
        self.assertEqual(run.event, "drift")
        self.assertEqual(run.device_ids, [str(self.dev.id)])
        ds = DeploymentSettings.load()
        self.assertIsNotNone(ds.config_drift_last_run)

    def test_second_immediate_call_is_throttled(self):
        self._enable(config_drift_interval_minutes=60)
        with mock.patch("requests.post") as post:
            post.return_value = mock.Mock(status_code=201, json=lambda: {"id": 9})
            DD.run_scheduled_drift_dispatch()
            res2 = DD.run_scheduled_drift_dispatch()
        self.assertEqual(res2, {"skipped": "throttled"})
        self.assertEqual(DeployRun.objects.count(), 1)

    def test_runs_again_after_interval_elapsed(self):
        ds = self._enable(config_drift_interval_minutes=60)
        ds.config_drift_last_run = timezone.now() - timedelta(minutes=61)
        ds.save()
        with mock.patch("requests.post") as post:
            post.return_value = mock.Mock(status_code=201, json=lambda: {"id": 9})
            res = DD.run_scheduled_drift_dispatch()
        self.assertEqual(res["runs"], 1)

    def test_disabled_target_not_dispatched(self):
        self.target.enabled = False
        self.target.save()
        self._enable()
        with mock.patch("integrations.dispatch.enqueue_deploy") as enq:
            res = DD.run_scheduled_drift_dispatch()
        enq.assert_not_called()
        self.assertEqual(res["runs"], 0)

    def test_inactive_tenant_skipped(self):
        self.tenant.is_active = False
        self.tenant.save()
        self._enable()
        with mock.patch("integrations.dispatch.enqueue_deploy") as enq:
            res = DD.run_scheduled_drift_dispatch()
        enq.assert_not_called()
        self.assertEqual(res["tenants"], 0)


class DriftTargetTests(_Base):
    """Only a target marked for it is started, and as a check."""

    def setUp(self):
        super().setUp()
        # Without a queue a deploy is dispatched on the spot.
        queue = mock.patch("jobs.followups.enqueue", side_effect=ConnectionError)
        queue.start()
        self.addCleanup(queue.stop)

    def _launch(self, template):
        """Run the schedule against an AWX whose template says ``template``;
        the body of the launch."""
        self._enable()
        with mock.patch("integrations.dispatch.safe_get") as get, mock.patch("integrations.dispatch.safe_post") as post:
            get.return_value = mock.Mock(status_code=200, json=lambda: template)
            post.return_value = mock.Mock(status_code=201, json=lambda: {"id": 9})
            DD.run_scheduled_drift_dispatch()
        return post.call_args.kwargs["json"] if post.called else None

    def test_an_unmarked_target_is_never_started(self):
        AutomationTarget.objects.update(drift_check=False)
        self._enable()
        with mock.patch("integrations.dispatch.enqueue_deploy") as enq:
            self.assertEqual(DD.run_scheduled_drift_dispatch()["runs"], 0)
        enq.assert_not_called()
        self.assertFalse(AutomationTarget(tenant=self.tenant).drift_check)

    def test_one_unmarked_while_its_run_waited(self):
        from .dispatch import dispatch_deploy

        AutomationTarget.objects.update(drift_check=False)
        run = DeployRun.objects.create(
            tenant=self.tenant, target=self.target, target_name="awx", event="drift")
        with mock.patch("integrations.dispatch.safe_post") as post:
            dispatch_deploy(str(self.target.pk), [str(self.dev.pk)], event="drift",
                            run_id=str(run.pk))
        post.assert_not_called()
        run.refresh_from_db()
        self.assertEqual((run.status, run.detail),
                         ("failed", "This target is not used for drift checks."))

    def test_the_payload_says_it_is_a_check(self):
        self.target.extra_vars = {"event": "remediate", "dry_run": False}
        self.target.save()
        body = self._launch({"ask_job_type_on_launch": False})
        self.assertEqual(
            (body["extra_vars"]["event"], body["extra_vars"]["dry_run"]), ("drift", True))
        self.assertTrue(DeployRun.objects.get().dry_run)

    def test_awx_is_asked_for_check_mode_where_the_template_lets_it(self):
        self.assertEqual(self._launch({"ask_job_type_on_launch": True})["job_type"], "check")
        self.assertIn("in check mode", DeployRun.objects.get().detail)

    def test_a_template_that_does_not(self):
        self.assertNotIn("job_type", self._launch({"ask_job_type_on_launch": False}))
        self.assertIn("with the job type of its template", DeployRun.objects.get().detail)

    def test_awx_that_does_not_answer_starts_nothing(self):
        self._enable()
        with mock.patch("integrations.dispatch.safe_get") as get, mock.patch("integrations.dispatch.safe_post") as post:
            get.return_value = mock.Mock(status_code=403, json=dict)
            DD.run_scheduled_drift_dispatch()
        post.assert_not_called()
        self.assertEqual(DeployRun.objects.get().status, "failed")

    def test_a_deploy_by_hand_is_as_before(self):
        from .dispatch import enqueue_deploy

        with mock.patch("integrations.dispatch.safe_get") as get, mock.patch("integrations.dispatch.safe_post") as post:
            post.return_value = mock.Mock(status_code=201, json=lambda: {"id": 9})
            enqueue_deploy(self.target, [self.dev.pk])
        get.assert_not_called()
        body = post.call_args.kwargs["json"]
        self.assertNotIn("job_type", body)
        self.assertNotIn("dry_run", body["extra_vars"])

    def test_each_target_gets_the_devices_of_its_tenant(self):
        other = Tenant.objects.create(org=self.tenant.org, name="Other", slug="other")
        AutomationTarget.objects.create(
            tenant=other, name="theirs", kind="awx", base_url="https://b.test",
            job_template_id="1", drift_check=True)
        self._enable()
        with mock.patch("integrations.dispatch.enqueue_deploy") as enq:
            DD.run_scheduled_drift_dispatch()
        self.assertEqual({c.args[0].name: list(c.args[1]) for c in enq.call_args_list},
                         {"awx": [self.dev.pk], "theirs": []})

    def test_the_upgrade_keeps_what_was_started(self):
        from importlib import import_module

        from django.apps import apps

        from core.upgrade_notes import _scheduled_drift_targets

        mark = import_module("integrations.migrations.0069_keep_scheduled_drift_checks").mark
        off = AutomationTarget.objects.create(
            tenant=self.tenant, name="off", kind="awx", enabled=False)
        AutomationTarget.objects.update(drift_check=False)
        mark(apps, None)  # the schedule is off
        self.assertFalse(AutomationTarget.objects.filter(drift_check=True).exists())
        self.assertEqual(_scheduled_drift_targets(), [])
        self._enable()
        mark(apps, None)
        off.refresh_from_db()
        self.target.refresh_from_db()
        self.assertEqual((self.target.drift_check, off.drift_check), (True, False))
        self.assertEqual([x["label"] for x in _scheduled_drift_targets()],
                         [f"awx ({self.tenant.name})"])

    def test_the_setting_lists_them(self):
        from django.contrib.auth.models import User

        self.client.force_login(User.objects.create_superuser("root", "r@a.c", "pw"))
        got = self.client.get("/api/deployment/email/")
        self.assertEqual(got.json()["config_drift_targets"], [
            {"id": str(self.target.pk), "name": "awx", "tenant": self.tenant.name}])
