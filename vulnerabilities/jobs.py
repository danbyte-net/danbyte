"""Background recompute of a tenant's matches (#451), on RQ ``low``.

* ``enqueue_recompute(tenant_id)`` - the whole tenant, after a store (new or
  changed records, EPSS, KEV), a mapping change or a policy change.
  Debounced by a Redis key per tenant (60 s): a burst of stores (browser
  pages, an upload in batches) queues one job; the job clears the key when
  it starts, so a store after that queues the next.
* ``enqueue_objects(tenant_id, {"device": ids, "virtual_machine": ids})`` -
  some hosts, after a version, platform, device type or install change. They
  are written down (``ChangedHost``) and one job per tenant and
  ``GATHER_SECONDS`` works off what is there (``run_changed``), so an import
  of 1,000 devices is a few runs. What was written after the last of them, or
  left by a run that failed, ``sweep`` picks up within a minute or two.
* ``enqueue_stats(tenant_id)`` - the per-record counts only (#520), after a
  host's site changed or a host or install was deleted with its matches.

Each run ends with the tenant's one notification about what it found
(``notifications.after_recompute``).

The jobs of a tenant take turns (``jobs.followups``, a ceiling of one): they
share the tenant's lock, and waiting for it would hold a worker each.

Each job re-reads its scope when it runs: the feature must still be on, the
tenant must still exist and be active, and the hosts are looked up inside
the tenant again (an id that left it only resolves its rows). With Redis
down a whole-tenant run is done inline, as the end-of-life refresh is; changed
hosts wait for the sweep.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import timedelta

log = logging.getLogger(__name__)

QUEUE = "low"
DEBOUNCE_SECONDS = 60
JOB_TIMEOUT = 3600
#: Changes of a tenant within this long share one run.
GATHER_SECONDS = 30
#: Changed hosts worked off in one transaction.
PASS = 200


def _debounce_key(tenant_id) -> str:
    return f"danbyte:vuln:recompute:{tenant_id}"


def _queue(func, tenant_id, *args) -> None:
    from jobs import followups

    followups.enqueue(func, str(tenant_id), *args, kind="vulnerabilities",
                      tenant_id=tenant_id, limit=1, job_timeout=JOB_TIMEOUT)


def _push(func, *args) -> None:
    """Queue ``func(*args)`` on ``low``; inline when RQ is unavailable."""
    try:
        _queue(func, *args)
    except Exception:  # noqa: BLE001 - Redis down
        log.warning("RQ unavailable; recomputing vulnerability matches inline")
        func(*args)


def _claim(tenant_id) -> bool:
    """True when no recompute is waiting for this tenant (and now one is)."""
    try:
        import django_rq

        conn = django_rq.get_connection(QUEUE)
        return bool(conn.set(_debounce_key(tenant_id), "1", nx=True, ex=DEBOUNCE_SECONDS))
    except Exception:  # noqa: BLE001 - Redis down: no debounce
        return True


def _release(tenant_id) -> None:
    try:
        import django_rq

        django_rq.get_connection(QUEUE).delete(_debounce_key(tenant_id))
    except Exception:  # noqa: BLE001
        pass


def enqueue_recompute(tenant_id) -> None:
    if _claim(tenant_id):
        _push(run_recompute, str(tenant_id))


def enqueue_objects(tenant_id, objects: dict) -> None:
    from django.db import IntegrityError, transaction

    from .models import ChangedHost

    rows = [ChangedHost(tenant_id=tenant_id, kind=kind, host_id=pk)
            for kind, ids in objects.items() for pk in ids]
    if not rows:
        return
    try:
        with transaction.atomic():
            ChangedHost.objects.bulk_create(rows, batch_size=2000)
    except IntegrityError:  # the tenant went in the meantime
        return
    _ask_changed(tenant_id)


def _ask_changed(tenant_id) -> bool:
    """Queue a run for the changed hosts, one per ``GATHER_SECONDS``."""
    try:
        import django_rq

        if not django_rq.get_connection(QUEUE).set(
                f"danbyte:vuln:changed:{tenant_id}", "1", nx=True, ex=GATHER_SECONDS):
            return False
        _queue(run_changed, tenant_id)
    except Exception:  # noqa: BLE001 - Redis down: the sweep asks again
        log.warning("RQ unavailable; the changed hosts of tenant %s wait", tenant_id)
        return False
    return True


def sweep() -> int:
    """Queue a run for every tenant with changed hosts nobody came for.
    Every minute, with the background runs."""
    from django.utils import timezone

    from .models import ChangedHost

    late = ChangedHost.objects.filter(at__lt=timezone.now() - timedelta(seconds=GATHER_SECONDS))
    return sum(_ask_changed(tenant_id) for tenant_id in set(
        late.order_by().values_list("tenant_id", flat=True).distinct()))


def _tenant(tenant_id):
    from core.models import Tenant

    from .models import VulnerabilitySettings

    if not VulnerabilitySettings.load().enabled:
        return None
    return Tenant.objects.filter(pk=tenant_id, is_active=True).first()


def run_recompute(tenant_id: str) -> dict | None:
    from django.db.models import Max

    from . import matching
    from .models import ChangedHost

    _release(tenant_id)
    tenant = _tenant(tenant_id)
    if tenant is None:
        return None
    waiting = ChangedHost.objects.filter(tenant=tenant)
    upto = waiting.aggregate(n=Max("id"))["n"]
    counts = matching.recompute(tenant)
    if upto is not None:
        waiting.filter(id__lte=upto).delete()
    counts["notified"] = _notify(tenant)
    log.info("vulnerability matches for tenant %s: %s", tenant_id, counts)
    return counts


def run_objects(tenant_id: str, objects: dict) -> dict | None:
    """Some hosts, now. Jobs queued by a version before ``run_changed`` name it."""
    from . import matching

    tenant = _tenant(tenant_id)
    if tenant is None:
        return None
    counts = matching.recompute(tenant, objects=objects)
    counts["notified"] = _notify(tenant)
    return counts


def run_changed(tenant_id: str) -> dict | None:
    """Work off the tenant's changed hosts, ``PASS`` at a time. A pass and the
    removal of its rows are one transaction."""
    from django.db import transaction

    from . import matching
    from .models import ChangedHost

    waiting = ChangedHost.objects.filter(tenant_id=tenant_id)
    tenant = _tenant(tenant_id)
    if tenant is None:
        # Switched off: everything is matched again when it comes back on.
        waiting.delete()
        return None
    total: dict = defaultdict(int)
    while True:
        with transaction.atomic():
            rows = list(waiting.select_for_update(skip_locked=True).order_by("id")
                        .values_list("id", "kind", "host_id")[:PASS])
            if not rows:
                break
            objects: dict = defaultdict(set)
            for _pk, kind, host_id in rows:
                objects[kind].add(host_id)
            for key, n in matching.recompute(tenant, objects=objects).items():
                total[key] += n
            waiting.filter(id__in=[r[0] for r in rows]).delete()
    total["notified"] = _notify(tenant)
    log.info("vulnerability matches for changed hosts of tenant %s: %s", tenant_id, dict(total))
    return dict(total)


def _stats_key(tenant_id) -> str:
    return f"danbyte:vuln:record-stats:{tenant_id}"


def enqueue_stats(tenant_id) -> None:
    """A whole-tenant refresh of the per-record counts (#520), after a
    host's site changed or a host or install went with its matches.
    Debounced like the recompute."""
    try:
        import django_rq

        conn = django_rq.get_connection(QUEUE)
        if not conn.set(_stats_key(tenant_id), "1", nx=True, ex=DEBOUNCE_SECONDS):
            return
    except Exception:  # noqa: BLE001 - Redis down: no debounce
        pass
    _push(run_stats, str(tenant_id))


def run_stats(tenant_id: str) -> int | None:
    from . import record_stats

    try:
        import django_rq

        django_rq.get_connection(QUEUE).delete(_stats_key(tenant_id))
    except Exception:  # noqa: BLE001
        pass
    tenant = _tenant(tenant_id)
    if tenant is None:
        return None
    return record_stats.refresh_locked(tenant.pk)


def run_reprioritise(tenant_id: str) -> int | None:
    from . import matching

    tenant = _tenant(tenant_id)
    if tenant is None:
        return None
    n = matching.reprioritise(tenant)
    _notify(tenant)
    return n


def _notify(tenant) -> int:
    """One message for what this run found (``notifications``); never
    fails the run."""
    from . import notifications

    try:
        return notifications.after_recompute(tenant)
    except Exception:  # noqa: BLE001
        log.exception("vulnerability notifications for tenant %s failed", tenant.pk)
        return 0


def tenants_for(vuln_ids) -> set:
    """Tenants whose enabled mappings - or inventoried packages, while
    Discovery is on for them - name a product of these records."""
    from django.db.models import Q

    from .models import CveProduct, ProductMapping

    keys = set(CveProduct.objects.filter(cve__vuln_id__in=list(vuln_ids)).values_list(
        "kind", "part", "vendor", "product").distinct())
    if not keys:
        return set()
    q = Q()
    for kind, part, vendor, product in keys:
        q |= Q(kind=kind, part=part, vendor=vendor, product=product)
    out = set(ProductMapping.objects.filter(q, enabled=True)
              .values_list("tenant_id", flat=True).distinct())
    if any(k[0] == "msrc" for k in keys):
        out |= _windows_tenants()
    return out | _package_tenants(vuln_ids)


def _windows_tenants() -> set:
    """Tenants with Discovery on that have a Windows host read (Microsoft's
    data can reach them). One query."""
    from discovery.gate import active_tenant_ids
    from discovery.models import HostOsFact

    active = active_tenant_ids()
    if not active:
        return set()
    return set(HostOsFact.objects.filter(tenant_id__in=active, os_id="windows")
               .values_list("tenant_id", flat=True).distinct())


def msrc_tracked_keys():
    """``products.register_provider`` hook: the Windows products of every
    Windows host discovery read in a tenant with Discovery on, as
    :mod:`vulnerabilities.msrc_products` keys. The server fetch keeps only
    Microsoft records naming one of them; nothing about the hosts leaves
    the deployment."""
    from discovery.gate import active_tenant_ids
    from discovery.models import HostOsFact

    from .msrc_products import product_key, resolve_fact

    active = active_tenant_ids()
    if not active:
        return set()
    keys = set()
    for fact in HostOsFact.objects.filter(tenant_id__in=active, os_id="windows"):
        hp = resolve_fact(fact)
        keys.update(product_key(k) for k in hp.keys)
    return keys


def _package_tenants(vuln_ids=None) -> set:
    """Tenants with Discovery on whose current packages these records name
    (any record when ``vuln_ids`` is None). One query, by a join."""
    from django.db.models import Exists, OuterRef

    from discovery.gate import active_tenant_ids
    from discovery.models import HostPackage

    from .models import CveProduct

    active = active_tenant_ids()
    if not active:
        return set()
    named = CveProduct.objects.filter(kind="purl", part="", vendor=OuterRef("purl_type"),
                                      product=OuterRef("match_name"))
    if vuln_ids is not None:
        named = named.filter(cve__vuln_id__in=list(vuln_ids))
    from discovery.models import MATCHED_TYPES

    return set(HostPackage.objects.filter(tenant_id__in=active, removed_at__isnull=True,
                                          purl_type__in=MATCHED_TYPES)
               .filter(Exists(named)).values_list("tenant_id", flat=True).distinct())


def after_store(changed: set[str]) -> None:
    """``store.register_after_store`` hook: recompute every tenant a changed
    record can reach. Chunked so a large import does not build one huge
    query."""
    ids = list(changed)
    tenants: set = set()
    for i in range(0, len(ids), 5000):
        tenants |= tenants_for(ids[i:i + 5000])
    for tenant_id in tenants:
        enqueue_recompute(tenant_id)


def enqueue_all() -> None:
    """Every tenant with a mapping (the feature was just switched on)."""
    from .models import ProductMapping

    for tenant_id in (set(ProductMapping.objects.filter(enabled=True)
                          .values_list("tenant_id", flat=True)) | _package_tenants()
                      | _windows_tenants()):
        enqueue_recompute(tenant_id)


def tracked_keys():
    """``products.register_provider`` hook: every product an enabled
    mapping names, hardware excepted (context only, never fetched)."""
    from .identifiers import DISTRO_TYPES
    from .models import ProductMapping

    keys = set(ProductMapping.objects.filter(enabled=True).exclude(part="h").values_list(
        "kind", "part", "vendor", "product").distinct())
    if any(k[0] == "purl" and k[2] in DISTRO_TYPES for k in keys):
        # Debian/Ubuntu advisories name the source package an install's
        # purl may give (``upstream=``); keep those records too.
        from .matching import package_releases

        keys |= set(package_releases())
    return keys
