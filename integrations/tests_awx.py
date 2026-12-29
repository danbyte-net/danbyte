"""How a deploy run in AWX ended: the launch, asking, lost answers, pipelines
that wait, and a result set by hand. AWX is a fake here; nothing goes out."""
from __future__ import annotations

import json
import ssl
from datetime import timedelta
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.core.management import call_command
from django.utils import timezone
from urllib3.exceptions import MaxRetryError, NewConnectionError, ReadTimeoutError
from urllib3.exceptions import SSLError as PoolSSLError

from api.models import Device, Site
from audit.models import ChangeLogEntry
from auth_api.models import UserProfile
from core.ssrf import SSRFError
from integrations import awx
from integrations import pipelines as P
from integrations.dispatch import dispatch_deploy
from integrations.models import AutomationTarget, DeployPipelineRun, DeployRun

from .tests_pipelines import _Base, grant

TOKEN = "s3cret-token"


class Answer:
    def __init__(self, code=200, data=None):
        self.status_code = code
        self.data = data
        self.text = json.dumps(data) if data is not None else "<html>"

    def json(self):
        if self.data is None:
            raise ValueError("no json")
        return self.data


class FakeAwx:
    """Jobs by number, and what a launch or a question answers instead."""

    def __init__(self):
        self.jobs, self.launches, self.asked = {}, [], []
        self.launch = self.answer = None

    def add(self, run_id, status="running", **kw):
        number = max(self.jobs, default=40) + 1
        self.jobs[number] = {"id": number, "type": "job", "status": status,
                             "extra_vars": json.dumps({"run_id": str(run_id)}), **kw}
        return number

    @staticmethod
    def _give(answer):
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def post(self, url, json=None, headers=None, **kw):
        self.launches.append((url, json, headers))
        if self.launch is not None:
            return self._give(self.launch)
        number = self.add(json["extra_vars"]["run_id"], "pending")
        return Answer(201, {"id": number, "type": "job"})

    def get(self, url, params=None, headers=None, **kw):
        self.asked.append((url, params))
        if self.answer is not None:
            return self._give(self.answer)
        path = url.split("/api/v2/")[1]
        if path == "jobs/":
            rows = sorted(self.jobs.values(), key=lambda j: -j["id"])
            size, page = params["page_size"], params["page"]
            more = len(rows) > size * page
            return Answer(200, {"results": rows[size * (page - 1):size * page],
                                "next": "/api/v2/jobs/?page=2" if more else None})
        job = self.jobs.get(int(path.split("/")[1]))
        return Answer(200, job) if job else Answer(404, {"detail": "Not found."})


class _Awx(_Base):
    def setUp(self):
        super().setUp()
        self.awx = FakeAwx()
        self.target = AutomationTarget.objects.create(
            tenant=self.tenant, name="AWX", kind="awx", job_template_id="7", token=TOKEN,
            base_url="https://user:pw123@awx.example/")
        for where, fake in (("dispatch.safe_post", self.post), ("awx.safe_get", self.awx.get)):
            p = mock.patch(f"integrations.{where}", side_effect=fake)
            p.start()
            self.addCleanup(p.stop)

    def post(self, url, **kw):
        return self.awx.post(url, **kw) if "awx.example" in url else self._post(url, **kw)

    def launch(self, answer=None, **kw):
        self.awx.launch = answer
        run = DeployRun.objects.create(tenant=self.tenant, target=self.target,
                                       target_name="AWX", device_ids=[str(self.dev.pk)], **kw)
        self.send(run)
        return run

    def send(self, run):
        dispatch_deploy(str(self.target.pk), run.device_ids, run_id=str(run.pk), event=run.event)
        run.refresh_from_db()

    def ask(self, *runs, minutes=2):
        with self.captureOnCommitCallbacks(execute=True):
            got = awx.ask_due(timezone.now() + timedelta(minutes=minutes))
        for r in runs:
            r.refresh_from_db()
        return got


class LaunchTests(_Awx):
    def test_the_number_is_kept(self):
        run = self.launch()
        self.assertEqual((run.status, run.job_id, run.sent_to),
                         ("launched", "41", "https://awx.example"))
        self.assertIsNone(run.finished_at)
        self.assertEqual(awx.job_url(run), "https://awx.example/#/jobs/playbook/41")

    def test_lost_answers_are_unknown(self):
        pool = mock.Mock()
        for lost in (
            requests.ReadTimeout(ReadTimeoutError(pool, "/", "read timed out")),
            requests.ConnectionError(ConnectionResetError(104, "reset")),
            OSError("boom"), Answer(502), Answer(408), Answer(201, {}), Answer(200),
        ):
            with self.subTest(lost):
                run = self.launch(lost)
                self.assertEqual(run.status, "unknown", run.detail)
                self.assertIsNone(run.finished_at)
                self.assertIsNotNone(run.next_ask_at)

    def test_what_never_reached_awx_failed(self):
        pool = mock.Mock()
        for exc in (
            requests.ConnectionError(MaxRetryError(pool, "/", NewConnectionError(pool, "no"))),
            requests.exceptions.SSLError(MaxRetryError(
                pool, "/", PoolSSLError(ssl.SSLCertVerificationError(1, "self-signed")))),
            requests.ConnectTimeout(), SSRFError("Host is blocked."),
        ):
            with self.subTest(exc):
                run = self.launch(exc)
                self.assertEqual(run.status, "failed", run.detail)
                self.assertIsNone(run.next_ask_at)

    def test_a_refusal_failed_and_names_no_secret(self):
        self.target.extra_vars = {"db": {"password": "hunter22"}}
        self.target.save()
        run = self.launch(Answer(400, {"detail": f"bad hunter22 {TOKEN}"}))
        self.assertEqual((run.status, run.detail), ("failed", "AWX returned 400: bad *** ***"))

    def test_the_token_is_not_in_the_error(self):
        exc = requests.exceptions.InvalidHeader(f"in header value: 'Bearer {TOKEN}'")
        with self.assertLogs("danbyte.deploy") as logs:
            run = self.launch(exc)
        self.assertEqual(run.status, "failed")
        self.assertNotIn(TOKEN, run.detail + "".join(logs.output))

    def test_a_run_is_sent_once(self):
        run = self.launch(requests.ReadTimeout())
        self.send(run)
        DeployRun.objects.filter(pk=run.pk).update(status="queued")
        self.send(run)
        self.assertEqual(len(self.awx.launches), 1)

    def test_the_target_cannot_change_the_run_id(self):
        self.target.extra_vars = {"run_id": "mine"}
        self.target.save()
        run = self.launch()
        self.assertEqual(self.awx.launches[0][1]["extra_vars"]["run_id"], str(run.pk))

    def test_variables_that_awx_ignores_are_named(self):
        run = self.launch(Answer(201, {"id": 9, "ignored_fields": {"extra_vars": {"a": 1}}}))
        self.assertEqual(run.status, "launched")
        self.assertIn("ignored the variables", run.detail)


class AskTests(_Awx):
    def test_running_then_each_end(self):
        for word, status in (("successful", "succeeded"), ("failed", "failed"),
                             ("error", "failed"), ("canceled", "cancelled")):
            with self.subTest(word):
                run = self.launch()
                job = self.awx.jobs[int(run.job_id)]
                self.ask(run)
                self.assertEqual((run.status, run.last_answer), ("launched", "pending"))
                job["status"] = "running"
                self.ask(run, minutes=4)
                self.assertEqual(run.status, "running")
                self.assertIsNone(run.finished_at)
                job.update(status=word, job_explanation=f"because {TOKEN}")
                self.ask(run, minutes=6)
                self.assertEqual(run.status, status)
                self.assertIn("because ***", run.detail)
                self.assertIsNotNone(run.finished_at)
                self.assertIsNone(run.next_ask_at)

    def test_it_says_that_it_was_a_check(self):
        run = self.launch()
        self.awx.jobs[41].update(status="successful", job_type="check")
        self.ask(run)
        self.assertEqual(run.detail, "AWX job 41 succeeded in check mode.")

    def test_no_answer_changes_nothing(self):
        run, second = self.launch(), self.launch()
        for answer in (Answer(500), Answer(401), Answer(200), requests.ReadTimeout()):
            with self.subTest(answer):
                DeployRun.objects.update(next_ask_at=timezone.now())
                self.awx.asked.clear()
                self.awx.answer = answer
                self.ask(run, second)
                # The target is asked once in a round.
                self.assertEqual(len(self.awx.asked), 1)
                self.assertEqual((run.status, second.status), ("launched", "launched"))
        self.assertIn("in time", run.last_answer or second.last_answer)

    def test_a_silent_target_does_not_hold_up_others(self):
        run = self.launch()
        self.awx.answer = Answer(500)
        fine = AutomationTarget.objects.create(
            tenant=self.tenant, name="Two", kind="awx", base_url="https://two.example")
        other = DeployRun.objects.create(
            tenant=self.tenant, target=fine, target_name="Two", status="launched", job_id="5",
            sent_at=timezone.now(), sent_to="https://two.example", next_ask_at=timezone.now())

        def get(url, **kw):
            return Answer(200, {"id": 5, "status": "successful"}) if "two" in url \
                else self.awx.get(url, **kw)

        with mock.patch("integrations.awx.safe_get", side_effect=get):
            self.ask(run, other)
        self.assertEqual((run.status, other.status), ("launched", "succeeded"))

    def test_a_job_that_is_gone(self):
        run = self.launch()
        self.awx.jobs.clear()
        self.ask(run)
        self.assertEqual(run.status, "unknown")
        self.assertIsNotNone(run.next_ask_at)

    def test_another_awx_is_not_asked(self):
        run = self.launch()
        self.target.base_url = "https://new.example"
        self.target.save()
        self.ask(run)
        self.assertEqual((run.status, run.next_ask_at, self.awx.asked), ("unknown", None, []))

    def test_a_number_that_belongs_to_another_run(self):
        run = self.launch()
        self.awx.jobs[41].update(status="successful", extra_vars='{"run_id": "other"}')
        self.ask(run)
        self.assertEqual((run.status, run.next_ask_at), ("unknown", None))

    def test_it_ends_after_a_week(self):
        run = self.launch()
        self.awx.answer = Answer(500)
        self.ask(run, minutes=6 * 24 * 60)
        self.assertEqual(run.status, "launched")
        self.ask(run, minutes=7 * 24 * 60 + 31)
        self.assertEqual((run.status, run.next_ask_at), ("unknown", None))

    def test_the_pauses_grow(self):
        run = self.launch()
        for age, pause in ((0.5, 1), (5, 5), (48, 30)):
            now = run.sent_at + timedelta(hours=age)
            self.assertEqual(awx.next_ask(run, now) - now, timedelta(minutes=pause))

    def test_runs_from_before_are_left_alone(self):
        old = DeployRun.objects.create(tenant=self.tenant, target=self.target,
                                       target_name="AWX", status="launched")
        self.assertEqual(self.ask(old, minutes=99999), {"asked": 0, "lost": 0})
        self.assertEqual(old.status, "launched")

    def test_the_command(self):
        run = self.launch()
        DeployRun.objects.update(next_ask_at=timezone.now())
        self.awx.jobs[41]["status"] = "successful"
        call_command("deploy_results", verbosity=0, stdout=mock.Mock())
        run.refresh_from_db()
        self.assertEqual(run.status, "succeeded")


class LostLaunchTests(_Awx):
    def lost(self, **kw):
        return self.launch(requests.ReadTimeout(), **kw)

    def test_the_job_is_found_by_the_run_id(self):
        run = self.lost()
        for _ in range(60):
            self.awx.add("something else", "successful")
        number = self.awx.add(run.pk, "running")
        for _ in range(60):
            self.awx.add("something else", "successful")
        self.ask(run)
        self.assertEqual((run.status, run.job_id), ("running", str(number)))
        self.awx.jobs[number]["status"] = "successful"
        self.ask(run, minutes=4)
        self.assertEqual(run.status, "succeeded")
        self.assertEqual(len(self.awx.launches), 1)

    def test_not_found_stays_unknown(self):
        run = self.lost()
        self.awx.add("something else")
        self.ask(run)
        self.assertEqual(run.status, "unknown")
        self.assertIsNotNone(run.next_ask_at)

    def test_only_when_it_is_certain(self):
        run = self.lost()
        first = self.awx.add(run.pk, "successful", job_slice_count=2)
        self.ask(run)
        self.assertEqual(run.status, "unknown")
        self.awx.jobs[first]["job_slice_count"] = 1
        second = self.awx.add(run.pk, "failed")
        self.ask(run, minutes=4)
        self.assertEqual(run.status, "unknown")
        self.awx.jobs[second]["launch_type"] = "relaunch"
        self.ask(run, minutes=6)
        self.assertEqual((run.status, run.job_id), ("succeeded", str(first)))

    def test_a_worker_that_died(self):
        run = self.launch()
        DeployRun.objects.filter(pk=run.pk).update(status="queued", job_id="")
        self.assertEqual(self.ask(run, minutes=2)["lost"], 0)
        self.assertEqual(run.status, "queued")
        self.assertEqual(self.ask(run, minutes=6)["lost"], 1)
        self.assertEqual((run.status, run.job_id), ("launched", "41"))


class AwxPipelineTests(_Awx):
    def start(self, answer=None, **opts):
        self.awx.launch = answer
        self.login()
        run = self.deploy(self.pipeline((self.target, opts), (self.t_push, {})))
        return run, DeployRun.objects.get(pipeline_run=run, pipeline_step=1)

    def test_waits_for_the_result(self):
        run, dr = self.start(wait_for_result=True)
        self.assertEqual(self.posts, [])
        self.awx.jobs[41]["status"] = "successful"
        self.ask(run, dr)
        self.assertEqual((run.status, len(self.posts)), ("succeeded", 1))

    def test_a_cancelled_job_stops_it(self):
        run, dr = self.start(wait_for_result=True)
        self.awx.jobs[41]["status"] = "canceled"
        self.ask(run, dr)
        self.assertEqual((run.status, run.detail), ("failed", "Step 1 AWX was cancelled."))
        self.assertEqual(self.posts, [])

    def test_without_waiting_it_goes_on_as_before(self):
        run, dr = self.start()
        self.assertEqual((run.status, len(self.posts)), ("succeeded", 1))
        self.assertEqual(self.posts[0][1]["steps"][0]["status"], "succeeded")
        got = self.client.get(f"/api/deploy-pipeline-runs/{run.pk}/").json()
        self.assertEqual(got["steps"][0]["status"], "running")

    def test_unknown_holds_it(self):
        for opts in ({}, {"wait_for_result": True, "timeout_minutes": 1}):
            with self.subTest(opts):
                self.posts.clear()
                self.awx.launch = requests.ReadTimeout()
                self.login()
                run = self.deploy(self.pipeline((self.target, opts), (self.t_push, {}),
                                                name=f"p{len(opts)}"))
                P.sweep_timeouts(timezone.now() + timedelta(hours=3))
                with self.captureOnCommitCallbacks(execute=True):
                    P.advance(str(run.pk))
                run.refresh_from_db()
                self.assertEqual((run.status, self.posts), ("running", []))
                got = self.client.get(f"/api/deploy-pipeline-runs/{run.pk}/").json()
                self.assertEqual(got["steps"][0]["status"], "unknown")

    def test_a_found_job_gets_its_time(self):
        run, dr = self.start(requests.ReadTimeout(), wait_for_result=True, timeout_minutes=5)
        self.awx.add(dr.pk, "running")
        self.ask(run, dr, minutes=50)
        self.assertEqual((run.status, dr.status), ("running", "running"))
        self.assertGreater(dr.result_deadline, timezone.now() + timedelta(minutes=54))

    def test_past_the_timeout_only_the_pipeline_fails(self):
        run, dr = self.start(wait_for_result=True, timeout_minutes=5)
        late = timezone.now() + timedelta(minutes=6)
        self.assertEqual(P.sweep_timeouts(late), 1)
        self.assertEqual(P.sweep_timeouts(late), 0)
        self.awx.jobs[41]["status"] = "successful"
        self.ask(run, dr, minutes=7)
        self.assertEqual((run.status, dr.status), ("failed", "succeeded"))
        self.assertIn("within 5 minutes", run.detail)
        self.assertEqual(self.posts, [])

    def test_cancel_leaves_the_job(self):
        run, dr = self.start(wait_for_result=True)
        P.cancel(run)
        run.refresh_from_db()
        dr.refresh_from_db()
        self.assertEqual((run.status, dr.status), ("cancelled", "launched"))
        self.assertIn("may still be running", run.detail)

    def test_awx_can_wait_in_a_new_pipeline(self):
        self.login()
        r = self.client.post("/api/deploy-pipelines/", {"name": "N", "steps": [
            {"target": str(self.target.pk), "wait_for_result": True}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)


class SetResultTests(_Awx):
    def setUp(self):
        super().setUp()
        self.run_ = self.launch(requests.ReadTimeout())
        self.url = f"/api/deploy-runs/{self.run_.pk}/set-result/"

    def user(self, name, **grants):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u, role="custom").tenants.add(self.tenant)
        for slug, acts in grants.items():
            grant(u, self.tenant, slug, acts)
        return u

    def say(self, status="succeeded"):
        return self.client.post(self.url, {"status": status}, format="json")

    def test_it_is_set_and_logged(self):
        u = self.user("boss", device=["view"], deployrun=["view", "change"])
        self.login(u)
        got = self.say("failed")
        self.assertEqual((got.status_code, got.json()["status"]), (200, "failed"))
        self.assertTrue(got.json()["can_retry"])
        entry = ChangeLogEntry.objects.get(object_id=str(self.run_.pk))
        self.assertEqual((entry.user, entry.changes),
                         (u, {"status": {"old": "unknown", "new": "failed"}}))
        self.awx.add(self.run_.pk, "successful")
        self.ask(self.run_, minutes=5)
        self.assertEqual(self.run_.status, "failed")
        self.assertEqual(self.say().status_code, 409)

    def test_only_succeeded_or_failed(self):
        self.login(self.user("boss", device=["view"], deployrun=["view", "change"]))
        self.assertEqual(self.say("cancelled").status_code, 400)

    def test_not_without_the_right(self):
        self.login(self.user("viewer", device=["view"], deployrun=["view"]))
        self.assertEqual(self.say().status_code, 403)

    def test_not_with_a_device_out_of_sight(self):
        site = Site.objects.create(tenant=self.tenant, name="FRA")
        hidden = Device.objects.create(tenant=self.tenant, name="r2", site=site,
                                       device_type=self.dev.device_type)
        DeployRun.objects.filter(pk=self.run_.pk).update(
            device_ids=[str(self.dev.pk), str(hidden.pk)])
        u = self.user("ams", deployrun=["view", "change"])
        grant(u, self.tenant, "device", ["view"]).sites.add(self.dev.site)
        self.login(u)
        self.assertEqual(self.say().status_code, 403)
        got = self.client.get(f"/api/deploy-runs/{self.run_.pk}/").json()
        self.assertEqual([o["name"] for o in got["objects"]], ["r1"])
        self.run_.refresh_from_db()
        self.assertEqual(self.run_.status, "unknown")

    def test_not_from_another_tenant(self):
        DeployRun.objects.filter(pk=self.run_.pk).update(tenant=self.other)
        self.login(self.user("boss", device=["view"], deployrun=["view", "change"]))
        self.assertEqual(self.say().status_code, 404)

    def test_unknown_is_never_sent_again(self):
        self.login(self.user("boss", device=["view"], deployrun=["view", "change"],
                             automationtarget=["view", "change"]))
        url = f"/api/deploy-runs/{self.run_.pk}/"
        self.assertFalse(self.client.get(url).json()["can_retry"])
        self.assertEqual(self.client.post(f"{url}retry/").status_code, 400)
        self.assertEqual(len(self.awx.launches), 1)

    def test_the_pipeline_goes_on(self):
        self.awx.launch = requests.ReadTimeout()
        self.login()
        run = self.deploy(self.pipeline((self.target, {}), (self.t_push, {})))
        dr = DeployRun.objects.get(pipeline_run=run, pipeline_step=1)
        self.login(self.user("boss", device=["view"], deployrun=["view", "change"]))
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/deploy-runs/{dr.pk}/set-result/", {"status": "succeeded"},
                             format="json")
        self.assertEqual(DeployPipelineRun.objects.get(pk=run.pk).status, "succeeded")
        self.assertEqual(len(self.posts), 1)

    def test_the_api_has_no_secrets(self):
        self.login(self.user("boss", device=["view"], deployrun=["view"]))
        text = self.client.get(f"/api/deploy-runs/{self.run_.pk}/").content.decode()
        self.assertNotIn("pw123", text)
        self.assertNotIn(TOKEN, text)
