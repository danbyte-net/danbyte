"""In-app upgrade - launch the upgrader and report its progress.

The web process can't update itself and restart itself, so the button (and the
auto-upgrade timer, and ``manage.py start_upgrade``) launches
``scripts/danbyte-upgrade.sh`` or ``scripts/danbyte-upgrade-bundle.sh`` as the
**transient systemd user unit** ``danbyte-upgrade.service``, which outlives the
restart of every service. That launcher belongs to the running release; it
fetches the target and hands over to the target's own
``scripts/upgrade/stage.sh``, which stops the services, swaps, migrates,
verifies and starts them again - or puts everything back. Progress lands in a
JSON file the UI polls (tolerating the window where the backend is down).

On a bundle install the unit first downloads the release
(``core/upgrade_download.py``) and then becomes the launcher, in the same
process: no web request waits for the download, and a restart of the web
service does not end it.
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.json_body import text_of

from .deployment import _require_manage

STATUS_FILE = settings.BASE_DIR / ".upgrade-status.json"
UPGRADE_SCRIPT = settings.BASE_DIR / "scripts" / "danbyte-upgrade.sh"
BUNDLE_SCRIPT = settings.BASE_DIR / "scripts" / "danbyte-upgrade-bundle.sh"
BUNDLE_UPLOAD = settings.BASE_DIR / ".upgrade-bundle.tar.gz"
#: A download that is not complete yet, and what is needed to continue it.
BUNDLE_PART = settings.BASE_DIR / ".upgrade-bundle.tar.gz.part"
BUNDLE_PART_INFO = settings.BASE_DIR / ".upgrade-bundle.tar.gz.part.json"
LOCK_FILE = settings.BASE_DIR / ".upgrade.lock"
LOCK_GUARD_FILE = settings.BASE_DIR / ".upgrade.lock.guard"
#: Where the stage keeps its journal: beside the app on the same filesystem,
#: or inside it when the app directory is a mount of its own.
UPGRADE_ROOTS = (
    settings.BASE_DIR.parent / ".danbyte-upgrade",
    settings.BASE_DIR / ".danbyte-upgrade",
)
#: The stage contract this release's launchers speak (scripts/upgrade/STAGE_API).
STAGE_API = 1

# A just-launched unit can take a moment to become visible to systemd. Likewise,
# a worker can die between creating the lock and recording the launch details.
# These windows prevent an immediate takeover without leaving a dead lock
# indefinitely. Live preparing and detached processes are tracked by PID.
LOCK_PREPARE_GRACE_SECONDS = 300
LOCK_LAUNCH_GRACE_SECONDS = 120
# v0.8.3 scripts published ``failed`` before rollback/restart completed. When
# reconciling those legacy status files without a trustworthy process identity,
# keep the slot closed long enough for rollback to finish (or for an operator to
# remove the stale marker deliberately).
LEGACY_FAILED_GRACE_SECONDS = 6 * 60 * 60

#: The steps before the stage leaves its marker (``UPGRADE_ROOTS``): whatever
#: dies in one of them has changed nothing.
EARLY_STEPS = frozenset({"launching", "download", "preflight", "backup"})
#: How an upgrade that changed nothing ended, as the stage writes it.
UNCHANGED = {"code": "unchanged", "database": "unchanged", "services": "running", "backup": ""}


class UpgradeLaunchUncertain(RuntimeError):
    """The launcher may have created an external process.

    Callers must retain the upgrade lock for this exception. Releasing it could
    permit a second upgrade to start alongside the first.
    """


@contextmanager
def _upgrade_lock_guard() -> Iterator[None]:
    """Serialize lock-file read/compare/replace operations across web workers."""
    fd = os.open(str(LOCK_GUARD_FILE), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _process_identity(pid: int) -> tuple[str | None, str | None]:
    """Return Linux process state and start time, which protects against PID reuse."""
    try:
        tail = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return tail[0], tail[19]
    except (OSError, IndexError):
        return None, None


def _pid_matches(pid: object, started: object = None) -> bool | None:
    """Return whether a PID is the recorded process, or ``None`` if unknown.

    A live PID without a verifiable Linux start time is not a positive match,
    but it also must not be treated as proof that the upgrader is gone.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    state, actual_start = _process_identity(pid)
    if state == "Z":
        return False
    if state is not None:
        if not started or not actual_start:
            return None
        return str(started) == actual_start
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return None
    else:
        # The process exists, but /proc did not provide enough identity data to
        # rule out PID reuse. Keep the caller fail-closed.
        return None


def _lock_identity(path: Path | None = None) -> tuple[int, int, int] | None:
    path = path or LOCK_FILE
    try:
        st = path.stat()
        return st.st_ino, st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _read_lock_unlocked() -> dict | None:
    identity = _lock_identity()
    if identity is None:
        return None
    try:
        lock = json.loads(LOCK_FILE.read_text())
        if not isinstance(lock, dict):
            raise ValueError
    except (OSError, ValueError):
        # Upgrade cleanly from the zero-byte lock used by v0.8.3.
        lock = {"phase": "legacy", "acquired_at": identity[1] / 1_000_000_000}
    lock["_identity"] = identity
    return lock


def _write_lock_unlocked(lock: dict, *, create: bool = False) -> None:
    data = json.dumps({k: v for k, v in lock.items() if not k.startswith("_")})
    if create:
        fd = os.open(str(LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            os.write(fd, data.encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        return
    tmp = LOCK_FILE.with_name(f"{LOCK_FILE.name}.{lock['owner']}.tmp")
    try:
        fd = os.open(str(tmp), os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        try:
            os.write(fd, data.encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, LOCK_FILE)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _systemd_unit_active() -> bool | None:
    """Return None when systemd state cannot be determined safely."""
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", "danbyte-upgrade.service"],
            capture_output=True,
            text=True,
            timeout=5,
            env=_systemd_env(),
        )
    except Exception:  # noqa: BLE001
        return None
    state = result.stdout.strip().lower()
    error = result.stderr.strip().lower()
    if state in {
        "active",
        "activating",
        "deactivating",
        "maintenance",
        "refreshing",
        "reloading",
    }:
        return True
    if state in {"inactive", "failed", "unknown"}:
        return False
    if "not found" in error or "could not be found" in error or "unknown unit" in error:
        return False
    return None


def _status_age() -> float | None:
    try:
        return max(0, time.time() - STATUS_FILE.stat().st_mtime)
    except OSError:
        return None


def _legacy_upgrade_running(acquired_at: float = 0) -> bool:
    """Reconcile a v0.8.3 lock, or status/systemd state with no lock.

    A legacy ``running`` status may belong to the detached fallback, so an
    inactive systemd unit cannot disprove it. Legacy ``failed`` may have been
    written before rollback and is held for a conservative transition window.
    """
    st = _read_status()
    state = st.get("state")
    active = _systemd_unit_active()
    if active is True:
        return True
    if state == "running" and st.get("step") == "download":
        # Only the unit downloads, so it is over when the unit is.
        return active is None
    if state == "running":
        # This could be a detached legacy process. Only a terminal status or
        # explicit operator cleanup can prove it is no longer mutating files.
        return True
    if state == "failed":
        if st.get("launch_attempted") is False or st.get("stage_api"):
            # Nothing was started, or it was written as the last thing done.
            return False
        if active is None:
            return True
        age = _status_age()
        if age is None and acquired_at:
            age = max(0, time.time() - acquired_at)
        return age is None or age < LEGACY_FAILED_GRACE_SECONDS
    return False


def _download_alive(lock: dict) -> bool:
    """Whether the download that holds ``lock`` still runs. Its process is
    known by PID and start time, so a dead one frees the slot at once."""
    alive = _pid_matches(lock.get("child_pid"), lock.get("child_pid_start"))
    if alive is not None:
        return alive
    active = _systemd_unit_active()
    if active is True:
        return True
    if active is False and lock.get("launch_confirmed"):
        return False
    launched_at = float(lock.get("launched_at") or lock.get("acquired_at") or 0)
    return time.time() - launched_at < LOCK_LAUNCH_GRACE_SECONDS


def _run_ended(lock: dict) -> bool:
    """The status says that the very run ``lock`` was taken for has ended."""
    status = _read_status()
    if status.get("state") not in ("done", "failed"):
        return False
    try:
        return int(status["started_at"]) == int(lock["status_started_at"])
    except (KeyError, TypeError, ValueError):
        return False


def _lock_is_active(lock: dict) -> bool:
    phase = lock.get("phase", "legacy")
    acquired_at = float(lock.get("acquired_at") or 0)
    age = max(0, time.time() - acquired_at)
    if phase == "legacy":
        return _legacy_upgrade_running(acquired_at)

    if phase in {"preparing", "launching"}:
        owner_identity = _pid_matches(
            lock.get("owner_pid"), lock.get("owner_pid_start")
        )
        if owner_identity is not False:
            return True
        return age < LOCK_PREPARE_GRACE_SECONDS

    if lock.get("download"):
        return _download_alive(lock)

    launched_at = float(lock.get("launched_at") or acquired_at)
    launch_age = max(0, time.time() - launched_at)
    if lock.get("via") == "detached":
        child_pid = lock.get("child_pid")
        child_identity = _pid_matches(child_pid, lock.get("child_pid_start"))
        if child_pid is not None and child_identity is not False:
            return True
        if child_pid is not None:
            return launch_age < LOCK_LAUNCH_GRACE_SECONDS
        status_state = _read_status().get("state")
        if status_state == "done":
            return launch_age < LOCK_LAUNCH_GRACE_SECONDS
        if status_state == "failed":
            return launch_age < LEGACY_FAILED_GRACE_SECONDS
        # Popen may have succeeded before its PID could be recorded.
        return True

    active = _systemd_unit_active()
    if active is True:
        return True
    if active is False:
        if lock.get("launch_confirmed") and _run_ended(lock):
            return False
        return launch_age < LOCK_LAUNCH_GRACE_SECONDS
    # A structured systemd handoff with an unavailable bus remains active while
    # status says it is running; elapsed time alone cannot prove completion.
    status_state = _read_status().get("state")
    if status_state == "done":
        return launch_age < LOCK_LAUNCH_GRACE_SECONDS
    if status_state == "failed":
        return launch_age < LEGACY_FAILED_GRACE_SECONDS
    return True


def _acquire_upgrade_lock() -> str | None:
    """Atomically claim the upgrade slot and return its unguessable owner token."""
    owner = secrets.token_urlsafe(24)
    pid = os.getpid()
    _, pid_start = _process_identity(pid)
    lock = {
        "owner": owner,
        "owner_pid": pid,
        "owner_pid_start": pid_start,
        "phase": "preparing",
        "acquired_at": time.time(),
    }
    if _upgrade_unfinished():
        return None
    with _upgrade_lock_guard():
        current = _read_lock_unlocked()
        if current is not None:
            if _lock_is_active(current):
                return None
            # Compare the inode/mtime/size read above before deleting. This is
            # important when replacing a stale v0.8.3 lock during a rollout.
            if _lock_identity() != current.get("_identity"):
                return None
            try:
                LOCK_FILE.unlink()
            except OSError:
                return None
        elif _legacy_upgrade_running():
            # The lock may have been lost during a rollout while either a
            # transient unit or a legacy detached upgrader is still running.
            return None
        try:
            _write_lock_unlocked(lock, create=True)
        except FileExistsError:
            return None
    return owner


def _release_upgrade_lock(owner: str) -> bool:
    """Release only the caller's lock; an old request cannot delete a new one."""
    with _upgrade_lock_guard():
        current = _read_lock_unlocked()
        if current is None or current.get("owner") != owner:
            return False
        if _lock_identity() != current.get("_identity"):
            return False
        try:
            LOCK_FILE.unlink()
        except OSError:
            return False
    return True


def _set_upgrade_lock_phase(owner: str, phase: str, **values: object) -> None:
    with _upgrade_lock_guard():
        current = _read_lock_unlocked()
        if current is None or current.get("owner") != owner:
            raise RuntimeError("upgrade lock ownership was lost")
        current.update({"phase": phase, **values})
        _write_lock_unlocked(current)


def _read_status() -> dict:
    try:
        return json.loads(STATUS_FILE.read_text())
    except Exception:  # noqa: BLE001
        return {"state": "idle"}


def _systemd_env() -> dict:
    """Env the web process needs to reach the *user* systemd - a service context
    often lacks these, which is why `systemd-run --user` silently no-ops."""
    uid = os.getuid()
    env = {**os.environ}
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")
    env.setdefault(
        "DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{uid}/bus"
    )
    return env


def _upgrade_unfinished() -> bool:
    """A stage died part-way and its recovery has not finished yet: the
    journal's marker is still there. Until it is gone nothing may start an
    upgrade, restart a service or clear the lock - the recovery unit (or
    ``danbyte-admin upgrade recover``) owns the install."""
    return any((root / "active").exists() for root in UPGRADE_ROOTS)


def _upgrade_running() -> bool:
    """Report lock-backed launch state, with legacy status fallback."""
    if _upgrade_unfinished():
        return True
    with _upgrade_lock_guard():
        lock = _read_lock_unlocked()
        if lock is not None:
            return _lock_is_active(lock)
    return _legacy_upgrade_running()


def _settled_status() -> dict:
    """The status document. A run that was killed before it changed anything
    could not write how it ended: it is marked as failed here, and its lock
    removed, so that nobody waits for it and a new one can start."""
    st = _read_status()
    if st.get("state") != "running" or st.get("step") not in EARLY_STEPS \
            or _upgrade_unfinished():
        return st
    with _upgrade_lock_guard():
        st = _read_status()
        if st.get("state") != "running" or st.get("step") not in EARLY_STEPS:
            return st
        lock = _read_lock_unlocked()
        if lock is None:
            # A stage started by hand runs without a lock and without the unit.
            if st.get("step") != "download" or _systemd_unit_active() is not False:
                return st
        elif _lock_is_active(lock):
            return st
        download = st.get("step") == "download"
        _write_status_fields(
            state="failed",
            error="The download stopped." if download else "The upgrade stopped.",
            finished_at=time.time(), retryable=True, outcome=UNCHANGED,
        )
        if lock is not None:
            LOCK_FILE.unlink(missing_ok=True)
        return _read_status()


def _can_cancel(status: dict) -> bool:
    if status.get("state") != "running" or status.get("step") != "download":
        return False
    with _upgrade_lock_guard():
        lock = _read_lock_unlocked() or {}
    return bool(lock.get("download")) and not lock.get("cancel")


def _next_auto_check() -> float:
    """Unix timestamp of the next scheduled auto-update check. The timer fires
    every 20 min on the :00/:20/:40 boundary (OnCalendar=*:0/20), so compute that
    directly - reliable, and no per-request subprocess."""
    import datetime

    from django.utils import timezone

    now = timezone.now()
    nxt = (now + datetime.timedelta(minutes=20 - (now.minute % 20))).replace(
        second=0, microsecond=0
    )
    return nxt.timestamp()


def system_status() -> dict:
    """Upgrade progress + auto-update schedule, for the Jobs view. The upgrade
    can't be a real RQ job (it restarts the worker pool), so the Jobs page renders
    this as a system entry instead."""
    from .deployment import DeploymentSettings

    st = _settled_status()
    dep = DeploymentSettings.load()
    return {
        "upgrade": {
            "state": st.get("state", "idle"),
            "step": st.get("step"),
            "pct": st.get("pct"),
            "version_to": st.get("version_to"),
            "version_from": st.get("version_from"),
            "error": st.get("error") or None,
            "active": _upgrade_running(),
            # How it ended (the upgrade stage writes these; older upgraders did not).
            "trigger": st.get("trigger"),
            "outcome": st.get("outcome"),
            "finished_at": st.get("finished_at"),
            # Bytes of the release, while it is downloaded.
            "download": st.get("download"),
            "can_cancel": _can_cancel(st),
            "cancelled": bool(st.get("cancelled")),
        },
        "auto_update": {
            "enabled": dep.auto_update_enabled,
            "next_check": _next_auto_check() if dep.auto_update_enabled else None,
        },
    }


def _is_git_install() -> bool:
    """True when this deployment is a git checkout (can ``git pull`` to upgrade).
    A release-bundle install has no ``.git`` and must upgrade from a bundle."""
    return (settings.BASE_DIR / ".git").is_dir()


def _valid_target(version: str) -> bool:
    """The version must be a real release in the configured repo (no arbitrary
    refs - an upgrade is remote code execution). Airgapped installs never reach
    the repo, so the repo-version path is refused there (upload a bundle
    instead)."""
    from .deployment import DeploymentSettings
    from .github import list_releases
    from .version import DEFAULT_RELEASE_REPO

    dep = DeploymentSettings.load()
    if dep.disable_update_check:
        return False  # airgapped: no outbound check → repo-version upgrade off
    repo = dep.release_repo_url or DEFAULT_RELEASE_REPO
    token = (dep.secrets or {}).get("release_repo_token", "")
    try:
        tags = {r["tag"] for r in list_releases(repo, token)}
    except Exception:  # noqa: BLE001
        return False
    return version in tags


def find_release(tag: str = "", *, timeout: float = 15) -> str:
    """The release a bundle install can upgrade to: ``tag`` when it is one of
    the configured repository, else the newest of the configured channel, or
    "" when that one already runs. ``RuntimeError`` says why not."""
    import httpx

    from .auto_upgrade import newest_release
    from .deployment import DeploymentSettings
    from .github import list_releases
    from .version import DEFAULT_RELEASE_REPO, system_version

    dep = DeploymentSettings.load()
    if dep.disable_update_check:
        raise RuntimeError(
            "This server is set to have no internet access. Upgrade with a release bundle, or "
            "change it under Settings, Updates.")
    repo = dep.release_repo_url or DEFAULT_RELEASE_REPO
    try:
        releases = list_releases(repo, (dep.secrets or {}).get("release_repo_token", ""),
                                 timeout=timeout)
    except (httpx.HTTPError, OSError, ValueError) as exc:
        raise RuntimeError(f"The list of releases could not be read: {exc}") from exc
    if not tag:
        return newest_release(releases, dep.update_channel, system_version()["version"])
    tags = {r["tag"] for r in releases}
    found = next((t for t in (tag, f"v{tag}") if t in tags), "")
    if not found:
        raise RuntimeError(f"'{tag}' is not a release in {repo}.")
    if older := _older_release(found):
        raise RuntimeError(older)
    return found


def _older_release(version: str) -> str:
    """Why ``version`` cannot be installed over the running release, or "".
    The launcher checks it too, but only once the release is downloaded."""
    from .version import compare_versions, system_version

    running = system_version()["version"]
    if compare_versions(version, running) >= 0:
        return ""
    return (f"{version} is older than the release that runs, {running}. "
            "Danbyte can't go back to an older release.")


def _write_status_fields(**values: object) -> None:
    status = _read_status()
    status.update(values)
    tmp = STATUS_FILE.with_name(f"{STATUS_FILE.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(status))
    os.replace(tmp, STATUS_FILE)


#: What starting an upgrade fails with that reads well to the admin: the
#: ``RuntimeError`` messages this module raises and download/verify/file
#: errors. Anything else is logged and reported generically.
_LAUNCH_EXPECTED = (RuntimeError, OSError, ValueError)


def _launch_error(exc: Exception) -> str:
    """The admin-facing reason an upgrade could not start."""
    from .errors import public_error

    return public_error(
        exc, "The upgrade could not start. The details are in the server log.",
        expected=_LAUNCH_EXPECTED,
    )


def _record_launch_failure(exc: Exception) -> str:
    """Publish a retryable failure that happened before any external launch.
    Returns the reason as published, for the caller's own answer."""
    error = _launch_error(exc)
    try:
        status = _read_status()
        status.update({
            "state": "failed",
            "step": status.get("step") or "launch",
            "pct": 0,
            "error": error,
            "launch_attempted": False,
            "finished_at": time.time(),
            "outcome": UNCHANGED,
        })
        STATUS_FILE.write_text(json.dumps(status))
    except Exception:  # noqa: BLE001 - lock release must still happen
        pass
    return error


def _raise_launch_uncertain(
    lock_owner: str,
    message: str,
    *,
    via: str,
    launched_at: float,
) -> None:
    """Retain an ambiguous handoff in the lock, then stop normal cleanup."""
    try:
        _set_upgrade_lock_phase(
            lock_owner,
            "launched",
            via=via,
            launch_confirmed=False,
            launched_at=launched_at,
        )
    except Exception:  # noqa: BLE001 - the earlier attempt marker may remain
        pass
    raise UpgradeLaunchUncertain(message)


def _confirm_systemd_launch(lock_owner: str, launched_at: float) -> str:
    try:
        _set_upgrade_lock_phase(
            lock_owner,
            "launched",
            via="systemd-run",
            launch_confirmed=True,
            launched_at=launched_at,
        )
    except Exception as exc:  # the unit exists; cleanup must retain the lock
        _raise_launch_uncertain(
            lock_owner,
            f"systemd accepted the upgrade, but lock metadata could not be finalized: {exc}",
            via="systemd-run",
            launched_at=launched_at,
        )
    return "systemd-run"


#: The upgrade unit: SIGTERM reaches only the stage (KillMode=mixed), which
#: stops its current command and puts files back within five minutes; if it
#: dies anyway, OnFailure= starts the recovery unit the stage installed.
UNIT_PROPERTIES = ("KillMode=mixed", "TimeoutStopSec=300")
ON_FAILURE = "OnFailure=danbyte-upgrade-recover.service"


def _systemd_run(cmd: list[str], env: dict, extra_env: dict | None, *, on_failure: bool = True):
    argv = ["systemd-run", "--user", "--collect", "--unit", "danbyte-upgrade"]
    for prop in (*UNIT_PROPERTIES, *((ON_FAILURE,) if on_failure else ())):
        argv += ["-p", prop]
    argv += ["-p", f"WorkingDirectory={settings.BASE_DIR}"]
    argv.append(f"--setenv=DANBYTE_DIR={settings.BASE_DIR}")
    for key, value in (extra_env or {}).items():
        argv.append(f"--setenv={key}={value}")
    return subprocess.run([*argv, *cmd], capture_output=True, text=True, timeout=15, env=env)


def _property_refused(result) -> bool:
    """An older systemd that does not take OnFailure= on a transient unit
    refuses the whole call; the recovery timer covers those hosts."""
    text = f"{result.stderr or ''} {result.stdout or ''}".lower()
    return "onfailure" in text or "unknown assignment" in text or "unknown property" in text


def _launch_command(cmd: list[str], lock_owner: str, extra_env: dict | None = None) -> str:
    """Launch once as danbyte-upgrade.service and attach it to the lock.

    There is no fallback to a plain child process any more: it would run in
    the web unit's (or the auto-upgrade oneshot's) cgroup, and the stage
    stops that unit. Without the user systemd an upgrade fails visibly."""
    env = {**_systemd_env(), "DANBYTE_DIR": str(settings.BASE_DIR)}
    launched_at = time.time()
    # Record the external launcher before invoking it. If this web worker dies
    # after systemd accepts the unit but before subprocess.run returns, the next
    # worker still probes that unit instead of reclaiming a "preparing" lock.
    _set_upgrade_lock_phase(
        lock_owner,
        "launched",
        via="systemd-run",
        launch_confirmed=False,
        launched_at=launched_at,
    )
    _write_status_fields(launch_attempted=True)
    try:
        result = _systemd_run(cmd, env, extra_env)
        if result.returncode != 0 and _property_refused(result) \
                and _systemd_unit_active() is False:
            result = _systemd_run(cmd, env, extra_env, on_failure=False)
    except subprocess.TimeoutExpired:
        active = _systemd_unit_active()
        if active is True:
            return _confirm_systemd_launch(lock_owner, launched_at)
        if active is None:
            _raise_launch_uncertain(
                lock_owner,
                "systemd-run timed out and the unit state cannot be determined; "
                "the upgrade slot remains locked.",
                via="systemd-run",
                launched_at=launched_at,
            )
        raise RuntimeError("systemd-run timed out and no upgrade unit started.") from None
    except OSError as exc:
        # Nothing was started: systemd-run itself is missing.
        raise RuntimeError(
            f"systemd-run is not available ({exc}); the upgrade runs as a user "
            "systemd unit - see Getting started, Upgrading."
        ) from exc
    except Exception as exc:  # noqa: BLE001 - an unknown handoff is not retryable
        _raise_launch_uncertain(
            lock_owner,
            f"systemd-run returned an indeterminate launch result: {exc}",
            via="systemd-run",
            launched_at=launched_at,
        )
    if result.returncode == 0:
        return _confirm_systemd_launch(lock_owner, launched_at)

    active = _systemd_unit_active()
    if active is True:
        return _confirm_systemd_launch(lock_owner, launched_at)
    detail = (result.stderr or "").strip() or (result.stdout or "").strip() or "unknown error"
    if active is None:
        _raise_launch_uncertain(
            lock_owner,
            f"systemd-run failed ({detail}) and the unit state cannot be determined; "
            "the upgrade slot remains locked.",
            via="systemd-run",
            launched_at=launched_at,
        )
    raise RuntimeError(f"systemd-run could not start the upgrade: {detail}")


def _stage_env(*, trigger: str, skip_backup: bool = False, attempt: int = 1,
               fault: str = "") -> dict[str, str]:
    """What the launcher and the target's stage are told (stage API 1)."""
    env = {
        "DANBYTE_UPGRADE_TRIGGER": trigger,
        "DANBYTE_UPGRADE_ATTEMPT": str(int(attempt or 1)),
    }
    started = _read_status().get("started_at")
    if isinstance(started, (int, float)):
        env["DANBYTE_UPGRADE_STARTED_AT"] = str(int(started))
    if skip_backup and trigger != "auto":
        env["DANBYTE_SKIP_BACKUP"] = "1"
    if fault:
        env["DANBYTE_UPGRADE_TEST"] = "1"
        env["DANBYTE_UPGRADE_FAULT"] = fault
    return env


def _launch(version: str, lock_owner: str, extra_env: dict | None = None) -> str:
    """Start the git launcher in a unit that outlives every restart."""
    return _launch_command(["/bin/sh", str(UPGRADE_SCRIPT), version], lock_owner, extra_env)


def _launch_bundle(path: str, lock_owner: str, version: str | None = None,
                   extra_env: dict | None = None) -> str:
    """The same launch for the offline-bundle launcher, against a downloaded
    or uploaded tarball. With ``version`` the bundle must be that release."""
    cmd = ["/bin/sh", str(BUNDLE_SCRIPT), path]
    if version:
        cmd += ["--version", version]
    return _launch_command(cmd, lock_owner, extra_env)


def _launch_download(version: str, lock_owner: str, extra_env: dict | None = None) -> str:
    """Start the unit with the download of ``version``. The same process goes
    on as the bundle launcher, so there is one unit and one lock to watch."""
    _set_upgrade_lock_phase(lock_owner, "launching", download=True)
    return _launch_command(
        [sys.executable, str(settings.BASE_DIR / "manage.py"), "upgrade_download", version],
        lock_owner, extra_env,
    )


def _write_start_status(version: str, lock_owner: str, *, trigger: str = "button",
                        attempt: int = 1, step: str = "launching") -> None:
    started_at = time.time()
    _set_upgrade_lock_phase(
        lock_owner, "launching", status_started_at=started_at
    )
    STATUS_FILE.write_text(json.dumps({
        "state": "running", "step": step, "pct": 0,
        "version_to": version, "started_at": started_at,
        "launch_attempted": False, "stage_api": STAGE_API,
        "trigger": trigger, "attempt": int(attempt or 1),
    }))


def start_upgrade(version: str, lock_owner: str, *, trigger: str = "button",
                  skip_backup: bool = False, attempt: int = 1, fault: str = "") -> str:
    """Seed the status + launch the upgrader. Shared by the button, the
    scheduled auto-upgrade and ``manage.py start_upgrade``. Caller must hold
    the lock and have checked the target.

    A git checkout upgrades from the tag. A bundle install has no ``.git``:
    its unit downloads the release first. Either way this returns as soon as
    the unit runs."""
    git = _is_git_install()
    _write_start_status(version, lock_owner, trigger=trigger, attempt=attempt,
                        step="launching" if git else "download")
    env = _stage_env(trigger=trigger, skip_backup=skip_backup, attempt=attempt, fault=fault)
    if git:
        return _launch(version, lock_owner, env)
    return _launch_download(version, lock_owner, env)


def _store_uploaded_bundle(upload) -> None:
    with open(BUNDLE_UPLOAD, "wb") as out:
        for chunk in upload.chunks():
            out.write(chunk)


# In a container the in-app upgrade cannot complete: the web process can't
# rebuild its own image or recreate the container it runs in. Refuse with the
# host commands rather than half-apply (which strands old code against a new
# schema - the classic "is_uplink" mismatch). Bare-metal/systemd is fine.
_CONTAINER_UPGRADE_MSG = (
    "This is a container (Docker) deployment, which can't upgrade itself - a "
    "process inside a container can't rebuild its image or recreate itself. "
    "Upgrade from the host instead, with `docker compose`. The steps, with a copy of "
    "the database to go back to, are in the docs under Docker, Upgrade."
)


def _refuse_if_containerized():
    """Return a 409 Response when self-upgrade can't work here, else None."""
    from .version import self_upgrade_supported

    if self_upgrade_supported():
        return None
    return Response({"detail": _CONTAINER_UPGRADE_MSG, "deployment": "docker"},
                    status=409)


@extend_schema(
    summary="Start an upgrade to a release tag (users.manage only)",
    tags=["system"],
    request=inline_serializer(
        name="SystemUpgradeRequest",
        fields={"version": serializers.CharField(help_text="Release tag to upgrade to.")},
    ),
    responses={
        200: inline_serializer(
            name="SystemUpgradeResponse",
            fields={
                "launched": serializers.BooleanField(),
                "version": serializers.CharField(),
                "via": serializers.CharField(),
            },
        ),
        400: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="Missing or invalid version."
        ),
        403: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="users.manage permission required."
        ),
        409: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="An upgrade is already running."
        ),
        502: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="Launch failed or is uncertain."
        ),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def system_upgrade(request):
    """Kick off an upgrade to ``{version}`` (a release tag). users.manage only."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    version = text_of(request.data, "version")
    if not version:
        return Response({"detail": "version is required."}, status=400)
    if not _valid_target(version):
        return Response(
            {"detail": f"'{version}' is not a release in the configured repo."},
            status=400,
        )
    if (blocked := _refuse_if_containerized()) is not None:
        return blocked
    if not _is_git_install() and (older := _older_release(version)):
        return Response({"detail": older}, status=400)
    # Atomic single-slot lock: a second press, the timer and a terminal wait.
    lock_owner = _acquire_upgrade_lock()
    if lock_owner is None:
        return Response({"detail": "An upgrade is already running."}, status=409)
    try:
        how = start_upgrade(version, lock_owner)
    except UpgradeLaunchUncertain as exc:
        return Response({"detail": str(exc)}, status=502)
    except Exception as exc:  # noqa: BLE001 - nothing was started
        error = _record_launch_failure(exc)
        _release_upgrade_lock(lock_owner)
        return Response({"detail": error}, status=502)
    return Response({"launched": True, "version": version, "via": how})


@extend_schema(
    summary="Upgrade from an uploaded offline bundle tarball (users.manage only)",
    tags=["system"],
    request=inline_serializer(
        name="SystemUpgradeUploadRequest",
        fields={
            "bundle": serializers.FileField(
                help_text="Offline bundle produced by the release build (.tar.gz/.tgz)."
            )
        },
    ),
    responses={
        200: inline_serializer(
            name="SystemUpgradeUploadResponse",
            fields={
                "launched": serializers.BooleanField(),
                "via": serializers.CharField(),
                "file": serializers.CharField(),
            },
        ),
        400: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="Missing or invalid bundle file."
        ),
        403: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="users.manage permission required."
        ),
        409: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="An upgrade is already running."
        ),
        500: OpenApiResponse(response=OpenApiTypes.OBJECT, description="Launch failed."),
        502: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="Launch is uncertain."
        ),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def system_upgrade_upload(request):
    """Upgrade from an uploaded offline bundle (danbyte-<ver>-linux-x86_64.tar.gz).
    For tarball installs that can't `git pull`. users.manage only."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    f = request.FILES.get("bundle")
    if not f:
        return Response({"detail": "bundle file is required."}, status=400)
    if not f.name.endswith((".tar.gz", ".tgz")):
        return Response(
            {"detail": "bundle must be a .tar.gz produced by the release build."},
            status=400,
        )
    if (blocked := _refuse_if_containerized()) is not None:
        return blocked
    # Claim the slot before writing the bundle path, so two concurrent uploads
    # can't stream over the same file and both launch.
    lock_owner = _acquire_upgrade_lock()
    if lock_owner is None:
        return Response({"detail": "An upgrade is already running."}, status=409)
    try:
        _store_uploaded_bundle(f)
        # The launcher reads the real version from the bundle and replaces
        # the file name shown until then.
        _write_start_status(f.name, lock_owner, trigger="upload")
        how = _launch_bundle(str(BUNDLE_UPLOAD), lock_owner,
                             extra_env=_stage_env(trigger="upload"))
    except UpgradeLaunchUncertain as exc:
        return Response({"detail": str(exc)}, status=502)
    except Exception as exc:  # noqa: BLE001
        error = _record_launch_failure(exc)
        _release_upgrade_lock(lock_owner)
        return Response({"detail": error}, status=500)
    return Response({"launched": True, "via": how, "file": f.name})


@extend_schema(
    summary="Read the current upgrade progress status (users.manage only)",
    tags=["system"],
    request=None,
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="Upgrade status document (state, step, pct, version, error), with "
                        "`active` and `can_cancel`. While a release is downloaded, `download` "
                        "has the bytes `done` and `total`, and `retrying` when the connection "
                        "was lost.",
        ),
        403: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="users.manage permission required."
        ),
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def system_upgrade_status(request):
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    status = _settled_status()
    return Response({**status, "active": _upgrade_running(), "can_cancel": _can_cancel(status)})


def _upgrade_process_alive() -> bool:
    """True only when the lock names a process that is *verifiably* still alive.

    Used by the cancel action to refuse clearing a genuinely-running upgrade.
    Unlike ``_lock_is_active`` (which stays True under ambiguity so a second
    upgrade can't race a maybe-running one), this returns True only on a
    positive identity match - so a stuck lock left by a dead/interrupted
    upgrade is correctly reported as not-alive and can be cleared.
    """
    lock = _read_lock_unlocked()
    if lock is None:
        return False
    pids = [("child_pid", "child_pid_start")]
    if lock.get("phase") in ("preparing", "launching"):
        # Once launched, the owner is only the web worker that did it.
        pids.append(("owner_pid", "owner_pid_start"))
    for pid_key, start_key in pids:
        pid = lock.get(pid_key)
        if pid is not None and _pid_matches(pid, lock.get(start_key)) is True:
            return True
    if lock.get("via") not in (None, "detached") and _systemd_unit_active() is True:
        return True
    return False


def _cancel_download() -> bool:
    """Ask a running download to stop; False when there is none. The mark and
    the hand-over to the launcher take the same guard, so a download that was
    asked to stop never becomes an upgrade, and an upgrade is never asked."""
    with _upgrade_lock_guard():
        lock = _read_lock_unlocked()
        if lock is None or not lock.get("download") or not _download_alive(lock):
            return False
        lock["cancel"] = True
        _write_lock_unlocked(lock)
        pid = lock.get("child_pid")
        # Without a PID it is still starting, and reads the mark first.
        if pid is not None and _pid_matches(pid, lock.get("child_pid_start")) is True:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except ProcessLookupError:
                pass
    return True


def _force_clear_upgrade_lock() -> None:
    """Remove the lock + transient upgrade files regardless of owner. The
    guarded caller must first confirm no real upgrade process is alive."""
    with _upgrade_lock_guard():
        for path in (LOCK_FILE, STATUS_FILE, BUNDLE_UPLOAD, BUNDLE_PART, BUNDLE_PART_INFO):
            try:
                path.unlink()
            except OSError:
                pass


@extend_schema(
    summary="Cancel the download of a release, or clear an upgrade that was cut off "
            "(users.manage only)",
    tags=["system"],
    request=None,
    responses={
        200: inline_serializer(
            name="SystemUpgradeCancelResponse",
            fields={
                "cleared": serializers.BooleanField(),
                "had_lock": serializers.BooleanField(),
                "cancelled": serializers.BooleanField(
                    help_text="A running download was asked to stop."),
            },
        ),
        403: OpenApiResponse(
            response=OpenApiTypes.OBJECT, description="users.manage permission required."
        ),
        409: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="An upgrade process is genuinely still running.",
        ),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def system_upgrade_cancel(request):
    """Stop a download, or clear a STUCK upgrade lock. users.manage only.

    While the release is downloaded nothing has changed yet, so it can be
    stopped. Later an upgrade can't.

    Refuses (409) if an upgrade process is genuinely still alive - otherwise
    removes the lock + stale status so the next attempt isn't blocked by "An
    upgrade is already running." (A dead/interrupted upgrade, or a lock left
    un-expirable by a missing status file, is the case this fixes.)"""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    if _upgrade_unfinished():
        return Response(
            {"detail": "An interrupted upgrade has not been recovered yet. It recovers "
                       "by itself within five minutes; if it cannot (a failed database "
                       "restore), run `danbyte-admin upgrade recover` on the host."},
            status=409,
        )
    if _cancel_download():
        return Response({"cleared": True, "had_lock": True, "cancelled": True})
    if _upgrade_process_alive():
        return Response(
            {"detail": "The upgrade is running and can't be cancelled any more. "
                       "Wait until it is done."},
            status=409,
        )
    had_lock = LOCK_FILE.exists()
    _force_clear_upgrade_lock()
    return Response({"cleared": True, "had_lock": had_lock, "cancelled": False})
