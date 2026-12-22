"""Looking at something that is not saved, without a trace.

A change set can show Danbyte as it will be (:mod:`planning.looking`): the
ordinary pages, with the set's rows laid over the tables for one request. What
such a request reads is true for that set only, so nothing it works out may
reach anybody else. :func:`private` marks the request, and

* the shared cache (:class:`SharedCache`) becomes a private one that starts
  empty and ends with it. Every use of Django's cache goes through that one
  class, so a new one is covered by itself;
* a raw Redis connection is refused (:class:`NotHere`);
* nothing is sent, queued or written: the transaction is read only and rolled
  back, and :mod:`core.trial` refuses to contact anything.

A cache kept in the process instead - a dict or an ``lru_cache`` in a module -
is not covered. ``core/tests_looking.py`` finds those in the source and fails
for one that is not listed there with the reason it is safe.
"""
from __future__ import annotations

import contextlib
import contextvars
import fnmatch
import time

from django_redis.cache import RedisCache
from django_redis.client.default import glob_escape

from .trial import inside_only

_private: contextvars.ContextVar[_Kept | None] = contextvars.ContextVar("looking", default=None)


class NotHere(Exception):
    """This can't be answered while looking at something unsaved. It is written
    down as well as raised: code that carries on after an error would answer
    with a part missing, or a part that is live (:func:`private`)."""

    def __init__(self, why: str):
        super().__init__(why)
        kept = _private.get()
        if kept is not None:
            kept.refused.append(why)


class _Kept(dict):
    """The private cache, and what was refused meanwhile."""

    def __init__(self):
        super().__init__()
        self.refused: list[str] = []


def active() -> bool:
    return _private.get() is not None


@contextlib.contextmanager
def private():
    """The block sees its own, empty cache and leaves nothing behind. It ends
    in :class:`NotHere` when anything in it was refused, whoever caught that:
    all of an answer is about the set, or none is."""
    kept = _Kept()
    token = _private.set(kept)
    try:
        with inside_only() as asked:
            yield
        if kept.refused or asked:
            raise NotHere((kept.refused or [f"It asks {asked[0]}."])[0])
    finally:
        _private.reset(token)


class _Client:
    """What django-redis asks of a client, over a dict."""

    def __init__(self, kept: dict):
        self._kept = kept

    @staticmethod
    def _until(timeout):
        return time.monotonic() + timeout if isinstance(timeout, (int, float)) and (
            not isinstance(timeout, bool)) else None

    def _live(self, key):
        found = self._kept.get(key)
        if found is not None and found[1] is not None and found[1] <= time.monotonic():
            del self._kept[key]
            return None
        return found

    def _name(self, key, version):
        return f"{version}:{key}"

    def get(self, key, default=None, version=None, client=None):
        found = self._live(self._name(key, version))
        return default if found is None else found[0]

    def set(self, key, value, timeout=None, version=None, client=None, nx=False, xx=False):
        name = self._name(key, version)
        there = self._live(name) is not None
        if nx and there or xx and not there:
            return False
        self._kept[name] = (value, self._until(timeout))
        return True

    def add(self, key, value, timeout=None, version=None, client=None):
        return self.set(key, value, timeout, version, nx=True)

    def delete(self, key, version=None, prefix=None, client=None):
        return int(self._kept.pop(self._name(key, version), None) is not None)

    def delete_many(self, keys, version=None, client=None):
        return sum(self.delete(k, version) for k in keys)

    def delete_pattern(self, pattern, version=None, **_kwargs):
        gone = fnmatch.filter(list(self._kept), self._name(pattern, version))
        for name in gone:
            del self._kept[name]
        return len(gone)

    def clear(self, client=None):
        self._kept.clear()

    def get_many(self, keys, version=None, client=None):
        found = {k: self._live(self._name(k, version)) for k in keys}
        return {k: v[0] for k, v in found.items() if v is not None}

    def set_many(self, data, timeout=None, version=None, client=None):
        for key, value in data.items():
            self.set(key, value, timeout, version)
        return []

    def incr(self, key, delta=1, version=None, client=None, ignore_key_check=False):
        name = self._name(key, version)
        found = self._live(name)
        if found is None:
            if not ignore_key_check:
                raise ValueError(f"Key '{key}' not found")
            found = (0, None)
        self._kept[name] = (found[0] + delta, found[1])
        return self._kept[name][0]

    def decr(self, key, delta=1, version=None, client=None):
        return self.incr(key, -delta, version)

    def has_key(self, key, version=None, client=None):
        return self._live(self._name(key, version)) is not None

    def touch(self, key, timeout=None, version=None, client=None):
        name = self._name(key, version)
        found = self._live(name)
        if found is None:
            return False
        self._kept[name] = (found[0], self._until(timeout))
        return True

    def close(self, **_kwargs):
        pass

    def __getattr__(self, name):
        # get_client, lock, pipelines: the shared server itself.
        raise NotHere(f"The shared cache's {name} is not for looking.")


class SharedCache(RedisCache):
    """Django's cache, on Redis; a private one inside :func:`private`."""

    @property
    def client(self):
        kept = _private.get()
        return super().client if kept is None else _Client(kept)

    def clear(self, client=None):
        """Only what this cache put there. django-redis empties the whole
        database, and the job queues and the workers' names are in it too."""
        if _private.get() is not None:
            return self.client.clear()
        client = self.client.get_client(write=True)
        mine = f"{glob_escape(self.key_prefix)}:{self.version}:*"
        gone = []
        for key in client.scan_iter(match=mine, count=1000):
            gone.append(key)
            if len(gone) == 1000:
                client.delete(*gone)
                gone = []
        if gone:
            client.delete(*gone)
        return True


__all__ = ["NotHere", "SharedCache", "active", "private"]
