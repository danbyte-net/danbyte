"""What a batch of writes has already looked up.

An import saves many rows that name the same site, status and device type.
Inside :func:`batch_memo` those lookups are asked once: a caller wraps its
query in :func:`remember` and says which models the answer comes from. The
answer is dropped as soon as one of those models is saved or deleted here - or
a row they point to, since a new device also has new interfaces - so a row
always sees what the rows before it wrote.

Changes by others are not seen until the block ends, so keep it to about a
second. Outside a block :func:`remember` just asks.
"""
from __future__ import annotations

import contextlib
import contextvars
import threading
from functools import cache

_memo: contextvars.ContextVar[dict | None] = contextvars.ContextVar("batch_memo", default=None)


@contextlib.contextmanager
def batch_memo():
    token = _memo.set({})
    _listen(1)
    try:
        yield
    finally:
        _listen(-1)
        _memo.reset(token)


def active() -> bool:
    return _memo.get() is not None


def remember(key, models, ask):
    """``ask()``, or its answer from earlier in the batch. ``models`` are the
    models it reads."""
    memo = _memo.get()
    if memo is None:
        return ask()
    if key in memo:
        return memo[key][1]
    value = ask()
    memo[key] = (tuple(models), value)
    return value


def forget(model=None) -> None:
    """Drop what was read from ``model`` or from rows that point at one, or
    everything."""
    memo = _memo.get()
    if not memo:
        return
    if model is None:
        memo.clear()
        return
    for key in [k for k, (models, _v) in memo.items()
                if any(m is model or _points_at(m, model) for m in models)]:
        del memo[key]


@cache
def _points_at(child, model) -> bool:
    return any(f.is_relation and f.related_model is model for f in child._meta.concrete_fields)


def _changed(sender, **kwargs) -> None:
    if _memo.get():
        forget(sender)


_open = 0
_lock = threading.Lock()


def _listen(step: int) -> None:
    """Hear of deletes only while a block is open somewhere in this process.
    With a delete receiver for every model Django reads each row before it
    deletes it, in every cascade and clean-up."""
    from django.db.models.signals import post_delete

    global _open
    with _lock:
        _open += step
        if step > 0 and _open == 1:
            post_delete.connect(_changed, dispatch_uid="batch_memo:delete")
        elif _open == 0:
            post_delete.disconnect(dispatch_uid="batch_memo:delete")


def connect() -> None:
    from django.db.models.signals import post_save

    post_save.connect(_changed, dispatch_uid="batch_memo:save")
