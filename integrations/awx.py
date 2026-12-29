"""How a job in AWX ended.

``dispatch._awx_provider`` starts a job; this module reads what became of it.
The scheduler runs :func:`ask_due` each minute (the ``deploy_results``
command). A run whose launch got no answer is ``unknown``: the job may be
running, so it is never sent again. It is looked up by the ``run_id`` that
went along in the variables; when that finds nothing, a person decides.

No text here is that of an exception: one can hold the header with the token.
"""
from __future__ import annotations

import json
import logging
import ssl
import time
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import requests
from django.utils import timezone
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from core.ssrf import SSRFError, safe_get

logger = logging.getLogger("danbyte.deploy")

TIMEOUT = 10
#: Still marked queued this long after it was sent: the worker is gone.
LAUNCH_LOST = timedelta(minutes=5)
#: AWX is asked every so often, by the age of the run, and not after the last.
PAUSES = (
    (timedelta(hours=1), timedelta(minutes=1)),
    (timedelta(days=1), timedelta(minutes=5)),
    (timedelta(days=7), timedelta(minutes=30)),
)
ASK_FOR = PAUSES[-1][0]
#: Runs and seconds in one round of the scheduler.
ROUND_RUNS = 200
ROUND_SECONDS = 45
#: How many of the newest jobs of a template are searched for a lost one.
FIND_PAGES = 4
FIND_PAGE_SIZE = 50

#: The states in which AWX can still change a run.
ASKED = ("launched", "running", "unknown")
#: AWX's words. The others (new, pending, waiting) are a job that waits.
RUNNING = "running"
WAITING = ("new", "pending", "waiting")
ENDED = {
    "successful": ("succeeded", "succeeded"),
    "failed": ("failed", "failed"),
    "error": ("failed", "ended with an error"),
    "canceled": ("cancelled", "was cancelled"),
}


class NoAnswer(Exception):
    """AWX didn't say how the job is. The message can be shown."""


class NoSuchJob(Exception):
    pass


# ── addresses and texts ──────────────────────────────────────────────────────


def clean_url(url: str) -> str:
    """``url`` without a login, a query or a slash at the end."""
    p = urlsplit(url or "")
    return urlunsplit((p.scheme, p.netloc.rpartition("@")[2], p.path.rstrip("/"), "", ""))


def headers(target) -> dict:
    return {"Authorization": f"Bearer {(target.token or '').strip()}"}


def job_url(run) -> str:
    """The job's page in AWX, or ''."""
    if not run.job_id or not run.sent_to.startswith(("http://", "https://")):
        return ""
    kind = "workflow" if run.job_type == "workflow_job" else "playbook"
    return f"{run.sent_to}/#/jobs/{kind}/{run.job_id}"


def _causes(exc):
    """``exc`` and what ``requests`` and ``urllib3`` wrapped in it."""
    for _ in range(5):
        yield exc
        inner = getattr(exc, "reason", None)
        if not isinstance(inner, BaseException):
            inner = exc.args[0] if exc.args else None
        if not isinstance(inner, BaseException):
            return
        exc = inner


def never_sent(exc: BaseException) -> bool:
    """Whether the request certainly didn't reach AWX."""
    return any(
        isinstance(e, (
            SSRFError, requests.ConnectTimeout, requests.exceptions.InvalidHeader,
            requests.exceptions.InvalidURL, UnicodeEncodeError, NewConnectionError,
            ConnectTimeoutError, ssl.SSLCertVerificationError,
        ))
        for e in _causes(exc)
    )


def why(exc: BaseException) -> str:
    """What went wrong between Danbyte and AWX, in our own words."""
    causes = list(_causes(exc))

    def has(*types):
        return any(isinstance(e, types) for e in causes)

    if isinstance(exc, SSRFError):
        return str(exc)
    if has(requests.exceptions.InvalidHeader, UnicodeEncodeError):
        return "The token of the target has characters that can't be sent."
    if has(ssl.SSLCertVerificationError):
        return "The certificate of AWX is not trusted."
    if has(NewConnectionError, ConnectTimeoutError, requests.ConnectTimeout):
        return "Could not connect to AWX."
    if has(requests.Timeout):
        return "AWX did not answer in time."
    return "The connection to AWX broke."


def _texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _texts(v)
    elif isinstance(value, list):
        for v in value:
            yield from _texts(v)


def mask(text: str, target) -> str:
    """``text`` without the token and the values of the target's extra vars."""
    secrets = {(target.token or "").strip(), *_texts(target.extra_vars or {})}
    for secret in sorted((s for s in secrets if len(s) > 3), key=len, reverse=True):
        text = text.replace(secret, "***")
    return text


def said(resp, target) -> str:
    """The reason in a refusal from AWX, or '' when it isn't JSON."""
    try:
        data = resp.json()
    except ValueError:
        return ""
    if isinstance(data, dict):
        data = data.get("detail") or "; ".join(
            f"{k}: {v if isinstance(v, str) else json.dumps(v)}" for k, v in data.items())
    return mask(str(data), target)[:300]


# ── asking ───────────────────────────────────────────────────────────────────


def next_ask(run, now):
    """When to ask again, or None when it has been long enough."""
    age = now - (run.sent_at or run.created_at)
    return next((now + pause for upto, pause in PAUSES if age < upto), None)


def _get(target, path, params=None):
    try:
        resp = safe_get(f"{target.base_url.rstrip('/')}/api/v2/{path}", params=params,
                        headers=headers(target), timeout=TIMEOUT, verify=target.ssl_verify)
    except Exception as exc:  # noqa: BLE001
        logger.info("AWX result of %s: %s", target.name, type(exc).__name__)
        raise NoAnswer(why(exc)) from None
    if resp.status_code == 404:
        raise NoSuchJob
    if resp.status_code != 200:
        raise NoAnswer(f"AWX returned {resp.status_code}.")
    try:
        data = resp.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise NoAnswer("The answer is not from the AWX API.")
    return data


def _run_id(job) -> str:
    """The ``run_id`` in the variables of a job, or ''."""
    given = job.get("extra_vars")
    if isinstance(given, str):
        try:
            given = json.loads(given)
        except ValueError:
            return ""
    return str(given.get("run_id") or "") if isinstance(given, dict) else ""


def find_job(run):
    """The job that was started for ``run``, from the newest of its template.
    None when it isn't there or it isn't certain which one it is."""
    target, found = run.target, []
    for page in range(1, FIND_PAGES + 1):
        data = _get(target, "jobs/", {
            "job_template": target.job_template_id, "order_by": "-id",
            "page_size": FIND_PAGE_SIZE, "page": page,
        })
        rows = data.get("results")
        if not isinstance(rows, list):
            raise NoAnswer("The answer is not from the AWX API.")
        # A relaunch in AWX, and each slice, has the same variables.
        found += [
            j for j in rows
            if isinstance(j, dict) and _run_id(j) == str(run.pk)
            and j.get("launch_type") != "relaunch"
        ]
        if not data.get("next"):
            break
    if len(found) != 1 or (found[0].get("job_slice_count") or 1) > 1 or not found[0].get("id"):
        return None
    return found[0]


def _set(run, **fields) -> bool:
    """Change the run unless it got its outcome meanwhile."""
    from .models import DeployRun

    return bool(DeployRun.objects.filter(pk=run.pk, status__in=ASKED).update(**fields))


def _unknown(run, detail, now, *, again) -> None:
    _set(run, status="unknown", detail=detail, finished_at=None,
         next_ask_at=next_ask(run, now) if again else None)


def _take(run, job, now) -> None:
    """Write down what AWX says of the run's job."""
    from .models import DeployRun
    from .pipelines import on_step_final

    number, word = str(job.get("id"))[:32], str(job.get("status") or "")[:32]
    fields = {"asked_at": now, "last_answer": word, "next_ask_at": next_ask(run, now)}
    if not run.job_id:
        fields.update(job_id=number, job_type="job")
    ended = ENDED.get(word)
    if ended:
        status, words = ended
        how = ""
        if job.get("job_type") == "check":
            how = " in check mode"
        elif run.event == "drift" and job.get("job_type"):
            how = " as a normal run, not in check mode"
        detail = f"AWX job {number} {words}{how}."
        reason = str(job.get("job_explanation") or "").strip()
        if reason:
            detail += f"\n{mask(reason, run.target)[:1000]}"
        fields.update(status=status, detail=detail, finished_at=now, next_ask_at=None)
    elif word == RUNNING or word in WAITING:
        fields["status"] = "running" if word == RUNNING else "launched"
        if run.status == "unknown":
            fields["detail"] = f"AWX job {number} was found."
            if run.result_deadline:
                # The time for the result begins when there is one to wait for.
                wait = run.result_deadline - run.created_at
                fields["result_deadline"] = max(run.result_deadline, now + wait)
    if _set(run, **fields) and (ended or run.status == "unknown"):
        on_step_final(DeployRun.objects.filter(pk=run.pk).values_list("pk", flat=True))


def ask(run, now=None) -> bool:
    """Ask AWX about one run. Returns whether AWX answered."""
    now = now or timezone.now()
    target = run.target
    if target is None or target.kind != "awx" or clean_url(target.base_url) != run.sent_to:
        _unknown(run, "The target was changed or deleted, so AWX can't be asked how the "
                      "job ended.", now, again=False)
        return True
    if next_ask(run, now) is None:
        _unknown(run, f"AWX didn't say within {ASK_FOR.days} days how the job ended.", now,
                 again=False)
        return True
    try:
        job = _get(target, f"{run.job_type or 'job'}s/{run.job_id}/") if run.job_id \
            else find_job(run)
    except NoAnswer as exc:
        _set(run, asked_at=now, last_answer=str(exc)[:300], next_ask_at=next_ask(run, now))
        return False
    except NoSuchJob:
        _set(run, asked_at=now, last_answer="Not found")
        _unknown(run, f"AWX doesn't have job {run.job_id} any more." if run.job_id
                 else "AWX doesn't have this job template any more.", now, again=True)
        return True
    if job is None:
        _set(run, asked_at=now, last_answer="No job found for this run",
             next_ask_at=next_ask(run, now))
        return True
    if run.job_id and _run_id(job) not in ("", str(run.pk)):
        _set(run, asked_at=now)
        _unknown(run, f"Job {run.job_id} in AWX belongs to something else.", now, again=False)
        return True
    _take(run, job, now)
    return True


def ask_due(now=None) -> dict:
    """One round: each run that is due, the longest due first."""
    from .models import DeployRun

    now = now or timezone.now()
    lost = DeployRun.objects.filter(status="queued", sent_at__lt=now - LAUNCH_LOST).update(
        status="unknown", next_ask_at=now,
        detail="Danbyte stopped while it started the job. The job may be running in AWX.",
    )
    due = DeployRun.objects.filter(
        next_ask_at__lte=now, status__in=ASKED, tenant__is_active=True)
    until, silent, asked = time.monotonic() + ROUND_SECONDS, set(), 0
    for run in due.select_related("target").order_by("next_ask_at")[:ROUND_RUNS]:
        if time.monotonic() > until:
            break
        if run.target_id in silent and next_ask(run, now) is not None:
            continue
        asked += 1
        try:
            answered = ask(run, now)
        except Exception:  # noqa: BLE001 - the others still get their turn
            logger.exception("AWX result of deploy run %s", run.pk)
            _set(run, next_ask_at=next_ask(run, now))
            continue
        if not answered:
            # Its other runs wait too, behind those of other targets.
            silent.add(run.target_id)
            due.filter(target_id=run.target_id).update(next_ask_at=now + PAUSES[0][1])
    return {"asked": asked, "lost": lost}
