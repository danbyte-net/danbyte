"""What an upgrade did to groups and permissions, in the change log.

A migration works on historical models, which send no signals: a release that
adds a verb to every grant would leave no trace. So groups and permissions are
read before the migrations run and again after, and each difference becomes an
entry by the system. A database that had none yet is a new installation, where
everything is new and nothing changed.
"""
from __future__ import annotations

import logging

from django.db import connection, transaction

logger = logging.getLogger(__name__)

_before: dict | None = None
#: Set by ``migrate`` when it filled an empty database: its groups are there
#: before the first migration runs, and nothing changed.
new_installation = False

#: Raw, because the tables may be older than the models: only what every
#: release since the first has.
_PLAIN = {
    "auth.group": "SELECT id::text, name FROM auth_group",
    "auth_api.objectpermission": (
        "SELECT id::text, name, description, enabled, object_types::text, actions::text, "
        "constraints::text FROM auth_api_objectpermission"),
}
_LINKS = {
    ("auth_api.objectpermission", "tenants"):
        "SELECT objectpermission_id::text, tenant_id::text "
        "FROM auth_api_objectpermission_tenants",
    ("auth_api.objectpermission", "sites"):
        "SELECT objectpermission_id::text, site_id::text FROM auth_api_objectpermission_sites",
    ("auth_api.objectpermission", "groups"):
        "SELECT objectpermission_id::text, group_id::text FROM auth_api_objectpermission_groups",
    ("auth_api.objectpermission", "users"):
        "SELECT objectpermission_id::text, user_id::text FROM auth_api_objectpermission_users",
}


def _read() -> dict | None:
    """``{(label, id): what it is, comparable}``; None when it can't be read."""
    try:
        with transaction.atomic(), connection.cursor() as c:
            out = {}
            for label, sql in _PLAIN.items():
                c.execute(sql)
                for row in c.fetchall():
                    out[label, row[0]] = {"row": row[1:]}
            for (label, name), sql in _LINKS.items():
                c.execute(sql)
                for pk, other in c.fetchall():
                    out[label, pk].setdefault(name, set()).add(other)
            return out
    except Exception:  # noqa: BLE001 - no such table yet: a new installation
        return None


def before(sender, **_kw) -> None:
    global _before, new_installation
    _before = None if new_installation else _read() or None
    new_installation = False


def after(sender, **_kw) -> None:
    global _before
    was, _before = _before, None
    if was is None:
        return
    now = _read()
    if now is None or now == was:
        return
    try:
        with transaction.atomic():
            _write(was, now)
    except Exception:  # noqa: BLE001 - an upgrade does not fail over its log
        logger.exception("could not log what the upgrade did to groups and permissions")


def _write(was, now) -> None:
    import json

    from core.version import system_version

    from . import access
    from .context import by_the_system

    version = system_version().get("version", "")
    with access.together(), by_the_system(f"Upgrade to {version}".strip()):
        for key, new in now.items():
            old, (label, pk) = was.get(key), key
            if old == new:
                continue
            row = access._row(label, pk)
            if row is None:
                continue
            facts = None
            if old is not None:
                # Today's facts with the columns as they were.
                facts = access._FACTS[label](row)
                if label == access.GROUP:
                    facts["name"] = old["row"][0]
                else:
                    names = ("name", "description", "enabled", "object_types", "actions",
                             "constraints")
                    for name, value in zip(names, old["row"], strict=True):
                        parsed = json.loads(value) if value and name in names[3:] else value
                        setattr(row, name, parsed)
                    then = access._FACTS[label](row)
                    for name in names:
                        facts[name] = then[name]
                    for name in ("tenants", "sites", "groups", "users"):
                        had = old.get(name, set())
                        facts[name] = [r for r in facts[name] if r["id"] in had] + [
                            {"k": name[:-1], "id": i, "n": f"#{i}"} for i in sorted(had)
                            if i not in {r["id"] for r in facts[name]}]
            access._page()[label, pk] = {"old": facts, "entry": None, "notes": {}}
            access.finish(label, pk)
