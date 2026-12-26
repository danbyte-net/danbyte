"""The reserved part of the worker pool and the ceiling on follow-ups (#578)."""
from __future__ import annotations

import sys
import time
from unittest import mock

import django_rq
from django.core.management import get_commands, load_command_class
from django.test import SimpleTestCase, TestCase
from rq import Queue, SimpleWorker
from rq.job import Job

from jobs import followups, pool, rq_introspect


def nothing():
    return None


class FakeProcess:
    def __init__(self, *, target, args, kwargs, name):
        self.queues, self.kwargs, self.alive = args[1], kwargs, True
        self.pid = id(self)

    def start(self):
        pass

    def join(self, _timeout):
        pass

    def is_alive(self):
        return self.alive


def make_pool(workers, queues=("default", "high", "low", "discovery")):
    p = pool.Pool(list(queues), connection=django_rq.get_connection("default"),
                  num_workers=workers)
    p.status = p.Status.STARTED
    return p


class PoolTests(SimpleTestCase):
    def setUp(self):
        patch = mock.patch.object(pool, "ForkProcess", FakeProcess)
        patch.start()
        self.addCleanup(patch.stop)

    def queues(self, p):
        return sorted(",".join(w.process.queues) for w in p.worker_dict.values())

    def test_share(self):
        self.assertEqual([pool.reserved_share(n) for n in (1, 2, 3, 4, 7, 8, 12, 64)],
                         [0, 1, 1, 1, 1, 2, 3, 16])

    def test_every_queue_is_served_whatever_the_size(self):
        for n in range(1, 13):
            p = make_pool(n)
            p.start_workers()
            sets = [set(w.process.queues) for w in p.worker_dict.values()]
            self.assertEqual(len(sets), n)
            self.assertIn({"default", "high", "low", "discovery"}, sets)
            self.assertEqual(sum(pool.is_reserved(s) for s in sets), pool.reserved_share(n))

    def test_a_pool_for_one_kind_of_queue_reserves_nothing(self):
        for queues in (("low",), ("default", "high")):
            p = make_pool(4, queues)
            p.start_workers()
            self.assertEqual(self.queues(p), [",".join(queues)] * 4)

    def test_a_dead_worker_is_replaced_by_one_of_its_kind(self):
        p = make_pool(8)
        p.start_workers(burst=False)
        before = self.queues(p)
        with mock.patch.object(p, "low_is_stranded", return_value=False):
            for role in (pool.RESERVED, pool.GENERAL):
                p.worker_dict[p.names(role)[0]].process.alive = False
                p.check_workers()
                self.assertEqual(self.queues(p), before)

    def test_low_gets_a_helper_while_discovery_holds_the_rest(self):
        p = make_pool(2)
        p.start_workers(burst=False)
        with mock.patch.object(p, "low_is_stranded", return_value=True):
            p.check_workers()
        [helper] = p.names(pool.HELPER)
        process = p.worker_dict[helper].process
        self.assertEqual((process.queues, process.kwargs["burst"]), (["low"], True))
        # It is on top of the pool, and not replaced when it is done.
        self.assertEqual(len(p.worker_dict), 3)
        process.alive = False
        p.check_workers()
        self.assertEqual((len(p.worker_dict), p.names(pool.HELPER)), (2, []))

    def test_stranded_only_when_every_general_worker_is_in_discovery(self):
        p = make_pool(2)
        p.start_workers(burst=False)
        [general] = p.names(pool.GENERAL)
        conn = p.connection
        worker = SimpleWorker([Queue(q, connection=conn) for q in ("low", "discovery")],
                              connection=conn, name=general)
        worker.register_birth()
        self.addCleanup(worker.register_death)
        waiting = Queue("low", connection=conn, is_async=True).enqueue(nothing)
        self.addCleanup(waiting.delete)
        self.assertFalse(p.low_is_stranded())
        for origin, stranded in (("discovery", True), ("low", False)):
            run = Job.create(nothing, connection=conn, origin=origin)
            run.save()
            execution = worker.prepare_execution(run)
            self.assertIs(p.low_is_stranded(), stranded)
            with conn.pipeline() as pipe:
                worker.cleanup_execution(run, pipe, execution)
                pipe.execute()
            run.delete()

    def test_the_command_is_ours(self):
        app = get_commands()["rqworker-pool"]
        self.assertEqual(app, "jobs")
        command = load_command_class(app, "rqworker-pool")
        with mock.patch.object(pool.Pool, "start", autospec=True) as start, \
                mock.patch.object(sys.modules[command.__module__], "reset_db_connections"):
            command.run_from_argv(["manage.py", "rqworker-pool", "default", "high", "low",
                                   "discovery", "--num-workers", "8"])
        built = start.call_args.args[0]
        self.assertEqual((built.num_workers, built.reserved), (8, 2))


class FollowupTests(TestCase):
    """Against the test database of Redis, with a kind of their own."""

    KIND = "test-followup"

    def setUp(self):
        self.conn = django_rq.get_connection("low")
        # Not the shared `low`: a test may not take somebody's jobs.
        self.queue = Queue("test-followups", connection=self.conn, is_async=True)
        self.clear()
        self.addCleanup(self.clear)
        for patch in (mock.patch("django_rq.get_queue", return_value=self.queue),
                      mock.patch.object(followups, "_general_workers", return_value=6)):
            patch.start()
            self.addCleanup(patch.stop)

    def clear(self):
        from rq.rate_limit import RateLimitRegistry

        for registry in RateLimitRegistry.all(self.conn):
            if registry.key.startswith(self.KIND):
                for i in registry.get_allowed_job_ids() + registry.get_rate_limited_job_ids():
                    self.conn.delete(Job.key_for(i))
                self.conn.delete(registry.allowed_key, registry.rate_limited_key,
                                 registry.config_key)
                self.conn.srem(registry.rl_keys_key, registry.key)
        self.queue.delete(delete_jobs=True)

    def ask(self, n, tenant="a", **kw):
        return [followups.enqueue(nothing, kind=self.KIND, tenant_id=tenant, **kw)
                for _ in range(n)]

    def test_ceiling(self):
        for workers, want in ((0, 1), (1, 1), (3, 1), (6, 2), (9, 3)):
            with mock.patch.object(followups, "_general_workers", return_value=workers):
                self.assertEqual(followups.ceiling(self.conn), want)

    def test_one_tenant_does_not_fill_the_queue_and_none_is_lost(self):
        jobs = self.ask(20)
        self.assertEqual(self.queue.count, 2)
        [other] = self.ask(1, tenant="b")
        # The other tenant's job is third, not twenty-first.
        self.assertEqual(self.queue.get_job_ids()[2], other.id)
        SimpleWorker([self.queue], connection=self.conn).work(burst=True)
        self.assertEqual({j.get_status(refresh=True).value for j in [*jobs, other]},
                         {"finished"})

    def test_own_limit(self):
        self.ask(3, limit=1)
        self.assertEqual(self.queue.count, 1)

    def test_a_job_lost_between_queue_and_worker_is_put_back(self):
        jobs = self.ask(3, limit=1)
        self.conn.lpop(self.queue.key)  # taken by a worker that died
        with mock.patch.object(followups, "RECHECK_SECONDS", 0):
            self.assertEqual(followups.repair(), 0)  # too young to tell
            with mock.patch.object(followups, "LOST_SECONDS", -1):
                followups.repair()
        self.assertEqual(self.queue.get_job_ids(), [jobs[0].id])
        SimpleWorker([self.queue], connection=self.conn).work(burst=True)
        self.assertEqual({j.get_status(refresh=True).value for j in jobs}, {"finished"})

    def test_the_jobs_page_counts_those_held_back(self):
        self.ask(5, limit=1)
        with mock.patch.object(followups, "QUEUE", self.queue.name):
            self.assertGreaterEqual(rq_introspect._state_count(self.queue, "rate_limited"), 4)
            self.assertGreaterEqual(len(rq_introspect._state_ids(self.queue, "rate_limited")), 4)


class WorkerListTests(SimpleTestCase):
    def test_reserved_is_told(self):
        conn = django_rq.get_connection("default")
        made = [SimpleWorker([Queue(q, connection=conn) for q in queues], connection=conn,
                             name=f"test-{i}-{time.time()}")
                for i, queues in enumerate((["default", "high"], ["default", "low"]))]
        for w in made:
            w.register_birth()
            self.addCleanup(w.register_death)
        told = {w["name"]: w["reserved"] for w in rq_introspect.list_workers()}
        self.assertEqual([told[w.name] for w in made], [True, False])
