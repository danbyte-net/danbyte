"""What's new: the highlights of the releases a user has not seen yet.

Content ships with the code, so it works offline: one JSON file per release
in this folder, ``<version>.json`` (``0.21.0.json``), with pictures under
``frontend/public/whats-new/<version>/``. See docs/features/whats-new.md for
the format.

Versions are compared as releases. A dev or pre-release build counts as the
release it leads to (``0.21.0-dev3`` is ``0.21.0``, via
:func:`core.version.release_core`), so the 0.21.0 highlights show on every
0.21.0-devN build and a user who saw them there is not shown them again on
0.21.0. Files are keyed by final releases only.

Per user, ``UserProfile.prefs["whats_new"] = {"seen": "<release>", "muted":
bool}``. Rules:

* Pending: every release with a file newer than ``seen`` and not newer than
  the running release, newest first.
* A user with no ``seen`` yet starts from the newest release that had first
  run here (``DeploymentSettings.version_first_seen``) before they joined:
  someone who joined after the running release first ran is marked seen
  silently, someone who joined before an upgrade sees what it brought.
* Nothing pending but ``seen`` behind (a release without a file): ``seen``
  moves up silently.
* ``seen`` only ever moves forward, so a downgrade shows nothing and keeps it.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from ..version import compare_versions, release_core, system_version

log = logging.getLogger(__name__)

CONTENT_DIR = Path(__file__).resolve().parent
#: Where a release's pictures live, relative to the repo root.
IMAGE_ROOT = Path("frontend") / "public" / "whats-new"
MAX_IMAGES = 6
AUDIENCES = ("all", "admin")

_RELEASE = re.compile(r"^\d+\.\d+\.\d+$")
_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.webp$")


class WhatsNewError(ValueError):
    """A release file that does not follow the format."""


@dataclass(frozen=True)
class Item:
    title: str
    body: str
    to: str = ""
    docs: str = ""
    image: str = ""
    audience: str = "all"


@dataclass(frozen=True)
class Release:
    version: str
    date: str
    title: str
    items: tuple[Item, ...] = field(default_factory=tuple)

    def as_dict(self, admin: bool, release_url: str | None) -> dict:
        return {
            "version": self.version,
            "date": self.date,
            "title": self.title,
            "release_url": release_url,
            "items": [
                {
                    "title": i.title,
                    "body": i.body,
                    "to": i.to or None,
                    "docs": i.docs or None,
                    "image": f"/whats-new/{self.version}/{i.image}" if i.image else None,
                    "audience": i.audience,
                }
                for i in self.items
                if admin or i.audience == "all"
            ],
        }


def _text(raw: dict, key: str, where: str, *, required: bool = False) -> str:
    value = raw.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise WhatsNewError(f"{where}: {key} must be a string")
    value = value.strip()
    if required and not value:
        raise WhatsNewError(f"{where}: {key} is required")
    return value


def parse_release(raw, name: str = "") -> Release:
    """One release file's JSON as a :class:`Release`, or :class:`WhatsNewError`."""
    where = name or "release"
    if not isinstance(raw, dict):
        raise WhatsNewError(f"{where}: expected an object")
    unknown = set(raw) - {"version", "date", "title", "items"}
    if unknown:
        raise WhatsNewError(f"{where}: unknown keys {sorted(unknown)}")
    version = _text(raw, "version", where, required=True)
    if not _RELEASE.match(version):
        raise WhatsNewError(f"{where}: version must be a release like 0.21.0")
    if name and Path(name).stem != version:
        raise WhatsNewError(f"{where}: file name must be {version}.json")
    day = _text(raw, "date", where, required=True)
    try:
        date.fromisoformat(day)
    except ValueError:
        raise WhatsNewError(f"{where}: date must be YYYY-MM-DD") from None
    title = _text(raw, "title", where)
    items_raw = raw.get("items")
    if not isinstance(items_raw, list) or not items_raw:
        raise WhatsNewError(f"{where}: items must be a non-empty list")
    items = []
    for n, it in enumerate(items_raw, 1):
        at = f"{where} item {n}"
        if not isinstance(it, dict):
            raise WhatsNewError(f"{at}: expected an object")
        unknown = set(it) - {"title", "body", "to", "docs", "image", "audience"}
        if unknown:
            raise WhatsNewError(f"{at}: unknown keys {sorted(unknown)}")
        to = _text(it, "to", at)
        if to and (not to.startswith("/") or to.startswith("//")):
            raise WhatsNewError(f"{at}: to must be an app path starting with /")
        docs = _text(it, "docs", at)
        if docs and (docs.startswith("/") or "://" in docs or ".." in docs):
            raise WhatsNewError(f"{at}: docs must be a docs path like features/whats-new/")
        image = _text(it, "image", at)
        if image and not _IMAGE.match(image):
            raise WhatsNewError(f"{at}: image must be a .webp file name")
        audience = _text(it, "audience", at) or "all"
        if audience not in AUDIENCES:
            raise WhatsNewError(f"{at}: audience must be all or admin")
        items.append(Item(
            title=_text(it, "title", at, required=True),
            body=_text(it, "body", at, required=True),
            to=to, docs=docs, image=image, audience=audience,
        ))
    if sum(1 for i in items if i.image) > MAX_IMAGES:
        raise WhatsNewError(f"{where}: at most {MAX_IMAGES} images a release")
    return Release(version=version, date=day, title=title, items=tuple(items))


def load_strict(folder: Path = CONTENT_DIR) -> list[Release]:
    """Every release file in ``folder``, newest first. Raises on the first
    bad file or a version shipped twice - the test runs this."""
    releases: dict[str, Release] = {}
    for path in sorted(folder.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise WhatsNewError(f"{path.name}: {exc}") from None
        rel = parse_release(raw, path.name)
        if rel.version in releases:
            raise WhatsNewError(f"{path.name}: version {rel.version} shipped twice")
        releases[rel.version] = rel
    return sorted(releases.values(), key=_release_key, reverse=True)


def _release_key(rel: Release):
    from functools import cmp_to_key

    return cmp_to_key(compare_versions)(rel.version)


@lru_cache(maxsize=1)
def releases() -> tuple[Release, ...]:
    """The shipped releases, newest first. A broken file is logged and the
    feature shows nothing rather than failing a request."""
    try:
        return tuple(load_strict())
    except WhatsNewError as exc:
        log.error("What's new content does not load: %s", exc)
        return ()


def current_release(version: str | None = None) -> str:
    """The release the running build counts as: ``0.21.0`` on 0.21.0-dev3."""
    return release_core(version or system_version()["version"])


def is_after(a: str, b: str | None) -> bool:
    """Release ``a`` is newer than ``b`` (``None``: before every release)."""
    return b is None or compare_versions(release_core(a), release_core(b)) > 0


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        from django.utils import timezone

        when = timezone.make_aware(when)
    return when


def record_first_run(version: str | None = None, using: str = "default") -> bool:
    """Note when the running release first ran on this install. One write per
    release, never on a release already recorded. Creates the settings row on
    a fresh database (its defaults record the release). True when it wrote."""
    from django.db import transaction
    from django.utils import timezone

    from ..models import DeploymentSettings

    release = current_release(version)
    if not _RELEASE.match(release):
        return False
    with transaction.atomic(using=using):
        dep = DeploymentSettings.objects.using(using).select_for_update().filter(pk=1).first()
        if dep is None:
            DeploymentSettings.load()
            return True
        seen = dict(dep.version_first_seen or {})
        if release in seen:
            return False
        seen[release] = timezone.now().isoformat()
        DeploymentSettings.objects.using(using).filter(pk=1).update(version_first_seen=seen)
        return True


def record_after_migrate(sender, using="default", apps=None, **kwargs):
    """post_migrate: record the running release. Only when the migrated state
    has the field (a migrate back to before it leaves the table alone)."""
    from django.apps import apps as global_apps
    from django.db import DatabaseError

    try:
        model = (apps or global_apps).get_model("core", "DeploymentSettings")
        model._meta.get_field("version_first_seen")
    except Exception:  # noqa: BLE001 - LookupError / FieldDoesNotExist
        return
    try:
        record_first_run(using=using)
    except DatabaseError as exc:
        log.warning("Could not record the first run of this release: %s", exc)


def baseline(first_seen: dict, joined: datetime | None) -> str | None:
    """The newest release that had first run before ``joined``: what a user
    with no ``seen`` yet already had when they came. ``None``: they joined
    before every recorded release."""
    best = None
    for rel, when in (first_seen or {}).items():
        t = _parse_time(when)
        if t is None or not _RELEASE.match(str(rel)):
            continue
        if joined is not None and t <= joined and is_after(rel, best):
            best = rel
    return best


def _user_state(profile) -> dict:
    raw = (profile.prefs or {}).get("whats_new")
    return dict(raw) if isinstance(raw, dict) else {}


def _valid_seen(value) -> str | None:
    return value if isinstance(value, str) and _RELEASE.match(value) else None


def _write_state(user, **changes) -> dict:
    """Merge ``changes`` into the user's whats_new prefs under a row lock, so
    a concurrent prefs save is not lost. ``seen`` only moves forward."""
    from django.db import transaction

    from auth_api.models import UserProfile

    with transaction.atomic():
        prof, _ = UserProfile.objects.get_or_create(user=user)
        prof = UserProfile.objects.select_for_update().get(pk=prof.pk)
        prefs = dict(prof.prefs or {})
        state = _user_state(prof)
        if "seen" in changes:
            new, old = changes.pop("seen"), _valid_seen(state.get("seen"))
            if old is None or is_after(new, old):
                state["seen"] = new
        state.update(changes)
        prefs["whats_new"] = state
        prof.prefs = prefs
        prof.save(update_fields=["prefs"])
    return state


def release_url(dep, version: str) -> str | None:
    """The release's page on the configured release repo; ``None`` when the
    install is offline (the airgap switch)."""
    from ..version import DEFAULT_RELEASE_REPO

    if dep.disable_update_check:
        return None
    repo = (dep.release_repo_url or DEFAULT_RELEASE_REPO).strip().rstrip("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    if not repo.startswith(("https://", "http://")):
        return None
    return f"{repo}/releases/tag/v{version}"


def state_for(user, *, admin: bool = False, version: str | None = None) -> dict:
    """What the dialog needs for ``user``. Records the running release when
    migrate did not, and moves ``seen`` up silently when nothing is new to
    them - so it writes at most once per release per user."""
    from auth_api.models import UserProfile

    from ..models import DeploymentSettings

    current = current_release(version)
    dep = DeploymentSettings.load()
    if _RELEASE.match(current) and current not in (dep.version_first_seen or {}):
        record_first_run(version)
        dep.refresh_from_db(fields=["version_first_seen"])

    prof, _ = UserProfile.objects.get_or_create(user=user)
    state = _user_state(prof)
    seen = _valid_seen(state.get("seen"))
    since = seen if seen is not None else baseline(dep.version_first_seen, user.date_joined)

    shipped = [r for r in releases() if not is_after(r.version, current)]

    def visible(rel: Release) -> bool:
        return admin or any(i.audience == "all" for i in rel.items)

    pending = [r for r in shipped if is_after(r.version, since) and visible(r)]
    if not pending and _RELEASE.match(current) and is_after(current, seen):
        state = _write_state(user, seen=current)
        seen = _valid_seen(state.get("seen"))
    return {
        "current": current,
        "seen": seen,
        "muted": bool(state.get("muted")),
        "enabled": bool(dep.whats_new_enabled),
        "pending": [r.as_dict(admin, release_url(dep, r.version)) for r in pending],
        "history": [r.as_dict(admin, release_url(dep, r.version))
                    for r in shipped if visible(r)],
    }


def mark_seen(user, *, muted: bool | None = None, advance: bool = True,
              version: str | None = None) -> None:
    """Closing the dialog: ``seen`` moves up to the running release (never
    back), and ``muted`` is stored when given."""
    changes: dict = {}
    current = current_release(version)
    if advance and _RELEASE.match(current):
        changes["seen"] = current
    if muted is not None:
        changes["muted"] = bool(muted)
    if changes:
        _write_state(user, **changes)
