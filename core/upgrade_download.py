"""The download of a release on a bundle install.

It runs as the first part of ``danbyte-upgrade.service`` (``manage.py
upgrade_download``, started by ``core.upgrade.start_upgrade``), never in a web
request: a bundle is some 500 MB, and gunicorn ends a request after a minute.
When the file is complete and its SHA-256 is the published one, the process
hands over to ``scripts/danbyte-upgrade-bundle.sh``.

There is no limit on the total time, only on silence. A connection that drops
is made again and goes on where it stopped, when the server can do that and
the file is still the same one. Nothing on the installation has changed until
the launcher runs, so the download can be cancelled, killed and tried again.

The token for a private repository is read from the database here and never
leaves this process: it is on no command line, in no file and in no log. httpx
drops it when a server redirects to another host.
"""
from __future__ import annotations

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import time
from pathlib import Path

import httpx

from . import upgrade

log = logging.getLogger(__name__)

#: No data for this long is a lost connection.
SILENCE_SECONDS = 60
TIMEOUT = httpx.Timeout(SILENCE_SECONDS, connect=20)
#: The pauses before each new try. The count starts again once a try got
#: further than the ones before it, by at least STEP bytes.
RETRY_WAITS = (2, 5, 10, 20, 30)
STEP = 1 << 20
#: The status is written at most this often.
STATUS_SECONDS = 1.0
#: The part of the progress bar the download fills; the launcher and the stage
#: share the rest (DANBYTE_UPGRADE_PCT_BASE, scripts/upgrade/lib.sh).
PCT_SHARE = 30
#: Unpacked, a bundle is about three times its archive (the launcher's rule).
UNPACKED = 3


class DownloadError(RuntimeError):
    """Why the download failed, in words for the administrator."""


class Cancelled(Exception):
    """An administrator pressed Cancel."""


class Stopped(Exception):
    """SIGTERM: the unit was stopped, or the server shuts down."""


class _Again(Exception):
    """This try failed; the next one may work."""


class _Changed(Exception):
    """The file is not the one the release listed a moment ago."""


def size_text(n: float) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{max(1, round(n / 1e6))} MB"


# ── where the file is ────────────────────────────────────────────────────────


def _source() -> tuple[str, str]:
    """The repository and its token."""
    from .deployment import DeploymentSettings
    from .version import DEFAULT_RELEASE_REPO

    dep = DeploymentSettings.load()
    if dep.disable_update_check:
        raise DownloadError("This server is set to have no internet access. "
                            "Upgrade with a release bundle.")
    return (dep.release_repo_url or DEFAULT_RELEASE_REPO,
            (dep.secrets or {}).get("release_repo_token", ""))


def _headers(url: str, token: str) -> dict[str, str]:
    from .github import API

    if token and url.startswith(f"{API}/"):
        return {"Authorization": f"Bearer {token}", "Accept": "application/octet-stream"}
    return {}


def _refused(code: int) -> str:
    if code in (401, 403):
        return f"The release source refused the download (HTTP {code}). Check the GitHub token."
    if code == 404:
        return "The release source does not have the file (HTTP 404)."
    return f"The release source answered with an error (HTTP {code})."


def _reason(exc: Exception) -> str:
    if isinstance(exc, httpx.ReadTimeout):
        return f"The server sent no data for {TIMEOUT.read:g} seconds."
    if isinstance(exc, httpx.ConnectTimeout):
        return "The release source does not answer."
    if isinstance(exc, httpx.ConnectError):
        return f"No connection to the release source: {exc}"
    if isinstance(exc, _Again):
        return str(exc)
    return "The connection was lost."


def _small(call):
    """A short request, tried again when the connection fails."""
    for wait in (*RETRY_WAITS[:3], None):
        try:
            return call()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code < 500 and exc.response.status_code != 429:
                raise DownloadError(_refused(exc.response.status_code)) from exc
            failure: Exception = _Again(_refused(exc.response.status_code))
        except httpx.TransportError as exc:
            failure = exc
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
            raise DownloadError(f"The release could not be read: {exc}") from exc
        if wait is None:
            raise DownloadError(_reason(failure)) from failure
        time.sleep(wait)


def _find(client: httpx.Client, version: str) -> dict:
    """The bundle of ``version``: name, url, size, and its published SHA-256."""
    from .github import release_assets

    repo, token = _source()
    assets = _small(lambda: release_assets(repo, version, token, client=client))
    if not assets:
        raise DownloadError(f"{version} is not a release in {repo}, or it has no files yet.")
    name = next((n for n in assets if n.endswith(".tar.gz")), None)
    if not name:
        raise DownloadError(f"Release {version} has no bundle to download.")
    checksum = assets.get(f"{name}.sha256")
    if checksum is None:
        raise DownloadError(f"Release {version} has no published checksum. "
                            "Danbyte does not install a file it can't check.")

    def published():
        r = client.get(checksum["url"], headers=_headers(checksum["url"], token))
        r.raise_for_status()
        return r.text

    words = _small(published).split()
    if not words or not re.fullmatch(r"[0-9a-fA-F]{64}", words[0]):
        raise DownloadError(f"The published checksum of release {version} can't be read. "
                            "Danbyte does not install a file it can't check.")
    if not assets[name]["size"]:
        raise DownloadError(f"The bundle of release {version} is empty.")
    return {"version": version, "name": name, "size": assets[name]["size"],
            "sha256": words[0].lower(), "url": assets[name]["url"],
            "headers": _headers(assets[name]["url"], token)}


# ── the partial file ─────────────────────────────────────────────────────────


def _drop_part() -> None:
    upgrade.BUNDLE_PART.unlink(missing_ok=True)
    upgrade.BUNDLE_PART_INFO.unlink(missing_ok=True)


def _part_size() -> int:
    try:
        return upgrade.BUNDLE_PART.stat().st_size
    except OSError:
        return 0


def _part_info(want: dict) -> str:
    """The validator (ETag or date) of the partial file when it belongs to
    ``want`` and can be continued, else ""."""
    try:
        info = json.loads(upgrade.BUNDLE_PART_INFO.read_text())
        same = all(info[k] == want[k] for k in ("version", "name", "size", "sha256"))
        return str(info["validator"]) if same else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _validator(resp: httpx.Response) -> str:
    """What If-Range can compare. A weak ETag does not promise the same bytes."""
    etag = resp.headers.get("ETag", "")
    if etag and not etag.startswith("W/"):
        return etag
    return resp.headers.get("Last-Modified", "")


def _sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _check_space(size: int, have: int) -> None:
    need = size - have + size * UNPACKED
    free = shutil.disk_usage(upgrade.BUNDLE_PART.parent).free
    if free < need:
        raise DownloadError(
            f"Not enough free disk space: {size_text(free)} free, {size_text(need)} needed to "
            "download and unpack the release.")


# ── the transfer ─────────────────────────────────────────────────────────────


def _try_once(client: httpx.Client, want: dict, progress) -> None:
    """One request for the rest of the file, appended to the partial one."""
    size, part = want["size"], upgrade.BUNDLE_PART
    validator = _part_info(want)
    done = _part_size() if validator else 0
    if done == size:
        return
    if done > size or not done:
        _drop_part()
        done = 0
    headers = {**want["headers"], "Accept-Encoding": "identity"}
    if done:
        headers |= {"Range": f"bytes={done}-", "If-Range": validator}
    with client.stream("GET", want["url"], headers=headers) as resp:
        code = resp.status_code
        if code == 206 and done:
            if resp.headers.get("Content-Range", "").replace(" ", "") != \
                    f"bytes{done}-{size - 1}/{size}":
                _drop_part()
                raise _Again("The server sent another part of the file than asked for.")
        elif code == 200:
            # From the start: a first try, a server without Range, or
            # another file under the same name.
            _drop_part()
            done = 0
            upgrade.BUNDLE_PART_INFO.write_text(json.dumps(
                {k: want[k] for k in ("version", "name", "size", "sha256")}
                | {"validator": _validator(resp)}))
        elif code in (206, 416):
            _drop_part()
            raise _Again("The server could not continue the download.")
        elif code == 429 or code >= 500:
            raise _Again(_refused(code))
        else:
            raise DownloadError(_refused(code))
        with open(part, "ab") as out:
            for chunk in resp.iter_raw():
                done += len(chunk)
                if done > size:
                    raise _Changed
                out.write(chunk)
                progress(done, size)
    if done != size:
        raise _Changed


def _transfer(client: httpx.Client, want: dict, progress) -> None:
    best, failures = _part_size() if _part_info(want) else 0, 0
    while True:
        try:
            return _try_once(client, want, progress)
        except (httpx.TransportError, _Again) as exc:
            failure = exc
        except httpx.HTTPError as exc:
            raise DownloadError(f"The download failed: {exc}") from exc
        except OSError as exc:
            if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                _drop_part()
                raise DownloadError("The disk became full during the download.") from exc
            raise DownloadError(f"The file could not be written: {exc.strerror}") from exc
        done = _part_size()
        if done >= best + STEP:
            best, failures = done, 0
        if failures == len(RETRY_WAITS):
            raise DownloadError(_reason(failure)) from failure
        log.warning("download interrupted at %s of %s bytes, trying again: %r",
                    done, want["size"], failure)
        progress(done, want["size"], retrying=True)
        time.sleep(RETRY_WAITS[failures])
        failures += 1


def fetch(version: str, progress) -> Path:
    """Download the bundle of ``version`` and check it. Returns its path."""
    if older := upgrade._older_release(version):
        raise DownloadError(older)
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
            for _ in range(3):
                want = _find(client, version)
                if upgrade.BUNDLE_UPLOAD.is_file():
                    # Kept from an upgrade that failed: no need to load it again.
                    if upgrade.BUNDLE_UPLOAD.stat().st_size == want["size"] \
                            and _sha256(upgrade.BUNDLE_UPLOAD) == want["sha256"]:
                        return upgrade.BUNDLE_UPLOAD
                    upgrade.BUNDLE_UPLOAD.unlink()
                if not _part_info(want):
                    _drop_part()
                _check_space(want["size"], _part_size())
                progress(_part_size(), want["size"], force=True)
                try:
                    _transfer(client, want, progress)
                except _Changed:
                    _drop_part()
                    continue
                if _sha256(upgrade.BUNDLE_PART) != want["sha256"]:
                    _drop_part()
                    raise DownloadError("The downloaded file is damaged: its checksum is not the "
                                        "published one.")
                progress(want["size"], want["size"], force=True)
                os.replace(upgrade.BUNDLE_PART, upgrade.BUNDLE_UPLOAD)
                upgrade.BUNDLE_PART_INFO.unlink(missing_ok=True)
                return upgrade.BUNDLE_UPLOAD
        raise DownloadError("The release file keeps changing on the server.")
    finally:
        # Kept only while the next try can go on from it.
        try:
            keep = json.loads(upgrade.BUNDLE_PART_INFO.read_text()).get("validator")
        except (OSError, ValueError, AttributeError):
            keep = ""
        if not keep or not _part_size():
            _drop_part()


# ── the process ──────────────────────────────────────────────────────────────


class Progress:
    """Writes the bytes into the status document, about once a second."""

    def __init__(self):
        self.written = 0.0
        self.pct = 0

    def __call__(self, done: int, total: int, *, retrying: bool = False, force: bool = False):
        now = time.monotonic()
        if not (force or retrying) and now - self.written < STATUS_SECONDS:
            return
        self.written = now
        # A download that starts over does not take the bar back.
        self.pct = max(self.pct, min(PCT_SHARE, done * PCT_SHARE // total))
        upgrade._write_status_fields(pct=self.pct, download={
            "done": done, "total": total, "retrying": retrying})


def _claim() -> str:
    """Take over the lock the launch left for this process."""
    with upgrade._upgrade_lock_guard():
        lock = upgrade._read_lock_unlocked()
        if lock is None or not lock.get("download") or lock.get("child_pid") is not None:
            raise SystemExit("Nothing asked for a download. Start an upgrade with: "
                             "danbyte upgrade online")
        pid = os.getpid()
        lock.update(child_pid=pid, child_pid_start=upgrade._process_identity(pid)[1])
        upgrade._write_lock_unlocked(lock)
        return lock["owner"]


def _raise_if_cancelled(owner: str) -> None:
    lock = upgrade._read_lock_unlocked()
    if lock is None or lock.get("owner") != owner:
        raise Stopped
    if lock.get("cancel"):
        raise Cancelled


def _hand_over(owner: str) -> None:
    """From here on it is an upgrade, which can't be cancelled."""
    with upgrade._upgrade_lock_guard():
        _raise_if_cancelled(owner)
        lock = upgrade._read_lock_unlocked()
        lock["download"] = False
        upgrade._write_lock_unlocked(lock)


def _was_cancelled(owner: str) -> bool:
    with upgrade._upgrade_lock_guard():
        try:
            _raise_if_cancelled(owner)
        except Cancelled:
            return True
        except Stopped:
            pass
    return False


def _end(owner: str, error: str, **fields) -> None:
    from danbyte import __version__

    upgrade._write_status_fields(**{
        "state": "failed", "step": "download", "error": error, "version_from": __version__,
        "finished_at": time.time(), "retryable": True, "outcome": upgrade.UNCHANGED, **fields})
    # The launch writes into the lock once systemd-run returns; let it.
    for _ in range(100):
        with upgrade._upgrade_lock_guard():
            lock = upgrade._read_lock_unlocked()
        if lock is None or lock.get("owner") != owner or lock.get("launch_confirmed"):
            break
        time.sleep(0.1)
    upgrade._release_upgrade_lock(owner)


def run(version: str) -> Path | None:
    """Download ``version`` for the upgrade that holds the lock. Returns the
    bundle, or None when it ended here; the status says how."""
    from danbyte import __version__

    def stop(*_):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise Stopped

    owner = ""
    before = signal.signal(signal.SIGTERM, stop)
    try:
        owner = _claim()
        with upgrade._upgrade_lock_guard():
            _raise_if_cancelled(owner)
        upgrade._write_status_fields(version_from=__version__, kind="bundle")
        path = fetch(version, Progress())
        _hand_over(owner)
        return path
    except (Cancelled, Stopped) as exc:
        if isinstance(exc, Cancelled) or _was_cancelled(owner):
            _drop_part()
            # Not tried again by the timer: somebody decided this.
            _end(owner, "The download was cancelled.", cancelled=True, retryable=False)
        else:
            _end(owner, "The download stopped.")
    except (DownloadError, OSError) as exc:
        log.warning("the release could not be downloaded: %s", exc)
        _end(owner, upgrade._launch_error(exc))
    except Exception as exc:  # noqa: BLE001 - the status must say that it ended
        _end(owner, upgrade._launch_error(exc))
    finally:
        signal.signal(signal.SIGTERM, before)
    return None
