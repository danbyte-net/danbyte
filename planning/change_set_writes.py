"""Which requests a change set takes, as rules the web app can ask too.

:class:`planning.collecting.CollectMiddleware` decides on each write. A button
has to know before it is pressed, so the same decision is given to the app
(``GET /api/change-sets/types/``, ``writes``) and asked there per method and
path. ``planning/tests_change_set_writes.py`` holds the two against each other
for every route there is.
"""
from __future__ import annotations

import re
from functools import cache

from django.urls import URLResolver, get_resolver

from .change_set_types import LATER, NEVER, TAKEN

#: Lists whose many-at-once create is collected, one change each.
MANY = frozenset({"api.device", "api.cable"})

#: For an action that is not one create, edit or delete.
AT_ONCE = "This changes live data at once, so it can't go into a change set"

_GROUP = re.compile(r"\(\?P<\w+>(?:[^()]|\([^()]*\))*\)|<[^>]+>")


def template(pattern: str) -> str:
    """A route as ``/api/racks/{}/``."""
    path = _GROUP.sub("{}", pattern)
    return "/" + re.sub(r"\\Z|[\^$]", "", path).replace("\\.", ".").replace("\\-", "-")


@cache
def routes() -> tuple:
    """``(method, path, view class, action)`` of every write under /api/."""
    out = []

    def walk(patterns, before=""):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns, before + str(p.pattern))
                continue
            path = template(before + str(p.pattern))
            cls = getattr(p.callback, "cls", None)
            if cls is None or not path.startswith("/api/") or ".{}" in path:
                continue
            actions = getattr(p.callback, "actions", None)
            for method in ("post", "put", "patch", "delete"):
                if actions is not None and (
                        method not in actions or method not in cls.http_method_names):
                    continue
                if actions is None and not hasattr(cls, method):
                    continue
                out.append((method.upper(), path, cls, (actions or {}).get(method, "")))

    walk(get_resolver().url_patterns)
    return tuple(out)


@cache
def rules() -> dict:
    """``lists``: the path of each list endpoint and its type (or viewset);
    ``many``: those of :data:`MANY`; ``apart``: bulk deletes that are not the
    list's own and so not collected; ``free``: patterns of writes that are not
    collected and not refused either, being the person's own or only a
    question; ``at_once``: what to say of any other action."""
    from .collecting import _ASKS, _OWN

    lists, many, apart = {}, [], []
    for method, path, cls, action in routes():
        if method == "POST" and path.endswith("/bulk-delete/") and action != "bulk_delete":
            apart.append(path)  # a view of its own, not the list's
        if action not in ("create", "partial_update", "destroy") or (
                path.startswith("/api/plugins/")):  # a plugin's own types: not taken
            continue
        model = getattr(getattr(cls, "queryset", None), "model", None)
        label = model._meta.label_lower if model is not None else cls.__name__
        base = path.removesuffix("{}/")
        lists.setdefault(base, label)
        if label in MANY and base not in many:
            many.append(base)
    return {"lists": lists, "many": many, "apart": apart,
            "free": [_OWN.pattern, _ASKS.pattern],
            "at_once": AT_ONCE}


def why_not(method: str, path: str) -> str:
    """Why a set does not take this write, or "". The app has the same
    (``whyWrite`` in lib/change-set.ts)."""
    r = rules()
    path = path.split("?")[0].replace("{}", "00000000-0000-0000-0000-000000000000")
    if any(re.match(free, path) for free in r["free"]):
        return ""
    base = max((b for b in r["lists"] if path.startswith(b)), key=len, default="")
    if not base:
        return AT_ONCE
    label, rest = r["lists"][base], path[len(base):]
    if label not in TAKEN:
        return NEVER.get(label) or LATER.get(label) or AT_ONCE
    if method == "POST":
        ok = rest == "" or rest == "bulk-delete/" and path not in r["apart"] or rest == "bulk-create/" and base in r["many"]
    else:
        ok = re.fullmatch(r"[^/]+/", rest) is not None
    return "" if ok else AT_ONCE
