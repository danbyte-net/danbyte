"""The files under ``MEDIA_ROOT`` that rows name in a file or image field.

Django leaves a file on disk when its row is deleted. :func:`names_of` reads
the names before the rows go, :func:`delete_unnamed` removes the files once
the delete is committed.
"""
from __future__ import annotations

import logging
import os
import posixpath
from functools import cache

from django.apps import apps
from django.core.files.storage import default_storage
from django.db import models

logger = logging.getLogger("danbyte.files")

_BATCH = 1000


@cache
def file_fields() -> dict:
    """``{model: [field name, …]}`` for every model with files."""
    out = {}
    for model in apps.get_models(include_auto_created=True):
        names = [f.name for f in model._meta.concrete_fields if isinstance(f, models.FileField)]
        if names and model._meta.managed and not model._meta.proxy:
            out[model] = names
    return out


def names_of(rows) -> set[str]:
    """The files the queryset ``rows`` names."""
    found = set()
    for field in file_fields().get(rows.model, ()):
        found.update(rows.order_by().values_list(field, flat=True))
    return {n for n in found if n}


def still_named(names) -> set[str]:
    """Those of ``names`` that a row of any model and any tenant names."""
    names = sorted(names)
    kept = set()
    for start in range(0, len(names), _BATCH):
        some = names[start:start + _BATCH]
        for model, fields in file_fields().items():
            for field in fields:
                kept.update(model._base_manager.filter(**{f"{field}__in": some})
                            .values_list(field, flat=True))
    return kept


def _inside(name: str) -> bool:
    """Whether ``name`` is a plain path to something in the storage. One with
    ``..`` or ``//`` could be another row's file under another spelling, and a
    folder that is a link can lead out of ``MEDIA_ROOT``."""
    if name != posixpath.normpath(name) or name.startswith(("/", "../")) or name in (".", ".."):
        return False
    try:
        path, root = default_storage.path(name), default_storage.path("")
    except NotImplementedError:
        return True  # not on this disk
    folder = os.path.realpath(os.path.dirname(path))
    root = os.path.realpath(root)
    return os.path.commonpath([folder, root]) == root and not os.path.isdir(path)


def delete_unnamed(names) -> int:
    """Delete the files ``names`` that no row names any more, and return how
    many. Call it after the commit. A file that can't be deleted is logged."""
    names = {n for n in names if n}
    if not names:
        return 0
    done = 0
    for name in sorted(names - still_named(names)):
        try:
            if not _inside(name):
                logger.warning("not deleted, not a plain path in the media folder: %r", name)
                continue
            default_storage.delete(name)
            done += 1
        except Exception as exc:  # noqa: BLE001 - the rows are gone already
            logger.warning("could not delete the file %r: %s", name, exc)
    return done
