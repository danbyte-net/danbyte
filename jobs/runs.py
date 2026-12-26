"""Running, continuing and ending background runs.

How a run stays exact: work is done in short batches, and each batch is one
transaction that holds the run's row, does the work and moves ``done`` on. A
worker that is killed loses the open batch and nothing else, and whoever picks
the run up next starts at ``done``. Only the process named in ``holder`` may
commit a batch, so two workers can never both do the same rows.

A kind of work is a :class:`Handler`, registered with :func:`register`. It
never sees locks, workers or retries, and knows the person it acts for from
``request`` - rebuilt from the database for every batch, so rights taken away
during a run count at once.

Runs share the ordinary worker pool. A tenant has one run of a kind at a time
and the deployment :data:`MAX_RUNNING`; the rest wait their turn.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import threading
import time
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone

from . import run_files
from .models import BackgroundRun, RunIssue, RunOutbox

log = logging.getLogger("danbyte.runs")

#: Runs working at the same time in the deployment.
MAX_RUNNING = 2
#: A run whose worker said nothing for this long is picked up again. A worker
#: inside a batch holds the run's row, so it is never taken for dead.
STALE = timedelta(minutes=2)
#: How often a run is picked up again without getting any further.
MAX_CONTINUES = 3
#: After this long a run gives its worker back when other jobs are waiting,
#: and queues up behind them: an install with one worker keeps monitoring.
SLICE_SECONDS = 60
#: Files and failed rows are removed after this, the run itself later.
FILE_DAYS = 7
KEEP_DAYS = 90
JOB_TIMEOUT = 6 * 3600
#: How long an ``Idempotency-Key`` is remembered.
KEY_HOURS = 24
#: How long a batch waits for a lock a colleague's save holds. Below the
#: database's own deadlock check (1 s), so in a tangle the batch gives way
#: and not the person.
LOCK_WAIT_MS = 500
BUSY_RETRIES = 20
#: Units done one at a time after a crash, to stop exactly at the one that
#: caused it.
CAREFUL = 50

_ACTIVE = BackgroundRun.ACTIVE


class Stop(Exception):
    """The run cannot go on; the message is for the person who started it."""


class Later(Exception):
    """Something else has to finish first. Raised by :meth:`Handler.open`: the
    worker is given back, and the run waits until it is asked for again
    (:func:`nudge`, or the minute sweep)."""


class Busy(Exception):
    """A lock was not to be had in time; the batch is tried again."""


class QueueDown(Exception):
    """The job queue cannot be reached, so nothing was started."""


class KeyReused(Exception):
    """An ``Idempotency-Key`` that already started something else."""


class _Lost(Exception):
    """The run is no longer this worker's."""


class _Cancelled(Exception):
    pass


#: What ends or hands back a run on purpose: a handler that catches the rest
#: lets these go on.
MEANT = (Stop, Later, _Lost, _Cancelled)


class Handler:
    """What one kind of run does."""

    kind = ""
    #: What a unit of work is called in "Stopped at row 3,398".
    unit = "row"
    #: False: the work is made in one go by :meth:`whole` and starts over when
    #: its worker dies (a file is written whole or not at all).
    batched = True
    #: The work of :meth:`whole` is one long transaction, in which the run
    #: can't say that it is alive: a second connection does it.
    one_transaction = False

    def open(self, run, beat):
        """Load what the work needs, once per pickup. May set ``run.total``
        and ``run.params``; call ``beat()`` when it takes long. :class:`Later`
        gives the worker back."""
        return None

    def acting(self, run):
        """``(request, tenant)`` as whoever started it, with their rights of
        now, or :class:`Stop`."""
        return acting(run)

    def cause(self, run) -> str:
        """The reason written on every change-log entry the run makes."""
        return ""

    def step(self, run, opened, request, tenant, limit: int | None) -> bool:
        """Do one batch, starting after ``run.done``: move ``run.done`` and
        ``run.counts`` on, add a ``RunIssue`` per failed unit, and return
        whether it was the last. Runs in the transaction that saves the run.
        ``limit`` caps the units when set. May run again after a rollback, so
        what it learns belongs on ``run``. A step that writes nothing keeps
        that promise itself."""
        raise NotImplementedError

    def whole(self, run, opened, request, tenant, beat) -> None:
        """Do it all in one go. Call ``beat(done)`` often."""
        raise NotImplementedError

    def verdict(self, run) -> tuple[str, str]:
        """``(state, detail)`` of a run whose work is through."""
        return BackgroundRun.DONE, ""

    def ended(self, run) -> None:
        """The run is over, one way or another. In the transaction that says
        so."""

    def resuming(self, run) -> None:
        """Somebody starts a stopped run again. In the transaction that queues
        it; :class:`Stop` when it can't be."""

    def sweep(self) -> None:
        """Every minute: put right what a run left behind."""

    def issues_file(self, run):
        """``(file, extension)`` with the units that failed and why."""
        raise NotImplementedError

    def page(self, run) -> str:
        """Where the bell's message leads."""
        return f"/import/runs/{run.pk}"

    def notice(self, run) -> tuple[str, str]:
        """``(title, body)`` for the bell when the run ended by itself."""
        return run.title or run.kind, ""


HANDLERS: dict[str, Handler] = {}


def register(handler: Handler) -> None:
    HANDLERS[handler.kind] = handler


# ── acting for the person who started it ─────────────────────────────────────


def acting(run):
    """``(request, tenant)`` as the person who started ``run``, read from the
    database now. Raises :class:`Stop` when they may no longer act there."""
    from rest_framework.exceptions import PermissionDenied

    from api.object_report import job_request

    gone = "The person who started this no longer has access here."
    if run.user_id is None or not run.tenant.is_active:
        raise Stop(gone)
    hosts = [h for h in settings.ALLOWED_HOSTS if h and "*" not in h and not h.startswith(".")]
    try:
        request, tenant = job_request(
            run.user_id, str(run.tenant_id), run.token_id,
            hosts[0] if hosts else "localhost", True)
    except PermissionDenied:
        raise Stop("The API token that started this is no longer valid." if run.token_id
                   else gone) from None
    if request.auth is not None and request.auth.read_only:
        raise Stop("The API token that started this is now read-only.")
    if request.auth is not None and request.auth.mode != "full" and run.kind != "export":
        raise Stop("The API token that started this may only propose changes now.")
    return request, tenant


@contextlib.contextmanager
def _logged_as(run, user, handler):
    """Change-log entries name the person, how they started it, and why."""
    from audit.context import cause, clear_context, set_context
    from auth_api.people_scope import answering

    set_context(user, run.request_id, run.via)
    try:
        with cause(handler.cause(run)), answering(user, run.tenant):
            yield
    finally:
        clear_context()


# ── starting ─────────────────────────────────────────────────────────────────


def create(request, tenant, *, kind, title, object_type="", params=None, total=None,
           done=0, input_name="", chunks=None, content=None) -> BackgroundRun:
    """Keep the input, open the run and ask a worker for it. Nothing stays
    behind when the queue is down (:class:`QueueDown`).

    A request with an ``Idempotency-Key`` it already sent in the last
    :data:`KEY_HOURS` gets the run that one started; :class:`KeyReused` when
    it asks for something else now. ``content`` is what tells one call from
    another; without it, the parameters and the input do."""
    from audit.context import current_request_id, current_via

    if not queue_up():
        raise QueueDown
    token = getattr(request, "auth", None)
    run = BackgroundRun(
        tenant=tenant, user=request.user, user_name=request.user.get_username(),
        token_id=getattr(token, "pk", None),
        via=current_via() or ("api" if token is not None else "ui"),
        request_id=current_request_id() or uuid.uuid4().hex,
        kind=kind, title=title[:200], object_type=object_type, params=params or {},
        total=total, done=done, input_name=input_name[:255],
        idempotency_key=request.headers.get("Idempotency-Key", "").strip()[:200],
    )
    seen = hashlib.sha256(json.dumps(
        [kind, object_type, content if content is not None else run.params],
        sort_keys=True, default=str).encode())
    try:
        if chunks is not None:
            run_files.write(run_files.input_path(run), _hashed(
                chunks, seen if content is None else None))
        if run.idempotency_key:
            run.fingerprint = seen.hexdigest()
            earlier = _earlier(run)
            if earlier is not None:
                run_files.remove(run.pk)
                return earlier
        try:
            with transaction.atomic():
                run.save()
        except IntegrityError:
            # The same call twice at the same moment.
            earlier = _earlier(run)
            if earlier is None:
                raise
            run_files.remove(run.pk)
            return earlier
        if not nudge(run):
            raise QueueDown
    except BaseException:
        run_files.remove(run.pk)
        BackgroundRun.objects.filter(pk=run.pk, state=BackgroundRun.QUEUED).delete()
        raise
    return run


def _hashed(chunks, digest):
    for chunk in chunks:
        if digest is not None:
            digest.update(chunk)
        yield chunk


def _earlier(run) -> BackgroundRun | None:
    """The run this person already started with the same key."""
    mine = BackgroundRun.objects.filter(
        tenant_id=run.tenant_id, user_id=run.user_id, idempotency_key=run.idempotency_key)
    # An old key is free again.
    mine.filter(created_at__lt=timezone.now() - timedelta(hours=KEY_HOURS)).update(
        idempotency_key="")
    found = mine.first()
    if found is not None and found.fingerprint != run.fingerprint:
        raise KeyReused
    return found


def queue_up() -> bool:
    import django_rq

    try:
        return bool(django_rq.get_connection("low").ping())
    except Exception:  # noqa: BLE001 - down, refused, timed out: all the same here
        return False


def nudge(run) -> bool:
    """Ask a worker to look at ``run``, unless a job that will is waiting. A
    new run goes on ``default``: a person is waiting for it to start. One that
    was handed back or picked up goes on ``low``, so that a long run does not
    stay on the workers kept free for checks."""
    import django_rq
    from rq.exceptions import NoSuchJobError
    from rq.job import Job

    try:
        queue = django_rq.get_queue("low" if run.started_at else "default")
        if run.job_id:
            try:
                if Job.fetch(run.job_id, connection=queue.connection).get_status() == "queued":
                    return True
            except NoSuchJobError:
                pass
        # The id is on the run before a worker can see the job.
        job_id = uuid.uuid4().hex
        BackgroundRun.objects.filter(pk=run.pk).update(job_id=job_id)
        run.job_id = job_id
        queue.enqueue(
            work, str(run.pk), job_id=job_id, job_timeout=JOB_TIMEOUT, result_ttl=3600,
            description=f"{run.kind.replace('_', ' ').capitalize()}: {run.title}")
    except Exception:  # noqa: BLE001 - the sweep asks again within a minute
        log.warning("background run %s not queued", run.pk, exc_info=True)
        return False
    return True


def kick() -> int:
    """Ask for the waiting runs there is room for, oldest first."""
    running = list(BackgroundRun.objects.filter(state=BackgroundRun.RUNNING)
                   .values_list("tenant_id", "kind"))
    asked = 0
    for run in BackgroundRun.objects.filter(state=BackgroundRun.QUEUED).order_by("created_at"):
        if len(running) >= MAX_RUNNING:
            break
        if (run.tenant_id, run.kind) in running:
            continue
        running.append((run.tenant_id, run.kind))
        asked += nudge(run)
    return asked


# ── working ──────────────────────────────────────────────────────────────────

_CLAIM_LOCK = 0x44425231


def _claim(run_id, holder):
    """The run, now this worker's - or None: finished, held by a live worker,
    or no room for it yet."""
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [_CLAIM_LOCK])
        run = (BackgroundRun.objects.select_for_update(skip_locked=True, of=("self",))
               .filter(pk=run_id, state__in=_ACTIVE).first())
        if run is None:
            return None
        now = timezone.now()
        if run.state == BackgroundRun.QUEUED:
            running = BackgroundRun.objects.filter(state=BackgroundRun.RUNNING)
            if (running.count() >= MAX_RUNNING
                    or running.filter(tenant_id=run.tenant_id, kind=run.kind).exists()):
                return None
        elif run.holder is not None and run.heartbeat_at and run.heartbeat_at > now - STALE:
            return None
        run.state = BackgroundRun.RUNNING
        run.holder = holder
        run.heartbeat_at = now
        run.started_at = run.started_at or now
        run.attempts += 1
        run.save()
        return run


def _locked(run_id, holder):
    run = (BackgroundRun.objects.select_for_update(of=("self",)).select_related("tenant")
           .filter(pk=run_id, holder=holder, state=BackgroundRun.RUNNING).first())
    if run is None:
        raise _Lost
    if run.cancel_requested:
        raise _Cancelled
    return run


def work(run_id) -> str:
    """The queue job: take the run and work on it until it ends, is
    cancelled, or other jobs need the worker. Returns what became of it."""
    holder = uuid.uuid4()
    run = _claim(run_id, holder)
    if run is None:
        return "nothing to do"
    try:
        if run.attempts > 1 + MAX_CONTINUES:
            raise Stop(f"It broke off {MAX_CONTINUES + 1} times here. "
                       "The details are in the server log.")
        handler = HANDLERS.get(run.kind)
        if handler is None:
            raise Stop("This version of Danbyte does not know this kind of work.")
        opened = handler.open(run, _beater(run.pk, holder))
        if not BackgroundRun.objects.filter(pk=run.pk, holder=holder).update(
                total=run.total, params=run.params, heartbeat_at=timezone.now()):
            raise _Lost
        if handler.batched:
            if not _batches(run, holder, handler, opened):
                return "handed back"
        else:
            _whole(run, holder, handler, opened)
    except Later:
        BackgroundRun.objects.filter(pk=run_id, holder=holder).update(
            state=BackgroundRun.QUEUED, holder=None, attempts=0)
        return "waits"
    except _Lost:
        return "lost"
    except _Cancelled:
        _end(run_id, holder, BackgroundRun.CANCELLED)
        return "cancelled"
    except Stop as exc:
        _end(run_id, holder, BackgroundRun.FAILED, str(exc))
        return "stopped"
    except Exception:
        # Left as running with nobody holding it: the sweep picks it up, and
        # gives up after MAX_CONTINUES tries at the same place.
        log.exception("background run %s broke off", run_id)
        BackgroundRun.objects.filter(pk=run_id, holder=holder).update(
            holder=None, heartbeat_at=timezone.now())
        raise
    _end(run_id, holder, BackgroundRun.DONE)
    return "done"


def _batches(run, holder, handler, opened) -> bool:
    """Batch after batch; False when the worker was handed back halfway."""
    end = time.monotonic() + SLICE_SECONDS
    careful = CAREFUL if run.attempts > 1 else 0
    busy = 0
    while True:
        try:
            finished = _batch(run.pk, holder, handler, opened,
                              limit=1 if careful or busy else None, careful=bool(careful))
        except Busy:
            busy += 1
            if busy > BUSY_RETRIES:
                raise
            time.sleep(min(0.1 * busy, 2))
            continue
        busy = 0
        careful = max(0, careful - 1)
        if finished:
            return True
        if time.monotonic() > end and _others_waiting():
            BackgroundRun.objects.filter(pk=run.pk, holder=holder).update(holder=None)
            nudge(run)
            return False


def _batch(run_id, holder, handler, opened, *, limit, careful) -> bool:
    from auth_api import rbac

    try:
        with rbac.short_memo(), transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(f"SET LOCAL lock_timeout = {int(LOCK_WAIT_MS)}")
            run = _locked(run_id, holder)
            request, tenant = handler.acting(run)
            with _logged_as(run, request.user, handler):
                finished = handler.step(run, opened, request, tenant, limit)
            outbox = _write_down(run)
            run.heartbeat_at = timezone.now()
            if not careful:
                run.attempts = 0
            run.save(update_fields=[
                "done", "counts", "total", "params", "heartbeat_at", "attempts",
                "updated_at"])
    except DatabaseError as exc:
        if is_lock_conflict(exc):
            raise Busy from exc
        raise
    if outbox is not None:
        outbox.delete()  # queued by the commit
    return finished


def _write_down(run) -> RunOutbox | None:
    """Save the webhook calls this transaction will make, with its rows."""
    from integrations.webhooks import waiting

    calls = waiting()
    if not calls:
        return None
    # As JSON the way the queue would take them: ids and dates as text.
    return RunOutbox.objects.create(run=run, calls=json.loads(json.dumps(calls, default=str)))


def _beater(run_id, holder):
    """``beat(done=None)``: say the run is alive, about once a second at most;
    raises when it was cancelled or taken over."""
    last = 0.0

    def beat(done=None):
        nonlocal last
        if time.monotonic() - last < 1:
            return
        last = time.monotonic()
        fields = {"heartbeat_at": timezone.now()}
        if done is not None:
            fields["done"] = done
        mine = BackgroundRun.objects.filter(pk=run_id, holder=holder,
                                            state=BackgroundRun.RUNNING)
        if not mine.filter(cancel_requested=False).update(**fields):
            raise _Cancelled if mine.exists() else _Lost

    return beat


class _Pulse:
    """Keeps a run alive from a thread with its own connection, while the
    work sits in one transaction. ``beat(done)`` then only notes how far it is
    and raises once the thread has found the run cancelled or taken over."""

    SECONDS = 2

    def __init__(self, run_id, holder):
        self._beater = _beater(run_id, holder)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._done = None
        self._ended: Exception | None = None

    def __enter__(self):
        self._thread.start()
        return self._note

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()

    def _note(self, done=None):
        self._done = done
        if self._ended is not None:
            raise self._ended

    def _run(self):
        try:
            while not self._stop.wait(self.SECONDS):
                try:
                    self._beater(self._done)
                except (_Lost, _Cancelled) as exc:
                    self._ended = exc
                    return
                except DatabaseError:
                    log.warning("background run: a heartbeat failed", exc_info=True)
        finally:
            connection.close()


def _whole(run, holder, handler, opened) -> None:
    from auth_api import rbac

    pulse = _Pulse(run.pk, holder) if handler.one_transaction else contextlib.nullcontext(
        _beater(run.pk, holder))
    with pulse as beat, rbac.short_memo():
        request, tenant = handler.acting(run)
        with _logged_as(run, request.user, handler):
            handler.whole(run, opened, request, tenant, beat)
    # Through: a cancel that came in meanwhile is too late.
    if not BackgroundRun.objects.filter(
            pk=run.pk, holder=holder, state=BackgroundRun.RUNNING).update(
                done=run.done, counts=run.counts, total=run.total, output_name=run.output_name,
                output_size=run.output_size, heartbeat_at=timezone.now()):
        raise _Lost


def is_lock_conflict(exc: BaseException) -> bool:
    """Whether a database error means "someone else has it": a lock wait that
    ran out, a deadlock, a serialization failure."""
    cause = getattr(exc, "__cause__", None)
    code = getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)
    return code in ("55P03", "40P01", "40001")


def _others_waiting() -> bool:
    import django_rq

    try:
        return any(django_rq.get_queue(name).count for name in settings.RQ_QUEUES)
    except Exception:  # noqa: BLE001
        return False


# ── ending ───────────────────────────────────────────────────────────────────


def _close(run, state, detail="") -> None:
    """Write the end of a locked ``run``."""
    now = timezone.now()
    run.state = state
    run.detail = detail
    run.finished_at = now
    run.files_until = now + timedelta(days=FILE_DAYS)
    run.holder = None
    run.cancel_requested = False
    handler = HANDLERS.get(run.kind)
    if state != BackgroundRun.DONE and handler is not None and handler.one_transaction:
        run.done = 0  # it was all undone
    run.save()
    if handler is not None:
        handler.ended(run)


def _end(run_id, holder, state, detail="") -> None:
    from core.models import Notification

    with transaction.atomic():
        run = (BackgroundRun.objects.select_for_update(of=("self",))
               .select_related("user", "tenant")
               .filter(pk=run_id, holder=holder, state=BackgroundRun.RUNNING).first())
        if run is None:
            return
        handler = HANDLERS.get(run.kind)
        if state == BackgroundRun.DONE:
            state, detail = handler.verdict(run)
        _close(run, state, detail)
        outbox = _write_down(run)
        if state != BackgroundRun.CANCELLED and run.user is not None and handler is not None:
            title, body = handler.notice(run)
            Notification.push([run.user], kind="background_run", title=title, body=body,
                              url=handler.page(run), tenant=run.tenant)
    if outbox is not None:
        outbox.delete()
    kick()


def stopped_at(run) -> str:
    """ "Stopped at row 3,398" - the first unit that was not done. Empty when
    all of them were looked at: ``detail`` then says what came of it."""
    handler = HANDLERS.get(run.kind)
    if (run.total is not None and run.done >= run.total) or (
            handler is not None and handler.one_transaction):
        return ""
    unit = handler.unit if handler is not None else "row"
    return f"Stopped at {unit} {run.done + 1:,}"


def cancel(run_id) -> BackgroundRun | None:
    """Stop a run: at once when no worker has it, else after its batch."""
    with transaction.atomic():
        run = (BackgroundRun.objects.select_for_update(of=("self",))
               .filter(pk=run_id, state__in=_ACTIVE).first())
        if run is None:
            return None
        dead = run.holder is None or (
            run.heartbeat_at is not None and run.heartbeat_at < timezone.now() - STALE)
        if run.state == BackgroundRun.RUNNING and not dead:
            run.cancel_requested = True
            run.save(update_fields=["cancel_requested", "updated_at"])
            return run
        _close(run, BackgroundRun.CANCELLED)
    kick()
    return run


def starts_over(run) -> bool:
    """Whether continuing ``run`` begins at the beginning, because all of its
    work is one transaction."""
    handler = HANDLERS.get(run.kind)
    return handler is not None and handler.one_transaction


def can_continue(run) -> bool:
    return (run.state in (BackgroundRun.FAILED, BackgroundRun.CANCELLED)
            and run.total is not None and run.done < run.total
            and (run.files_until is None or run.files_until > timezone.now()))


def resume(run_id) -> BackgroundRun | None:
    """Queue a stopped or cancelled run again, from where it stopped.
    :class:`Stop` when what it is about says no."""
    if not queue_up():
        raise QueueDown
    with transaction.atomic():
        run = BackgroundRun.objects.select_for_update(of=("self",)).get(pk=run_id)
        if not can_continue(run):
            return None
        if handler := HANDLERS.get(run.kind):
            handler.resuming(run)
        run.state = BackgroundRun.QUEUED
        run.detail = ""
        run.attempts = 0
        run.finished_at = run.files_until = None
        run.job_id = ""
        run.save()
    nudge(run)
    return run


# ── the minute sweep ─────────────────────────────────────────────────────────


def sweep() -> dict:
    """Pick up runs whose worker died and start waiting ones there is room
    for. Run every minute (``core.schedule``); on the hour it also has a
    worker :func:`tidy`, which is where the files are: the scheduler's
    container does not see them."""
    now = timezone.now()
    picked = 0
    for run in BackgroundRun.objects.filter(
            state=BackgroundRun.RUNNING, heartbeat_at__lt=now - STALE):
        picked += nudge(run)
    for handler in HANDLERS.values():
        try:
            handler.sweep()
        except Exception:  # noqa: BLE001 - next minute
            log.exception("background runs: the sweep of %s failed", handler.kind)
    _send_left_behind(now)
    if now.minute == 0:
        _ask_tidy()
    return {"picked_up": picked, "started": kick()}


def _send_left_behind(now) -> None:
    """Queue the webhook calls of batches whose worker died before it could."""
    from integrations.webhooks import send_again

    if not RunOutbox.objects.filter(created_at__lt=now - STALE).exists() or not queue_up():
        return
    with transaction.atomic():
        for left in RunOutbox.objects.select_for_update(skip_locked=True).filter(
                created_at__lt=now - STALE):
            send_again(left.calls)
            left.delete()


def _ask_tidy() -> None:
    import django_rq

    try:
        django_rq.get_queue("low").enqueue(
            tidy, result_ttl=3600, description="Remove old import and export files")
    except Exception:  # noqa: BLE001 - next hour
        log.warning("background runs: clean-up not queued", exc_info=True)


def tidy() -> dict:
    """Remove expired files and failed rows, and old runs."""
    now = timezone.now()
    RunIssue.objects.filter(run__files_until__lt=now).delete()
    BackgroundRun.objects.exclude(state__in=_ACTIVE).filter(
        finished_at__lt=now - timedelta(days=KEEP_DAYS)).delete()
    on_disk = run_files.stored_ids()
    keep = set(BackgroundRun.objects.filter(pk__in=on_disk).exclude(
        files_until__lt=now).values_list("pk", flat=True))
    removed = 0
    for run_id in on_disk:
        # A young folder without a run may be an upload being saved.
        if run_id not in keep and run_files.older_than(run_id, 3600):
            run_files.remove(run_id)
            removed += 1
    return {"files_removed": removed}
