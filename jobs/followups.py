"""Follow-up jobs: the webhook calls, pipeline steps, vulnerability checks and
the like that a change queues for later (#578).

One import can queue thousands of them. So that they never hold every worker,
at most :func:`ceiling` jobs of a kind are let through per tenant at a time;
the rest wait beside the queue (RQ's ``rate_limited`` state) and other jobs
pass them. The order within a kind stays.

RQ keeps the count. A slot whose job was killed comes back when RQ notices the
job is gone; :func:`repair` covers the one case RQ does not, a job taken off
the queue by a worker that died before it started it.
"""
from __future__ import annotations

import logging
import time

log = logging.getLogger("danbyte.jobs")

QUEUE = "low"
#: One kind of one tenant may hold this part of the workers that take ``low``.
SHARE = 3
#: How long the number of workers is remembered.
_COUNT_SECONDS = 30
#: A job marked queued for this long and on no queue was lost.
LOST_SECONDS = 120
RECHECK_SECONDS = 2

_seen: tuple[float, int] | None = None


def _general_workers(connection) -> int:
    """The workers that take ``low``, on every host."""
    global _seen
    now = time.monotonic()
    if _seen is None or now - _seen[0] > _COUNT_SECONDS:
        from rq.worker_registration import WORKERS_BY_QUEUE_KEY

        _seen = (now, connection.scard(WORKERS_BY_QUEUE_KEY % QUEUE))
    return _seen[1]


def ceiling(connection) -> int:
    """How many jobs of one kind a tenant may have at work: a third of the
    workers that take ``low``, at least one."""
    return max(1, _general_workers(connection) // SHARE)


def enqueue(func, *args, kind: str, tenant_id, limit: int | None = None, **options):
    """Queue ``func(*args)`` on ``low`` as a follow-up of ``kind`` for the
    tenant. ``limit``: a ceiling of its own (1 for work that takes turns
    anyway). Raises when the queue cannot be reached, like RQ does."""
    import django_rq

    queue = django_rq.get_queue(QUEUE)
    limited = _rate_limit(queue, f"{kind}:{tenant_id}", limit)
    if limited is not None:
        options["rate_limit"] = limited
    return queue.enqueue(func, *args, **options)


def _rate_limit(queue, key, limit):
    if getattr(queue, "is_async", None) is not True:
        return None  # RQ refuses a ceiling on a queue that runs at once
    try:
        from rq.rate_limit import RateLimit
    except ImportError:  # an RQ from before it had this: no ceiling
        return None
    return RateLimit(key, limit or ceiling(queue.connection))


def repair() -> int:
    """Put jobs back that hold a slot, are marked queued and are on no queue.
    Run every minute with the background runs."""
    import django_rq
    from rq.job import Job, JobStatus
    from rq.queue import Queue
    from rq.utils import now

    try:
        from rq.rate_limit import RateLimitRegistry
    except ImportError:
        return 0
    connection = django_rq.get_connection(QUEUE)

    def lost(ids):
        for job in Job.fetch_many(ids, connection=connection):
            if job is None or job.get_status(refresh=False) != JobStatus.QUEUED:
                continue
            if job.enqueued_at and (now() - job.enqueued_at).total_seconds() < LOST_SECONDS:
                continue
            if connection.lpos(Queue(job.origin, connection=connection).key, job.id) is None:
                yield job

    suspects = [job.id for registry in RateLimitRegistry.all(connection)
                for job in lost(registry.get_allowed_job_ids())]
    if not suspects:
        return 0
    # A worker may have taken one just now and not marked it started yet.
    time.sleep(RECHECK_SECONDS)
    put_back = 0
    for job in lost(suspects):
        Queue(job.origin, connection=connection).push_job_id(job.id)
        put_back += 1
    if put_back:
        log.warning("put %d lost follow-up jobs back on the queue", put_back)
    return put_back
