"""One CVE is one record.

OSV files what a distribution says about a CVE as a record of its own
(``DEBIAN-CVE-2023-38408``) and names the CVE in ``upstream``. Danbyte read
only ``aliases`` until 0.22, so those records stood beside their CVE, without
its KEV date, EPSS score and priority. New ones are filed under the CVE
(``sources.normalise_osv``); this moves the stored ones, with everything that
hangs on them:

* no record of the CVE yet: the record gets the CVE's id, and nothing else
  moves;
* both are there: the advisories, matches and exceptions move to the CVE. Two
  open matches of one host become one, which keeps the earlier *First seen*,
  the exception and what was notified, so nobody is told again.

The old id stays among the CVE's ``aliases``, so a link with it still opens, and
the old row's id in ``former_ids``, so the change log still names it.

It runs in the scheduler, some records at a time, each group in a transaction of
its own: it can be switched off, or killed, and goes on where it was. A worker
of the version before may still write an old id during an upgrade; the next run
moves that as well.
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict

from django.db import IntegrityError, transaction
from django.db.models import Q

from . import priority, record_stats
from .identifiers import cve_named

log = logging.getLogger(__name__)

#: Who files CVEs under ids of their own. Named, so that finding none costs
#: nothing (the id's index).
PREFIXES = ("DEBIAN-CVE-", "UBUNTU-CVE-", "ALPINE-CVE-", "BELL-CVE-")
BATCH = 25
#: One run of the job.
SECONDS = 60
_KEY = ("tenant_id", "device_id", "virtual_machine_id", "mapping_id", "installed_software_id",
        "host_package_id")


def _old():
    from .models import Cve

    q = Q()
    for p in PREFIXES:
        q |= Q(vuln_id__startswith=p)
    return Cve.objects.filter(q)


def waiting() -> dict:
    """What there is to do, counted and nothing changed."""
    from .models import Cve, VulnerabilityException, VulnerabilityMatch

    ids = list(_old().values_list("pk", "vuln_id"))
    there = set()
    for i in range(0, len(ids), 5000):
        there |= set(Cve.objects.filter(vuln_id__in=[cve_named(v) for _pk, v in ids[i:i + 5000]])
                     .values_list("vuln_id", flat=True))
    both = [pk for pk, v in ids if cve_named(v) in there]
    return {"records": len(ids), "renamed": len(ids) - len(both), "merged": len(both),
            "matches": VulnerabilityMatch.objects.filter(cve__in=_old()).count(),
            "exceptions": VulnerabilityException.objects.filter(cve__in=_old()).count()}


def work(seconds: float = SECONDS) -> dict:
    """Move records until none is left or the time is up."""
    counts: dict = defaultdict(int)
    tenants: set = set()
    end = time.monotonic() + seconds
    skip: set = set()
    while time.monotonic() < end:
        rows = list(_old().exclude(pk__in=skip).order_by("vuln_id").values_list(
            "pk", "vuln_id")[:BATCH])
        if not rows:
            counts["left"] = 0
            break
        try:
            tenants |= merge({v: cve_named(v) for _pk, v in rows}, counts)
        except IntegrityError:
            # The CVE came in at this moment: these go with the next run.
            log.warning("vulnerabilities: %d records are tried again later", len(rows))
        # One that did not move is not tried twice in a run.
        skip |= {pk for pk, _v in rows}
    else:
        counts["left"] = _old().count()
    if tenants:
        from . import jobs

        for tenant_id in tenants:
            jobs.enqueue_recompute(tenant_id)
    return dict(counts)


def catch_up() -> int:
    """Match every tenant again whose matches older rules made, once. Else what
    is known to be unproven by now would stand until the nightly download."""
    from .matching import RULES
    from .models import VulnerabilitySettings, VulnerabilityTenantState

    if not VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists():
        return 0
    return sum(_ask(tenant_id) for tenant_id in VulnerabilityTenantState.objects.filter(
        evaluated_at__isnull=False, rules__lt=RULES,
        tenant__is_active=True).values_list("tenant_id", flat=True))


def _ask(tenant_id) -> bool:
    """Queue the recompute; again after an hour, should it have been lost."""
    import django_rq

    from . import jobs

    try:
        if not django_rq.get_connection(jobs.QUEUE).set(
                f"danbyte:vuln:rules:{tenant_id}", "1", nx=True, ex=3600):
            return False
    except Exception:  # noqa: BLE001 - Redis down: the next run asks
        return False
    jobs.enqueue_recompute(tenant_id)
    return True


def merge(moves: dict, counts: dict | None = None) -> set:
    """``{old id: CVE id}``: move these records, in one transaction. Answers
    the tenants whose matches moved."""
    from .matching import _lock
    from .models import Cve

    counts = counts if counts is not None else defaultdict(int)
    with transaction.atomic():
        # The tenants first, as a recompute does: it writes matches of these
        # records while it holds its tenant's lock.
        tenants = _tenants(moves)
        for tenant_id in tenants:
            _lock(tenant_id)
        rows = {c.vuln_id: c for c in Cve.objects.select_for_update().filter(
            vuln_id__in={*moves, *moves.values()}).order_by("vuln_id")}
        pairs = []
        for old_id, new_id in moves.items():
            old = rows.get(old_id)
            if old is None or old_id == new_id:
                continue
            new = rows.get(new_id)
            if new is None:
                old.vuln_id = new_id
                old.aliases = sorted({*(old.aliases or []), old_id} - {new_id})
                old.save(update_fields=["vuln_id", "aliases"])
                rows[new_id] = old
                counts["renamed"] = counts.get("renamed", 0) + 1
            else:
                pairs.append((old, new))
        if not pairs:
            return set()
        if _tenants(moves) != tenants:
            raise IntegrityError("Another tenant matched one of them just now.")
        for old, new in pairs:
            _advisories(old, new)
            _matches(old, new, counts)
            _exceptions(old, new, counts)
            old.delete()
            counts["merged"] = counts.get("merged", 0) + 1
        from . import exceptions

        cves = {n.pk for _o, n in pairs}
        for tenant_id in tenants:
            exceptions.apply(tenant_id, cves)
            record_stats.refresh(tenant_id, cves)
    return set(tenants)


def _tenants(old_ids) -> list:
    """The tenants with a match or an exception on these records."""
    from .models import VulnerabilityException, VulnerabilityMatch

    found: set = set()
    for model in (VulnerabilityMatch, VulnerabilityException):
        found |= set(model.objects.filter(cve__vuln_id__in=list(old_ids)).order_by().values_list(
            "tenant_id", flat=True).distinct())
    return sorted(found)


def _advisories(old, new) -> None:
    """The distribution's word on the CVE, and the ids that lead to it."""
    from .models import CveProduct
    from .store import products_of

    osv = dict(new.osv or {})
    for adv, data in (old.osv or {}).items():
        if adv not in osv or osv[adv].get("modified", "") < data.get("modified", ""):
            osv[adv] = data
    new.osv = osv
    new.aliases = sorted({*(new.aliases or []), *(old.aliases or []), old.vuln_id}
                         - {new.vuln_id})
    new.former_ids = [*(new.former_ids or []), *(old.former_ids or []), str(old.pk)]
    if not new.kev_added and old.kev_added:
        new.kev_added, new.kev_due, new.kev_action = old.kev_added, old.kev_due, old.kev_action
    new.save(update_fields=["osv", "aliases", "former_ids", "kev_added", "kev_due", "kev_action"])
    CveProduct.objects.bulk_create(
        [CveProduct(cve=new, kind=k, part=p, vendor=v[:128], product=pr[:255])
         for k, p, v, pr in sorted(products_of(new))], ignore_conflicts=True)


def _matches(old, new, counts) -> None:
    from .models import VulnerabilityMatch, VulnerabilityPolicy

    moving = VulnerabilityMatch.objects.filter(cve=old)
    fields = ("pk", *_KEY, "first_seen_at", "notified_at", "notified_kev", "excepted_id")
    theirs = {tuple(r[f] for f in _KEY): r for r in VulnerabilityMatch.objects.filter(
        cve=new, resolved_at__isnull=True).values(*fields)}
    doubles, kept = [], []
    if theirs:
        for r in moving.filter(resolved_at__isnull=True).values(*fields):
            same = theirs.get(tuple(r[f] for f in _KEY))
            if same is None:
                continue
            doubles.append(r["pk"])
            told = [t for t in (r["notified_at"], same["notified_at"]) if t is not None]
            kept.append(VulnerabilityMatch(
                pk=same["pk"], first_seen_at=min(r["first_seen_at"], same["first_seen_at"]),
                notified_at=min(told) if told else None,
                notified_kev=r["notified_kev"] or same["notified_kev"]
                or bool(r["notified_at"] and new.kev_added),
                excepted_id=same["excepted_id"] or r["excepted_id"]))
    VulnerabilityMatch.objects.bulk_update(
        kept, ["first_seen_at", "notified_at", "notified_kev", "excepted_id"], batch_size=1000)
    for i in range(0, len(doubles), 5000):
        VulnerabilityMatch.objects.filter(pk__in=doubles[i:i + 5000]).delete()
    counts["matches"] = counts.get("matches", 0) + len(doubles)
    if new.kev_added is not None:
        # Told under the old id, which did not say it is exploited. The list
        # says so now; a second message would name the same thing.
        moving.filter(notified_at__isnull=False).update(notified_kev=True)
    policies = {p.tenant_id: p for p in VulnerabilityPolicy.objects.filter(
        tenant__in=moving.order_by().values("tenant_id"))}
    for tenant_id in moving.order_by().values_list("tenant_id", flat=True).distinct():
        level = priority.of_cve(new, policies.get(tenant_id))
        counts["matches"] += moving.filter(tenant_id=tenant_id).update(
            cve=new, priority=level, rank=priority.RANK[level], cvss_score=new.cvss_score)


def _exceptions(old, new, counts) -> None:
    from .models import VulnerabilityException

    # By UPDATE: the decision is the same, about the same CVE.
    counts["exceptions"] = counts.get("exceptions", 0) + VulnerabilityException.objects.filter(
        cve=old).update(cve=new)


def said(counts: dict) -> str:
    moved = counts.get("renamed", 0) + counts.get("merged", 0)
    if not moved and not counts.get("left"):
        return "Every record is filed under its CVE"
    return (f"{moved:,} records filed under their CVE, {counts.get('matches', 0):,} matches and "
            f"{counts.get('exceptions', 0):,} exceptions moved, {counts.get('left', 0):,} left")



