"""Where a sync waits, and how often it is tried (:mod:`core.sync_lanes`).

The queues are real ones, under names no worker listens to."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import timedelta
from unittest import mock

import django_rq
from django.test import TestCase
from django.utils import timezone
from rq import Queue, SimpleWorker

from . import sync_lanes

CALLS: list = []


def job(what: str, *rest):
    CALLS.append(what)
    if what == "raises":
        raise RuntimeError("no")
    if what == "far":
        sync_lanes.progress(1, 2)
        CALLS.append(sync_lanes.state(rest[0]))
    if what == "asked" and CALLS.count("asked") == 1:
        # Somebody presses the button while this runs.
        CALLS.append(sync_lanes.submit(
            rest[0], job, "asked", rest[0], timeout=60, asked=True, again=True))
    return {"error": "no"} if what == "fails" else {"skipped": "x"} if what == "skips" else {}


@contextmanager
def lanes():
    """``(low, high)`` of one test alone, gone afterwards."""
    connection, mark = django_rq.get_connection("default"), uuid.uuid4().hex[:8]
    low, high = (Queue(f"test-{mark}-{n}", connection=connection) for n in ("low", "high"))
    named = {"low": low, "high": high, low.name: low, high.name: high}
    with mock.patch.object(django_rq, "get_queue", lambda name="low", **kw: named[name]), \
            mock.patch.object(sync_lanes, "ASKED", high.name), \
            mock.patch.object(sync_lanes, "SCHEDULED", low.name):
        try:
            yield low, high
        finally:
            low.delete(delete_jobs=True)
            high.delete(delete_jobs=True)


class LaneTests(TestCase):
    def setUp(self):
        CALLS.clear()
        self.key = f"test-{uuid.uuid4().hex}"
        self.addCleanup(self._forget)

    def _forget(self):
        redis = django_rq.get_connection("default")
        for part in ("job", "failed", "again", "lock"):
            redis.delete(sync_lanes._name(self.key, part))

    def submit(self, *args, **kw):
        return sync_lanes.submit(self.key, job, *(args or ("works",)), timeout=60, **kw)

    def work(self, *queues):
        SimpleWorker(queues, connection=django_rq.get_connection("default")).work(burst=True)

    def test_one_waits_at_a_time(self):
        with lanes() as (low, high):
            self.assertEqual(self.submit(), "queued")
            self.assertEqual(self.submit(), "waiting")
            self.assertEqual((low.count, high.count), (1, 0))
            self.work(low)
            self.assertIsNone(sync_lanes.state(self.key))
            self.assertEqual(self.submit(), "queued")

    def test_a_person_goes_ahead_of_the_schedule(self):
        with lanes() as (low, high):
            for _n in range(26):
                low.enqueue(job, "other")
            self.submit("scheduled")
            self.assertEqual(self.submit("person", asked=True), "queued")
            self.assertEqual((low.count, high.count), (26, 1))
            # The schedule does not put one behind it.
            self.assertEqual(self.submit("scheduled"), "waiting")
            self.work(high)
            self.assertEqual(CALLS, ["person"])

    def test_another_follows_one_that_was_running(self):
        with lanes() as (_low, high):
            self.submit("asked", self.key, asked=True)
            self.work(high)
        self.assertEqual(CALLS, ["asked", "running", "asked"])

    def test_it_says_how_far_it_is(self):
        with lanes() as (low, _high):
            self.submit("far", self.key)
            self.assertEqual(sync_lanes.state(self.key)["state"], "waiting")
            self.work(low)
        self.assertEqual(CALLS[1], {"state": "running", "done": 1, "of": 2})

    def test_a_job_that_was_lost_does_not_block(self):
        with lanes() as (low, _high):
            self.submit()
            low.empty()
            self.assertIsNone(sync_lanes.state(self.key))
            self.assertEqual(self.submit(), "queued")

    def test_a_server_that_keeps_failing_rests(self):
        with lanes() as (low, _high):
            for kind, times in (("fails", 1), ("raises", 2), ("skips", 2), ("fails", 3)):
                self.submit(kind)
                self.work(low)
                got = sync_lanes.resting(self.key)
                self.assertEqual(got and got["times"], times if times > 1 else None, kind)
            wait = sync_lanes.resting(self.key)["until"] - timezone.now()
            self.assertAlmostEqual(wait.total_seconds(), 600, delta=20)
            self.assertIsNone(sync_lanes.resting(
                self.key, now=timezone.now() + timedelta(minutes=11)))
            self.submit("works")
            self.work(low)
            self.assertIsNone(sync_lanes.resting(self.key))

    def test_the_rest_has_an_end(self):
        for _ in range(40):
            sync_lanes.outcome(self.key, {"error": "x"})
        for longest in (timedelta(hours=1), timedelta(minutes=10)):
            wait = sync_lanes.resting(self.key, longest=longest)["until"] - timezone.now()
            self.assertAlmostEqual(wait.total_seconds(), longest.total_seconds(), delta=20)

    def test_without_redis_nothing_breaks(self):
        with mock.patch.object(django_rq, "get_connection", side_effect=OSError("down")):
            self.assertIsNone(sync_lanes.state(self.key))
            self.assertIsNone(sync_lanes.resting(self.key))
            sync_lanes.outcome(self.key, {"error": "x"})
