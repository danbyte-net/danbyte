"""Runtime version info for the About / Updates page."""
from __future__ import annotations

import subprocess
from functools import lru_cache

from django.conf import settings

from danbyte import __version__

# The official / default Danbyte release repo. Overridable in Deployment settings.
DEFAULT_RELEASE_REPO = "https://github.com/danbyte-net/danbyte"


def deployment_method() -> str:
    """How this install runs, which decides whether it can upgrade itself.

    * ``"docker"`` - a container. The upgrade machinery drives ``systemd-run``
      + ``docker compose`` from the *host*, and a process inside a container
      can neither rebuild its own image nor recreate the container it runs in.
      So in-app upgrade is refused here; the host runs ``docker compose build``.
    * ``"systemd"`` - a bare-metal/systemd install, where the web process can
      hand the upgrade to a transient user unit that outlives the restart.

    Detection prefers an explicit build-time marker (``DANBYTE_DEPLOYMENT``),
    then the container runtime's own tell-tales, so it is right even when the
    marker is missing on an older image.
    """
    import os

    declared = (os.environ.get("DANBYTE_DEPLOYMENT") or "").strip().lower()
    if declared in ("docker", "container", "compose"):
        return "docker"
    if declared in ("systemd", "bare", "baremetal", "host"):
        return "systemd"
    # No marker: fall back to runtime tell-tales. Docker writes /.dockerenv;
    # Podman writes /run/.containerenv.
    if os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv"):
        return "docker"
    return "systemd"


def self_upgrade_supported() -> bool:
    """Whether the in-app upgrade can actually complete in this environment.

    False in a container: see :func:`deployment_method`. The Updates page reads
    this to disable the button and show the compose commands instead, and the
    upgrade endpoints refuse rather than half-apply an upgrade.
    """
    return deployment_method() != "docker"


def _git(*args) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(settings.BASE_DIR), *args],
            capture_output=True, text=True, timeout=3, check=True,
        )
        return out.stdout.strip()
    except Exception:  # noqa: BLE001 - best-effort, never fatal
        return ""


@lru_cache(maxsize=1)
def git_commit() -> str:
    """Short commit of the running checkout, or "" if not a git install."""
    return _git("rev-parse", "--short", "HEAD")


def system_version() -> dict:
    """The running version. Prefers the git tag (`v0.2.1` → `0.2.1`) so it's
    always accurate on a deployed checkout, falling back to the packaged
    ``__version__`` when git isn't available."""
    # Only real release tags (vX.Y.Z), so a stray tag on a dev branch is ignored.
    tag = _git("describe", "--tags", "--match", "v[0-9]*")
    version = clean_version(tag) if tag else __version__
    return {"version": version, "commit": git_commit(), "tag": tag}


def _postgres_version() -> str:
    """PostgreSQL server version (e.g. "16.2"), or "" if unavailable."""
    try:
        from django.db import connection

        with connection.cursor() as cur:
            cur.execute("SHOW server_version")
            return ((cur.fetchone() or [""])[0] or "").split()[0]
    except Exception:  # noqa: BLE001 - best-effort, never fatal
        return ""


def _redis_version() -> str:
    """Redis server version behind the RQ/cache connection, or "" if down."""
    try:
        import django_rq

        conn = django_rq.get_connection("default")
        return str(conn.info("server").get("redis_version", "") or "")
    except Exception:  # noqa: BLE001 - best-effort, never fatal
        return ""


_drift_logged = False
#: (when, migration_state(), answer)
_drift_cache: tuple[float, tuple | None, list] | None = None

#: How long a probe answer may be reused while the migration state reads the
#: same - a backstop for what the state key does not see (a file edited in
#: place).
_PROBE_TTL = 60


def migration_state() -> tuple | None:
    """A cheap key for what the migration probes read: the applied rows
    (count and highest id of ``django_migrations``) and the migration folders
    on disk (their mtime, which an added or removed file changes). A migrate,
    a restore or a swapped tree changes it, in this process or any other, so
    a cached probe answer is reused only while it is still true. ``None``
    when the table cannot be read."""
    import importlib.util
    import os
    import sys

    from django.apps import apps
    from django.db import connection, transaction
    from django.db.migrations.loader import MigrationLoader
    from django.db.migrations.recorder import MigrationRecorder

    table = connection.ops.quote_name(MigrationRecorder.Migration._meta.db_table)
    try:
        if connection.in_atomic_block:
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute(f"SELECT count(*), max(id) FROM {table}")
                rows = cur.fetchone()
        else:
            with connection.cursor() as cur:
                cur.execute(f"SELECT count(*), max(id) FROM {table}")
                rows = cur.fetchone()
    except Exception:  # noqa: BLE001 - no table yet, or no database
        return None
    dirs = []
    for cfg in apps.get_app_configs():
        name, _ = MigrationLoader.migrations_module(cfg.label)
        if not name:
            continue
        mod = sys.modules.get(name)
        paths = list(getattr(mod, "__path__", None) or [])
        if not paths:
            try:
                spec = importlib.util.find_spec(name)
            except (ImportError, ValueError):
                spec = None
            paths = list(spec.submodule_search_locations or []) if spec else []
        for path in paths:
            try:
                dirs.append((path, os.stat(path).st_mtime_ns))
            except OSError:
                dirs.append((path, None))
    return (tuple(rows), tuple(dirs))


def _cached(cache, state):
    import time

    if cache is None or state is None or cache[1] != state:
        return None
    if time.monotonic() - cache[0] >= _PROBE_TTL:
        return None
    return cache[2]


def migration_drift() -> list[str]:
    """Applied migrations the RUNNING CODE has never heard of - the signature
    of a database upgraded past the processes executing against it (a
    half-finished upgrade that migrated but never restarted the app).

    Cheap: the loader knows the code's migrations, the recorder knows the
    applied ones. Squashed history is respected (originals replaced by a
    squash the code ships still count as known), and apps that are no longer
    installed are ignored rather than flagged.
    """
    global _drift_logged, _drift_cache
    import time

    # Health probes hit this every few seconds; the answer only changes on a
    # deploy or a migrate, which change the migration state - the loader is
    # built again then, and at most once a minute otherwise.
    state = migration_state()
    hit = _cached(_drift_cache, state)
    if hit is not None:
        return hit
    try:
        from django.db import connection
        from django.db.migrations.loader import MigrationLoader
        from django.db.migrations.recorder import MigrationRecorder

        loader = MigrationLoader(connection, ignore_no_migrations=True)
        known = set(loader.disk_migrations)
        for replacement, migration in (loader.replacements or {}).items():
            known.update(migration.replaces)
            known.add(replacement)
        known_apps = {app for app, _ in known}
        applied = MigrationRecorder(connection).applied_migrations()
        drift = sorted(
            f"{app}.{name}"
            for app, name in applied
            if app in known_apps and (app, name) not in known
        )
    except Exception:  # noqa: BLE001 - a probe must never take the app down
        return []
    _drift_cache = (time.monotonic(), state, drift)
    if drift and not _drift_logged:
        _drift_logged = True
        import logging

        logging.getLogger("core.version").error(
            "Running code is BEHIND the database: %d applied migration(s) "
            "this code does not ship (%s). Finish the upgrade and restart "
            "every app process (web + workers).",
            len(drift), ", ".join(drift[:5]),
        )
    return drift


#: (when, migration_state(), answer)
_pending_cache: tuple[float, tuple | None, list[str]] | None = None
_pending_logged = False
_unreadable_logged = False


def _unreadable_migrations() -> list[str]:
    """``[]`` when this code's migration files load without the database
    (it was the database that failed), else one entry saying they do not.
    Not cached, so a repaired tree reads clean on the next probe."""
    global _unreadable_logged
    try:
        from django.db.migrations.loader import MigrationLoader

        MigrationLoader(None, ignore_no_migrations=True)
    except Exception as exc:  # noqa: BLE001 - a probe must never take the app down
        text = " ".join(f"{type(exc).__name__}: {exc}".split())[:200]
        if not _unreadable_logged:
            _unreadable_logged = True
            import logging

            logging.getLogger("core.version").error(
                "The migration files of the running code cannot be loaded (%s); "
                "migrate fails the same way until they can.", text,
            )
        return [f"(migration files cannot be loaded: {text})"]
    return []


def pending_migrations() -> list[str]:
    """Migrations the RUNNING CODE ships that the database has not applied -
    the mirror of :func:`migration_drift`: new code started against an old
    schema (a restart without the migrate step, a hand-pulled checkout, a
    container image without ``MIGRATE_ON_START``). Reads then fail on a
    column that does not exist. Cached like the drift check: reused only
    while :func:`migration_state` reads the same, so the answer turns the
    moment a migrate or a restore lands, in whichever process ran it.
    Migration files that do not load are one entry saying so, never ``[]``."""
    global _pending_cache, _pending_logged
    import time

    state = migration_state()
    hit = _cached(_pending_cache, state)
    if hit is not None:
        return hit
    try:
        from django.db import connection
        from django.db.migrations.loader import MigrationLoader

        loader = MigrationLoader(connection, ignore_no_migrations=True)
        applied = loader.applied_migrations
        pending = sorted(
            f"{app}.{name}"
            for app, name in loader.graph.nodes
            if (app, name) not in applied
        )
    except Exception:  # noqa: BLE001 - a probe must never take the app down
        # A database that does not answer is the health probe's own finding.
        # Migration files that do not load (a stray one from another release)
        # must not read as "nothing pending": migrate would fail the same way.
        return _unreadable_migrations()
    _pending_cache = (time.monotonic(), state, pending)
    if pending and not _pending_logged:
        _pending_logged = True
        import logging

        logging.getLogger("core.version").error(
            "The database is BEHIND the running code: %d migration(s) this "
            "code ships are not applied (%s). Run `manage.py migrate` and "
            "restart every app process.",
            len(pending), ", ".join(pending[:5]),
        )
    return pending


def sbom_path():
    """Where a release keeps Danbyte's own SBOM: ``sbom.cdx.json`` in the app
    directory (the bundle and the container image write it there; a source
    checkout has one only after ``make sbom``)."""
    from pathlib import Path

    return Path(getattr(settings, "DANBYTE_SBOM_PATH", None)
                or Path(settings.BASE_DIR) / "sbom.cdx.json")


def system_info() -> dict:
    """Local, network-free runtime facts for the Updates/About page.

    Never contacts the release repo, so it renders **instantly** - even on an
    airgapped or offline install where the release check times out. Pairs the
    running version with the component versions operators ask for when
    diagnosing (Python, Django, PostgreSQL, Redis)."""
    import platform

    import django

    return {
        **system_version(),  # version, commit, tag
        "git_install": bool(git_commit()),
        "python": platform.python_version(),
        "django": django.get_version(),
        "postgres": _postgres_version(),
        "redis": _redis_version(),
        "platform": platform.platform(terse=True),
        "deployment": deployment_method(),
        "self_upgrade_supported": self_upgrade_supported(),
        # Non-empty = the database is ahead of this process's code (issue
        # #45); the Updates page turns it into a loud banner.
        "migration_drift": migration_drift(),
        # Non-empty = this code ships migrations the database has not run.
        "pending_migrations": pending_migrations(),
        # Danbyte's own SBOM ships with this release (/api/system/sbom/).
        "sbom_available": sbom_path().is_file(),
    }


def clean_version(tag: str) -> str:
    """A release version from a tag or ``git describe`` output.

    Drops the leading ``v``, the ``-N-g<hash>`` a describe adds for commits
    past the tag and a ``-dirty`` mark, and keeps a pre-release suffix:
    ``v0.17.0-dev1-5-gabc1234`` is ``0.17.0-dev1``, not ``0.17.0``.
    """
    import re

    text = (tag or "").strip().lstrip("vV")
    text = re.sub(r"-dirty$", "", text)
    return re.sub(r"-\d+-g[0-9a-f]+$", "", text)


def _norm(tag: str) -> tuple:
    """A comparable tuple for `vX.Y.Z` / `X.Y.Z` (non-numeric parts ignored)."""
    parts = (tag or "").lstrip("vV").split("-")[0].split(".")
    nums = []
    for p in parts:
        try:
            nums.append(int(p))
        except ValueError:
            break
    return tuple(nums)


def parse_version(tag: str):
    """``packaging`` Version of a tag - ``-dev2`` is a dev release and
    ``-rc1`` a release candidate, both below their final - or the numeric
    tuple when the tag does not parse. Never raises."""
    from packaging.version import InvalidVersion, Version

    try:
        return Version(clean_version(tag))
    except (InvalidVersion, TypeError):
        return _norm(tag)


def compare_versions(a: str, b: str) -> int:
    """-1, 0 or 1. A pre-release sorts below its final (``0.17.0-dev1`` <
    ``0.17.0-dev2`` < ``0.17.0``). When either side does not parse, both are
    compared as numeric tuples, pre-release suffix ignored."""
    pa, pb = parse_version(a), parse_version(b)
    if isinstance(pa, tuple) or isinstance(pb, tuple):
        pa, pb = _norm(a), _norm(b)
    return (pa > pb) - (pa < pb)


def is_newer(candidate: str, current: str) -> bool:
    """Is release ``candidate`` newer than ``current``? Pre-releases count:
    ``0.17.0-dev2`` is newer than ``0.17.0-dev1``, and ``0.17.0`` than both."""
    return bool(_norm(candidate)) and compare_versions(candidate, current) > 0


def is_prerelease(tag: str) -> bool:
    parsed = parse_version(tag)
    return not isinstance(parsed, tuple) and parsed.is_prerelease


@lru_cache(maxsize=1)
def running_release() -> str:
    """The release this Danbyte is, or leads to: ``0.24.0`` for
    ``0.24.0-dev1``. A checkout past its last tag goes by the version in the
    code when that is higher."""
    running = system_version()["version"]
    if compare_versions(__version__, running) > 0:
        running = __version__
    return release_core(running)


def meets_version(minimum: str) -> bool:
    """Does this Danbyte have what release ``minimum`` has?"""
    return compare_versions(running_release(), release_core(minimum)) >= 0


def release_core(tag: str) -> str:
    """The final release a version leads to: ``0.17.0`` for ``0.17.0-dev1``."""
    parsed = parse_version(tag)
    if isinstance(parsed, tuple):
        return ".".join(str(n) for n in parsed)
    return parsed.base_version
