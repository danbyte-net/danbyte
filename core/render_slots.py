"""How many slow renders one person, and one tenant, may have in progress in web
requests (#608).

A template or a PDF somebody makes may take its whole time limit, and as many of
them at once as there are web workers would leave nobody a worker. So the
functions that render ask :func:`take` first. The first in a request takes a
slot, the request keeps it until it is answered, and one that finds none free is
answered 429 with ``Retry-After``, which the web app waits out by itself.

A slot is a lock on one byte of a file, which the system gives back the moment
the process that holds it is gone, killed or not. No Redis is involved, and none
has to be up. It counts on one machine, which is where the workers are that it
keeps free.

Outside a web request, in a job or a command, nothing is counted.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import logging
import os
import stat
import struct
import sys
import tempfile
from contextvars import ContextVar
from pathlib import Path

from rest_framework import status
from rest_framework.exceptions import APIException

log = logging.getLogger(__name__)

#: A lock that belongs to the open file and not to the process. Python knows the
#: name only where it was built against a C library that does; the number is
#: Linux's.
_SETLK = getattr(fcntl, "F_OFD_SETLK", 37 if sys.platform == "linux" else None)

RETRY_AFTER = 2
CODE = "render_busy"
MESSAGE = ("You already have this many documents being made. Wait for one to finish, "
           "then try again.")
TENANT_MESSAGE = ("Your tenant already has this many documents being made. Wait for one to "
                  "finish, then try again.")
ALL_MESSAGE = ("Danbyte is making as many documents as it can right now. Try again in a "
               "moment.")
#: The bytes of the file each key has for itself: the most it can count.
SPAN = 1024


class Busy(APIException):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_code = CODE

    def __init__(self, message: str):
        super().__init__({"detail": message, "code": CODE})
        self.wait = RETRY_AFTER


class _Request:
    """What one web request holds."""

    def __init__(self, request):
        self.request, self.held, self.refused = request, None, ""


_current: ContextVar[_Request | None] = ContextVar("render_request", default=None)


@contextlib.contextmanager
def counting(request):
    """For the middleware: renders inside count for ``request``. One made inside
    another, by a script or the assistant, is part of the outer one."""
    if _current.get() is not None:
        yield _current.get()
        return
    state = _Request(request)
    token = _current.set(state)
    try:
        yield state
    finally:
        _current.reset(token)
        if state.held:
            for fd in state.held:
                os.close(fd)


def take() -> None:
    """Called by what renders. Raises :class:`Busy` when the person or the
    tenant has as many in progress as they may."""
    state = _current.get()
    if state is None or state.held is not None:
        return
    if state.refused:
        raise Busy(state.refused)
    each, together = limits()
    who, tenant = _who(state.request)
    held: list[int] = []
    for key, most, message in ((who, each, MESSAGE), (tenant, together, TENANT_MESSAGE),
                               ("everybody", in_all(), ALL_MESSAGE)):
        if key is None or most is None:
            continue
        try:
            fd = _lock(key, most)
        except OSError:
            # No place for the file: said in the log, and no reason to refuse.
            log.exception("render slots can't be counted")
            continue
        if fd is None:
            for other in held:
                os.close(other)
            state.refused = message
            raise Busy(message)
        held.append(fd)
    state.held = held


def in_all() -> int | None:
    """The most in the whole install: one fewer than there are web workers, so
    that one is left whoever asks (``WEB_CONCURRENCY``, which
    deploy/gunicorn.conf.py passes on). None where nobody says how many there
    are, as in development."""
    try:
        return min(max(1, int(os.environ.get("WEB_CONCURRENCY") or "") - 1), SPAN)
    except ValueError:
        return None


def limits() -> tuple[int, int]:
    """``(per person, per tenant)``: as set, and never more than in all."""
    from django.conf import settings

    each, together = settings.RENDER_CONCURRENCY, settings.RENDER_TENANT_CONCURRENCY
    together = min(together, in_all() or together)
    return min(each, together), together


def _who(request) -> tuple[str | None, str | None]:
    from api.views import _get_active_tenant

    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None, None
    tenant = _get_active_tenant(request)
    return f"person:{user.pk}", f"tenant:{tenant.pk}" if tenant else None


def _lock(key: str, most: int) -> int | None:
    """A file descriptor that holds one of ``key``'s slots, or None. Closing it,
    or the end of the process, lets go."""
    if _SETLK is None:
        raise OSError("this system has no locks that belong to an open file")
    fd = os.open(_file(), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    # Every key has a stretch of its own in a file that stays empty.
    start = int.from_bytes(hashlib.blake2b(key.encode(), digest_size=6).digest()) * SPAN
    for n in range(min(most, SPAN)):
        try:
            fcntl.fcntl(fd, _SETLK, struct.pack(
                "hhqqi4x", fcntl.F_WRLCK, os.SEEK_SET, start + n, 1, 0))
            return fd
        except BlockingIOError:
            continue
        except OSError:
            os.close(fd)
            raise
    os.close(fd)
    return None


def _file() -> Path:
    """One per installation and account, in a directory nobody else writes."""
    from django.conf import settings

    folder = Path(tempfile.gettempdir()) / f"danbyte-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    st = folder.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise PermissionError(f"{folder} is not this account's own")
    db = settings.DATABASES["default"]
    name = hashlib.blake2b(f"{settings.BASE_DIR}|{db.get('NAME')}".encode(),
                           digest_size=8).hexdigest()
    return folder / f"renders-{name}.lock"
