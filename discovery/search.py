"""Programs, packages and Windows updates in the global search.

What a read found is no object of its own, and there is far too much of it for the
search index: thousands of rows per host. So the search asks here and gets one hit
per name, with the number of hosts, that opens the hosts that have it.

The names come from ``discovery.package_names``, and hosts are counted only for the
hits on the page, so a key press costs about the same for ten hosts and for five
thousand. Like the packages of a host: hosts the caller may view, and
``installedsoftware`` view. A name that is only on other hosts is no hit.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from django.db import connection
from django.db.models import Count, Exists, OuterRef
from django.db.models.functions import Coalesce

from api.search_index import fold
from auth_api import rbac

from . import gate, windows_updates
from .api import _visible_hosts_q
from .models import HostPackage, HostUpdate, PackageName
from .updates_api import _at_site, windows_hosts

PROGRAM, PACKAGE, UPDATE = "program", "package", "windowsupdate"
LABELS = {PROGRAM: "Program", PACKAGE: "Package", UPDATE: "Windows update"}
#: What ``type:`` may say for each.
TYPES = {"program": PROGRAM, "programs": PROGRAM, "package": PACKAGE, "packages": PACKAGE,
         "windowsupdate": UPDATE, "windowsupdates": UPDATE, "kb": UPDATE}

#: Names looked at before the rights, and hits given back.
CANDIDATES = 300
MAX_HITS = 50
MAX_WORDS = 8

# The points of the search index (``api.search_views``) without the weight of a
# type: at the same match an object of Danbyte's own comes first.
_NAMES = """
SELECT name, windows,
       (CASE WHEN folded = %(q)s THEN 4.0
             WHEN folded LIKE %(prefix)s THEN 3.0
             WHEN folded LIKE %(word)s THEN 2.5
             WHEN folded LIKE %(sub)s THEN 2.0
             ELSE 1.0 END) + similarity(folded, %(q)s) AS score
FROM discovery_packagename
WHERE tenant_id = %(tenant)s AND folded LIKE ALL(%(words)s) {kind}
ORDER BY score DESC, name LIMIT %(limit)s
"""

_KB_START = re.compile(r"^KB\d{2,8}$")
_WHOLE = re.compile(r"^((KB)?\d{6,8}|\d{4,6}\.\d{1,7})$")
#: ``10.0.0.`` is an address, not a part of a version.
_ADDRESS = re.compile(r"^[0-9a-f]*[.:/][0-9a-f.:/]*$")
_HOST = Coalesce("device_id", "virtual_machine_id")


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _hosts(request, tenant, model):
    return _at_site(request, model.objects.filter(_visible_hosts_q(request, tenant),
                                                  tenant=tenant))


def packages_of(request, tenant):
    """The current packages of the hosts the caller may view."""
    return _hosts(request, tenant, HostPackage).filter(removed_at__isnull=True)


def hits(request, tenant, q: str, types: set[str]) -> list[dict]:
    """Rows for ``api.search_views``. ``types`` empty is all."""
    q = " ".join(q.split())
    wanted = types & set(LABELS) if types else set(LABELS)
    if len(q) < 2 or not wanted or not gate.active(tenant):
        return []
    user = request.user
    if not user.is_superuser and not rbac.has_action(user, tenant, "installedsoftware", "view"):
        return []
    found = _update_hits(request, tenant, q.upper()) if UPDATE in wanted else []
    if wanted & {PROGRAM, PACKAGE}:
        found += _name_hits(request, tenant, fold(q), wanted)
    return found


def _row(kind, key, score, url) -> dict:
    return {"object_type": kind, "object_id": key, "title": key, "subtitle": "",
            "url": url, "facets": {}, "numid": None, "context": {}, "score": score}


def _name_hits(request, tenant, fq, wanted) -> list[dict]:
    words = fq.split()[:MAX_WORDS]
    if not words or _ADDRESS.match(fq):
        return []
    like = _like(fq)
    kind = "" if {PROGRAM, PACKAGE} <= wanted else "AND windows = %(windows)s"
    with connection.cursor() as cur:
        cur.execute(_NAMES.format(kind=kind), {
            "tenant": str(tenant.pk), "q": fq, "prefix": f"{like}%", "word": f"% {like}%",
            "sub": f"%{like}%", "words": [f"%{_like(w)}%" for w in words],
            "windows": PROGRAM in wanted, "limit": CANDIDATES})
        rows = cur.fetchall()
    if not rows:
        return []
    there = set(PackageName.objects.filter(
        Exists(packages_of(request, tenant).filter(name=OuterRef("name"))),
        tenant=tenant, name__in=[r[0] for r in rows]).values_list("name", flat=True))
    return [_row(PROGRAM if windows else PACKAGE, name, float(score),
                 f"/programs/{quote(name, safe='')}")
            for name, windows, score in rows if name in there][:MAX_HITS]


def _update_hits(request, tenant, q) -> list[dict]:
    """A whole KB or build, or a KB of which the start is typed."""
    keys = []
    if _KB_START.match(q):
        keys = list(_hosts(request, tenant, HostUpdate).filter(kb__startswith=q).order_by(
            "-kb").values_list("kb", flat=True).distinct()[:MAX_HITS])
    if _WHOLE.match(q):
        update = windows_updates.update_for(q)
        # Also one in no list: its page says which hosts have it in a newer one.
        if update and update.key not in keys and windows_hosts(request, tenant).exists():
            keys.append(update.key)
    whole = f"KB{q}" if q.isdecimal() else q
    return [_row(UPDATE, k, 4.0 if k == whole else 3.0, f"/windows-updates/{k}")
            for k in keys]


def count_hosts(request, tenant, page: list[dict]) -> None:
    """Say how many hosts have each of our hits on ``page``."""
    names = [r["title"] for r in page if r["object_type"] in (PROGRAM, PACKAGE)]
    on = dict(packages_of(request, tenant).filter(name__in=names).order_by().values_list(
        "name").annotate(n=Count(_HOST, distinct=True))) if names else {}
    data = None
    for r in page:
        if r["object_type"] not in LABELS:
            continue
        if r["object_type"] == UPDATE:
            data = data or windows_updates.known()
            n = _hosts(request, tenant, HostUpdate).filter(
                windows_updates.update_for(r["title"], data).rows()).aggregate(
                n=Count(_HOST, distinct=True))["n"]
            if n:
                # The page has every Windows host: open it on the ones counted.
                r["url"] += "?verdict=installed"
        else:
            n = on.get(r["title"], 0)
        r["subtitle"] = (f"{n:,} host{'' if n == 1 else 's'}" if n
                         else "Not in the list of any host")
