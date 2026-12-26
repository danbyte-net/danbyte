"""The worker pool, with a part of it kept free (#578).

``RQ_WORKERS`` processes used to take every queue, so one long ``low`` queue -
1,000 follow-ups of an import - held them all while a person's job and the
monitoring checks on ``default`` waited. Now a quarter of the pool, at least one
of two, never takes the background queues. A pool of one has nothing to keep
free and takes everything, ``default`` first.

The rest still has to reach every queue. A discovery run may take hours, and on
a small pool it can hold every worker that takes ``low``; then one extra worker
serves ``low`` until it is empty or :data:`HELPER_JOBS` jobs are done.
"""
from __future__ import annotations

import time
from uuid import uuid4

from redis import ConnectionPool
from rq.queue import Queue
from rq.worker_pool import ForkProcess, WorkerData, WorkerPool

from core import scheduler_watch

#: Work nobody waits for at the screen, and work that may take hours.
BACKGROUND = ("low", "discovery")
HELPER_JOBS = 25
#: Seconds between looks at whether ``low`` still has a worker.
LOOK_EVERY = 5
#: How often the workers clear up after killed jobs, idle ones too. RQ's ten
#: minutes would keep a tenant's follow-ups waiting that long for a slot
#: (``jobs.followups``).
MAINTENANCE_SECONDS = 60

RESERVED, GENERAL, HELPER = "reserved", "general", "helper"


def reserved_share(workers: int) -> int:
    """How many of ``workers`` never take a background queue."""
    return 0 if workers < 2 else max(1, workers // 4)


def is_reserved(queue_names) -> bool:
    """Whether a worker with these queues is one of those."""
    return not set(queue_names) & set(BACKGROUND)


def run_worker(name, queue_names, connection_class, pool_class, pool_kwargs, *, worker_class,
               job_class, queue_class, serializer, exception_handlers, burst, max_jobs,
               logging_level):
    connection = connection_class(
        connection_pool=ConnectionPool(connection_class=pool_class, **pool_kwargs))
    worker = worker_class(
        [queue_class(q, connection=connection) for q in queue_names],
        name=name, connection=connection, serializer=serializer, job_class=job_class,
        queue_class=queue_class, exception_handlers=exception_handlers,
        maintenance_interval=MAINTENANCE_SECONDS,
        # An idle worker looks up 15 seconds before this runs out.
        worker_ttl=MAINTENANCE_SECONDS + 15)
    worker.work(burst=burst, with_scheduler=True, logging_level=logging_level,
                max_jobs=max_jobs)


class Pool(WorkerPool):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.roles: dict[str, str] = {}
        self._looked = 0.0
        self._watched = 0.0
        self.kept = [q for q in self._queue_names if q not in BACKGROUND]
        # Only for a pool that serves both kinds of queue.
        self.reserved = (reserved_share(self.num_workers)
                         if self.kept and len(self.kept) < len(self._queue_names) else 0)

    def queues_for(self, role: str) -> list[str]:
        return {RESERVED: self.kept, HELPER: ["low"]}.get(role, self._queue_names)

    def names(self, role: str) -> list[str]:
        return [n for n in self.worker_dict if self.roles.get(n) == role]

    def start_worker(self, count=None, burst=True, _sleep=0, logging_level="INFO", role=None):
        role = role or (RESERVED if len(self.names(RESERVED)) < self.reserved else GENERAL)
        name = uuid4().hex
        process = ForkProcess(
            target=run_worker,
            args=(name, self.queues_for(role), self._connection_class, self._pool_class,
                  self._pool_kwargs),
            kwargs={
                "worker_class": self.worker_class, "job_class": self.job_class,
                "queue_class": self.queue_class, "serializer": self.serializer,
                "exception_handlers": self.exception_handlers, "logging_level": logging_level,
                "burst": burst or role == HELPER,
                "max_jobs": HELPER_JOBS if role == HELPER else None,
            },
            name=f"Worker {name} ({role}, WorkerPool {self.name})",
        )
        process.start()
        self.roles[name] = role
        self.worker_dict[name] = WorkerData(name=name, pid=process.pid, process=process)

    def handle_dead_worker(self, worker_data):
        super().handle_dead_worker(worker_data)
        self.roles.pop(worker_data.name, None)

    def check_workers(self, respawn: bool = True) -> None:
        self.reap_workers()
        if not respawn or self.status == self.Status.STOPPED:
            return
        for _ in range(self.num_workers - len(self.worker_dict) + len(self.names(HELPER))):
            self.start_worker(burst=self._burst, _sleep=self._sleep)
        if time.monotonic() - self._looked >= LOOK_EVERY:
            self._looked = time.monotonic()
            try:
                if self.low_is_stranded():
                    self.start_worker(role=HELPER)
            except Exception:  # noqa: BLE001 - Redis away: look again in a moment
                self.log.warning("Could not look at the queues", exc_info=True)
        if time.monotonic() - self._watched >= scheduler_watch.LOOK_EVERY:
            self._watched = time.monotonic()
            scheduler_watch.look()

    def low_is_stranded(self) -> bool:
        """Jobs on ``low`` and every worker that takes them inside a
        ``discovery`` run."""
        general = self.names(GENERAL)
        if (not self.reserved or "discovery" not in self._queue_names or not general
                or "low" not in self._queue_names or self.names(HELPER)
                or not Queue("low", connection=self.connection).count):
            return False
        prefix = self.worker_class.redis_worker_namespace_prefix
        for name in general:
            worker = self.worker_class.find_by_key(prefix + name, connection=self.connection)
            job = worker and worker.get_current_job()
            if not job or job.origin != "discovery":
                return False
        return True
