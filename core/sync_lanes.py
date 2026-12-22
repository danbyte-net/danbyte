"""Where a sync with another system waits, how often it is tried, and what it
is doing right now.

Scheduled syncs go on ``low``, with all the other machine work. One a person
asks for goes on ``high``, which nothing scheduled uses, and takes the place of
a scheduled one still waiting. Every sync has a **key** (``virt-<id>``), and
under one key there is only ever one waiting.

A server that keeps failing is asked less and less often. That is remembered
in Redis with the rest: losing it costs a few extra tries.
"""
from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

import django_rq
from django.conf import settings
from django.utils import timezone
from rq import Callback, get_current_job
from rq.exceptions import NoSuchJobError
from rq.job import Job

logger = logging.getLogger("danbyte.external_sync")

SCHEDULED, ASKED = "low", "high"

#: What :func:`submit` did, or found.
QUEUED, WAITING, RUNNING = "queued", "waiting", "running"

#: A running job signs in every half minute; silence longer than this means
#: that its worker is gone.
SILENT = timedelta(minutes=3)
REMEMBER = 7 * 86400
#: Failures in a row before the next scheduled try has to wait.
PATIENCE = 2
FIRST_REST = timedelta(minutes=5)
LONGEST_REST = timedelta(hours=1)


def _redis():
    return django_rq.get_connection("default")


def _name(key: str, part: str = "job") -> str:
    prefix = settings.CACHES["default"].get("KEY_PREFIX") or "danbyte"
    return f"{prefix}:sync:{key}:{part}"


# ─── What is under a key now ─────────────────────────────────────────────────


def _utc(at):
    return at.replace(tzinfo=UTC) if at is not None and at.tzinfo is None else at


def _current(key: str) -> tuple[Job, str] | tuple[None, str]:
    """The job of a key and ``waiting`` or ``running``; None when there is none."""
    try:
        job_id = _redis().get(_name(key))
        if not job_id:
            return None, ""
        job = Job.fetch(job_id.decode(), connection=_redis())
        for _try in range(2):
            status = str(getattr(job.get_status(), "value", job.get_status()))
            if status == "started":
                seen = _utc(job.last_heartbeat or job.started_at)
                alive = seen is None or timezone.now() - seen < SILENT
                return (job, RUNNING) if alive else (None, "")
            if status != "queued":
                return None, ""
            if job_id in _redis().lrange(f"rq:queue:{job.origin}", 0, -1):
                return job, WAITING
            job.refresh()  # a worker took it between the two looks
    except NoSuchJobError:
        pass
    except Exception:  # noqa: BLE001 - Redis down, or a job of another version
        logger.debug("could not look up the sync %s", key, exc_info=True)
    return None, ""


def state(key: str) -> dict | None:
    """``{"state", "done", "of"}`` of a sync that waits or runs, else None."""
    job, what = _current(key)
    if job is None:
        return None
    progress = (job.meta or {}).get("progress") or {}
    return {"state": what, "done": progress.get("done"), "of": progress.get("of")}


def progress(done: int, of: int) -> None:
    """Called inside a sync: how far it is."""
    job = get_current_job()
    if job is not None:
        job.meta["progress"] = {"done": done, "of": of}
        job.save_meta()


# ─── Queueing ────────────────────────────────────────────────────────────────


def put(key: str, func, *args, timeout: int, asked: bool = False, queue=None) -> None:
    """Queue a sync and remember it under its key."""
    queue = queue or django_rq.get_queue(ASKED if asked else SCHEDULED)
    job = queue.enqueue(
        func, *args, job_timeout=timeout, meta={"lane": key},
        on_success=Callback(finished), on_failure=Callback(broke))
    try:
        _redis().set(_name(key), str(job.id), ex=timeout + 86400)
    except Exception:  # noqa: BLE001 - it runs all the same
        logger.warning("could not remember the sync %s", key)


def submit(key: str, func, *args, timeout: int, asked: bool = False, again: bool = False,
           queue=None) -> str:
    """Queue a sync unless one waits or runs. ``queued``, ``waiting`` or
    ``running`` says which it was.

    One a person ``asked`` for replaces a scheduled one that still waits. With
    ``again``, one that is running is followed by another: it may have read
    what the person just changed before they did."""
    redis, mark = _redis(), _name(key, "lock")
    got = False
    for _try in range(20):
        try:
            got = bool(redis.set(mark, "1", nx=True, ex=5))
        except Exception:  # noqa: BLE001 - without Redis the enqueue says so
            break
        if got:
            break
        time.sleep(0.05)
    try:
        job, what = _current(key)
        if what == RUNNING:
            if again:
                redis.set(_name(key, "again"), "1", ex=timeout)
            return RUNNING
        if what == WAITING:
            if not asked or job.origin == ASKED:
                return WAITING
            job.delete()
        put(key, func, *args, timeout=timeout, asked=asked, queue=queue)
        return QUEUED
    finally:
        if got:
            redis.delete(mark)


# ─── The outcome ─────────────────────────────────────────────────────────────


def finished(job, connection, result, *args, **kwargs) -> None:
    """RQ callback: the job returned."""
    key = (job.meta or {}).get("lane")
    if key:
        outcome(key, result)
        _follow_up(key, job)


def broke(job, connection, *args, **kwargs) -> None:
    """RQ callback: the job raised, or ran out of time."""
    key = (job.meta or {}).get("lane")
    if key:
        outcome(key, {"error": "raised"})
        _follow_up(key, job)


def _follow_up(key: str, job) -> None:
    if _redis().delete(_name(key, "again")):
        put(key, job.func, *job.args, timeout=job.timeout, asked=True)


def outcome(key: str, result) -> None:
    """Count a failure, or forget the earlier ones. A sync that was skipped
    says nothing about the other side."""
    if isinstance(result, dict) and result.get("skipped"):
        return
    if not (isinstance(result, dict) and result.get("error")):
        return forget(key)
    try:
        name = _name(key, "failed")
        _redis().hincrby(name, "times", 1)
        _redis().hset(name, "at", str(timezone.now().timestamp()))
        _redis().expire(name, REMEMBER)
    except Exception:  # noqa: BLE001 - then it is simply tried again
        logger.debug("could not count a failure of %s", key, exc_info=True)


def forget(key: str) -> None:
    """The next scheduled try need not wait: it worked, or was changed."""
    try:
        _redis().delete(_name(key, "failed"))
    except Exception:  # noqa: BLE001
        logger.debug("could not forget the failures of %s", key, exc_info=True)


def resting(key: str, *, longest: timedelta = LONGEST_REST, now=None) -> dict | None:
    """``{"times", "until"}`` while scheduled tries wait after failures in a
    row, else None. The wait doubles from five minutes up to ``longest``."""
    try:
        found = _redis().hgetall(_name(key, "failed"))
        times, at = int(found.get(b"times") or 0), float(found.get(b"at") or 0)
    except Exception:  # noqa: BLE001
        return None
    if times < PATIENCE:
        return None
    wait = min(FIRST_REST * 2 ** min(times - PATIENCE, 20), longest)
    until = datetime.fromtimestamp(at, tz=UTC) + wait
    return {"times": times, "until": until} if until > (now or timezone.now()) else None
