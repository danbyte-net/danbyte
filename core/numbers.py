"""Where the next number of a type comes from while a lot is written at once.

A new object's number (``numid``) comes from a counter whose row stays locked
until the transaction ends, so a second person waits for it instead of getting
the same number. For one save that is nothing. For a run of a thousand it is as
long as the run, and nobody in the tenant can create that type meanwhile. So:

* what is certain to be undone counts on in memory (:func:`previewed`): it reads
  the counter without a lock and never moves it;
* a run that knows how many it needs takes them all beforehand, in a transaction
  of their own (:func:`reserved`), and holds nothing while it runs. What it does
  not use goes back when nobody took a number since; otherwise those are skipped.
  A number is never given twice.

``api.models.NumIdSequence`` asks :func:`ask` first and locks its row when there
is no answer.
"""
from __future__ import annotations

import contextlib
import contextvars

from django.db import connection


class _Preview:
    def __init__(self):
        self.last: dict = {}
        self.taken: dict = {}

    def take(self, tenant_id, label, n):
        key = (str(tenant_id), label)
        if key not in self.last:
            from api.models import NumIdSequence

            self.last[key] = NumIdSequence.objects.filter(
                tenant_id=tenant_id, model_label=label
            ).values_list("last_value", flat=True).first() or 0
        first = self.last[key] + 1
        self.last[key] += n
        self.taken[label] = self.taken.get(label, 0) + n
        return first


class _Block:
    def __init__(self, tenant_id, blocks):
        self.tenant_id = str(tenant_id)
        #: ``{label: [next, last]}``
        self.blocks = blocks
        #: Set once what was written with them is saved.
        self.saved = False

    def take(self, tenant_id, label, n):
        left = self.blocks.get(label) if str(tenant_id) == self.tenant_id else None
        if left is None or left[0] + n - 1 > left[1]:
            return None  # more than expected: from the counter, locked
        first = left[0]
        left[0] += n
        return first


_source: contextvars.ContextVar = contextvars.ContextVar("numbers", default=None)


def ask(tenant_id, label: str, n: int = 1) -> int | None:
    """The first of ``n`` numbers in a row, or None: ask the counter."""
    source = _source.get()
    return None if source is None else source.take(tenant_id, label, n)


@contextlib.contextmanager
def previewed():
    """Numbers as they would be, for what is undone. Yields what was taken,
    ``{label: n}``. Inside another preview it counts on from there."""
    outer = _source.get()
    if isinstance(outer, _Preview):
        yield outer.taken
        return
    token = _source.set(preview := _Preview())
    try:
        yield preview.taken
    finally:
        _source.reset(token)


@contextlib.contextmanager
def reserved(tenant_id, wanted: dict):
    """Take ``{label: n}`` now and hand them out in the block. Start it outside
    a transaction: only then is the counter free again at once. Yields the
    block; set its ``saved`` when what was written with it is."""
    from api.models import NumIdSequence

    blocks = {}
    for label in sorted(wanted):
        if (n := int(wanted[label])) > 0:
            first = NumIdSequence.take(tenant_id, label, n)
            blocks[label] = [first, first + n - 1]
    token = _source.set(block := _Block(tenant_id, blocks))
    try:
        yield block
    finally:
        _source.reset(token)
        for label, (following, last) in blocks.items():
            first = last - int(wanted[label]) + 1
            unused_from = following if block.saved else first
            if unused_from <= last:
                _give_back(tenant_id, label, unused_from, last)


def _give_back(tenant_id, label, first, last) -> None:
    from api.models import NumIdSequence

    if connection.needs_rollback:
        return  # inside a transaction that is lost, and the taking with it
    NumIdSequence.objects.filter(
        tenant_id=tenant_id, model_label=label, last_value=last
    ).update(last_value=first - 1)


__all__ = ["ask", "previewed", "reserved"]
