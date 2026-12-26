"""Ephemeral collaborative presence - who is viewing/editing an object.

Backed by Redis (already running for RQ + the Django cache) with a short TTL so a
user's presence auto-expires when they navigate away - no cleanup job, no stale
rows. Strictly best-effort: any Redis failure degrades to "nobody else here"
rather than breaking the page.

Storage: one Redis HASH per object, ``danbyte:presence:<tenant>:<type>:<id>``,
one field per open page, ``<user id>:<client>``, value = JSON ``{name, mode,
avatar, since, ts}``. :func:`present` folds a person's pages into one entry:
editing wins, and closing one page leaves the others standing. A whole-key
EXPIRE self-cleans empty objects; per-field staleness is evicted on read.

Beside it, ``danbyte:presence-saved:…`` keeps the last save made while somebody
else had the object open, so their page can say so.
"""
from __future__ import annotations

import hashlib
import json
import time

# A heartbeat older than this means the page is gone. A browser slows the
# timers of a background tab to one a minute, so anything below that dropped
# people who only looked at another tab.
SOFT_TTL = 75
HARD_TTL = 120  # whole-key expiry so an abandoned object self-cleans
SAVED_TTL = 900


def _conn():
    from django_redis import get_redis_connection

    return get_redis_connection("default")


def _key(tenant_id, object_type: str, object_id: str) -> str:
    return f"danbyte:presence:{tenant_id}:{object_type}:{object_id}"


def _saved_key(tenant_id, object_type: str, object_id: str) -> str:
    return f"danbyte:presence-saved:{tenant_id}:{object_type}:{object_id}"


def group_name(tenant_id, object_type: str, object_id: str) -> str:
    """The channel group of everyone with this object open. Hashed: Channels
    caps group names at about a hundred characters."""
    return "presence_" + hashlib.md5(
        f"{tenant_id}:{object_type}:{object_id}".encode()
    ).hexdigest()


def _field(user_id, client: str) -> str:
    return f"{user_id}:{client}"


def _load(val) -> dict | None:
    try:
        data = json.loads(val)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def heartbeat(tenant_id, object_type, object_id, *, user_id, name, mode,
              avatar=None, client="") -> None:
    """Record/refresh one open page of this user on an object. ``client``
    tells their pages apart. Best-effort."""
    try:
        conn = _conn()
        key, field = _key(tenant_id, object_type, object_id), _field(user_id, client)
        now = time.time()
        old = _load(conn.hget(key, field)) or {}
        since = now
        if old.get("mode") == mode and now - float(old.get("ts") or 0) <= SOFT_TTL:
            since = old.get("since") or now
        conn.hset(key, field, json.dumps({
            "name": name, "mode": mode, "avatar": avatar, "since": since, "ts": now,
        }))
        conn.expire(key, HARD_TTL)
    except Exception:  # noqa: BLE001 - never break the request path
        pass


def leave(tenant_id, object_type, object_id, *, user_id, client="") -> None:
    """Drop one open page of this user (called on unmount). Best-effort."""
    try:
        _conn().hdel(_key(tenant_id, object_type, object_id), _field(user_id, client))
    except Exception:  # noqa: BLE001
        pass


def _pages(tenant_id, object_type, object_id) -> list[tuple[str, dict]]:
    """``(user id, entry)`` per open page with a fresh heartbeat."""
    try:
        conn = _conn()
        key = _key(tenant_id, object_type, object_id)
        raw = conn.hgetall(key)
    except Exception:  # noqa: BLE001
        return []
    now = time.time()
    out, stale = [], []
    for field, val in (raw or {}).items():
        name = field.decode() if isinstance(field, bytes) else field
        data = _load(val)
        if data is None or now - float(data.get("ts") or 0) > SOFT_TTL:
            stale.append(name)
            continue
        out.append((name.split(":", 1)[0], data))
    if stale:
        try:
            conn.hdel(key, *stale)
        except Exception:  # noqa: BLE001
            pass
    return out


def present(tenant_id, object_type, object_id, *, exclude_user_id=None) -> list[dict]:
    """The people currently on an object, one entry each, editing first.
    Returns ``[]`` on any Redis problem."""
    people: dict[str, dict] = {}
    for uid, data in _pages(tenant_id, object_type, object_id):
        if exclude_user_id is not None and uid == str(exclude_user_id):
            continue
        entry = {
            "user_id": uid,
            "name": data.get("name") or "Someone",
            "mode": "editing" if data.get("mode") == "editing" else "viewing",
            "avatar": data.get("avatar"),
            "since": data.get("since") or data.get("ts"),
        }
        seen = people.get(uid)
        # "editing" sorts before "viewing"; of two pages alike, the older.
        if seen is None or (entry["mode"], entry["since"]) < (seen["mode"], seen["since"]):
            people[uid] = entry
    return sorted(people.values(), key=lambda p: (p["mode"] != "editing", p["name"].lower()))


def note_saved(tenant_id, object_type, object_id, *, user_id, version) -> bool:
    """Remember that ``user_id`` just saved the object, for the other pages
    that have it open. False, and nothing is kept, when there are none."""
    pages = _pages(tenant_id, object_type, object_id)
    others = [uid for uid, _ in pages if uid != str(user_id)]
    if not others and len(pages) < 2:
        return False
    try:
        _conn().set(
            _saved_key(tenant_id, object_type, object_id),
            json.dumps({"user_id": str(user_id), "at": time.time(), "version": version}),
            ex=SAVED_TTL,
        )
    except Exception:  # noqa: BLE001
        return False
    return True


def last_saved(tenant_id, object_type, object_id) -> dict | None:
    """``{"user_id", "at", "version"}`` of :func:`note_saved`, or None."""
    try:
        return _load(_conn().get(_saved_key(tenant_id, object_type, object_id)))
    except Exception:  # noqa: BLE001
        return None
