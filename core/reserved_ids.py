"""Ids decided before the object exists.

A change set gives a new object its id when it is added, so a later change can
point at it: a rack at a new site, a cable at a port of a new switch. The
object is made later, first in a review that is rolled back and then in the
merge, and must come out with the same id each time.

:func:`reserve` runs one create. The first row of ``model`` saved in the block
gets ``pk``. Rows made along with it get an id derived from ``pk`` and their
name - the ports a device gets from its type, a prefix's gateway - so ``Gi1/0/1``
of a planned switch is the same id in every run.

Outside the block nothing changes: no id is touched.
"""
from __future__ import annotations

import contextlib
import contextvars
import uuid
from dataclasses import dataclass, field

from django.db.models.signals import pre_save


@dataclass
class Reservation:
    model: type | None
    #: The id of the row itself: a UUID, or a number where the table counts.
    pk: uuid.UUID | int
    #: What the ids of the rows that come along are derived from.
    seed: uuid.UUID
    used: bool = False
    #: The rows made along with it that carry a derived id.
    made: list = field(default_factory=list)


_current: contextvars.ContextVar[Reservation | None] = contextvars.ContextVar(
    "reserved_ids", default=None)


def child_id(pk, label: str, name: str) -> uuid.UUID:
    return uuid.uuid5(uuid.UUID(str(pk)), f"{label}:{name}")


@contextlib.contextmanager
def reserve(model, pk, seed=None):
    """Give the new ``model`` row of this block the id ``pk``. ``model`` None
    only derives the ids of what a change brings along, from ``seed`` or ``pk``."""
    res = Reservation(model, pk, uuid.UUID(str(seed or pk)))
    token = _current.set(res)
    try:
        yield res
    finally:
        _current.reset(token)


def stamp(rows):
    """Rows about to go to ``bulk_create``, with derived ids inside a
    :func:`reserve` block. Named rows only; the names are unique on a device."""
    res = _current.get()
    if res is not None:
        for row in rows:
            row.pk = child_id(res.seed, row._meta.label_lower, row.name)
            res.made.append(row)
    return rows


#: Models saved one by one along with a create, and what names the row.
_ALONG = {
    "api.ipaddress": lambda o: str(o.ip_address),
    "api.module": lambda o: str(o.module_bay_id),
    # Attaching a person who had none yet.
    "api.contact": lambda o: str(o.user_id or o.name),
    # The subnet of a new DHCP scope.
    "api.prefix": lambda o: f"{o.vrf_id}:{o.cidr}",
}


def _before_save(sender, instance, raw=False, **kwargs):
    res = _current.get()
    if res is None or raw or not instance._state.adding:
        return
    if sender is res.model and not res.used:
        res.used = True
        instance.pk = res.pk
        return
    label = sender._meta.label_lower
    if label in _ALONG:
        name = _ALONG[label](instance)
    elif sender is res.model:
        name = str(getattr(instance, "name", "") or len(res.made))
    else:
        return
    instance.pk = child_id(res.seed, label, name)
    res.made.append(instance)


def connect() -> None:
    pre_save.connect(_before_save, dispatch_uid="core.reserved_ids")
