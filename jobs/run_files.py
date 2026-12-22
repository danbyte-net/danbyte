"""The files of a background run: what came in and what it made.

One private folder per run, under ``MEDIA_ROOT/background-runs/<run id>/``.
Nothing serves it but the run's own download (``api/media_views.py`` refuses
the folder), and ``jobs.runs.tidy`` removes it when the run's files expire.
"""
from __future__ import annotations

import os
import shutil
import time
import uuid
from pathlib import Path

from django.conf import settings


def root() -> Path:
    return Path(settings.MEDIA_ROOT) / "background-runs"


def folder(run) -> Path:
    return root() / str(run.pk)


def input_path(run) -> Path:
    return folder(run) / "input"


def output_path(run) -> Path:
    return folder(run) / "output"


def write(path: Path, chunks) -> int:
    """Write ``chunks`` (bytes) to ``path``, whole or not at all; the size."""
    def fill(part):
        with open(part, "wb") as fh:
            for chunk in chunks:
                fh.write(chunk)

    return write_with(path, fill)


def write_with(path: Path, fill) -> int:
    """``fill(part)`` writes a file that becomes ``path`` once it is whole."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o750)
    part = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.part")
    try:
        os.close(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        fill(part)
        size = part.stat().st_size
        os.replace(part, path)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return size


def remove(run_id) -> None:
    shutil.rmtree(root() / str(run_id), ignore_errors=True)


def stored_ids() -> list[uuid.UUID]:
    """The runs that have a folder on disk."""
    out = []
    if root().is_dir():
        for p in root().iterdir():
            try:
                out.append(uuid.UUID(p.name))
            except ValueError:
                continue
    return out


def older_than(run_id, seconds: int) -> bool:
    try:
        return time.time() - (root() / str(run_id)).stat().st_mtime > seconds
    except OSError:
        return False
