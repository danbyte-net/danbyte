"""The names the search looks in for programs and packages (``PackageName``).

One name can be on five thousand hosts, so the search reads a list of the different
names and not the packages. The list only says where to look: ``discovery.search``
asks for each name whether a host the caller may view has it now, so a name that is
left over costs one look in an index and is never shown.

A name that is missing would be the real fault, so:

* a read that finds something new on a host, or something that came back, adds the
  names of that host (``add``);
* a removed package, the clean-up after 30 days and a deleted host leave the list
  alone: other hosts may have the name;
* a deleted tenant takes its names with it;
* the nightly rebuild of the search index, an upgrade and a restore compare the list
  with the packages: names no host has go, and names that are missing come in, for
  rows that got there without a read (``rebuild``).
"""
from __future__ import annotations

from django.db.models import Case, Exists, Max, OuterRef, When

from api.search_index import fold

from .models import HostPackage, PackageName

CHUNK = 2000


def _save(rows) -> None:
    PackageName.objects.bulk_create(
        [PackageName(tenant_id=t, name=n, folded=fold(n), windows=w) for t, n, w in rows],
        batch_size=CHUNK, ignore_conflicts=True)


def add(tenant, keys) -> None:
    """The names of ``keys``: ``(purl type, name, arch)``. Outside the transaction
    of the read and in one order: hosts read at the same time bring the same names
    and would wait for each other."""
    names = {name: ptype == "generic" for ptype, name, _arch in keys}
    _save([(tenant.pk, n, names[n]) for n in sorted(names)])


def rebuild() -> tuple[int, int]:
    """Make the list what the packages say. ``(added, removed)``."""
    current = HostPackage.objects.filter(removed_at__isnull=True)
    removed, _ = PackageName.objects.filter(~Exists(current.filter(
        tenant=OuterRef("tenant"), name=OuterRef("name")))).delete()
    have = set(PackageName.objects.values_list("tenant_id", "name"))
    missing = [r for r in current.order_by().values_list("tenant_id", "name").annotate(
        windows=Max(Case(When(purl_type="generic", then=1), default=0)))
        if r[:2] not in have]
    _save((t, n, bool(w)) for t, n, w in sorted(missing, key=lambda r: (str(r[0]), r[1])))
    return len(missing), removed
