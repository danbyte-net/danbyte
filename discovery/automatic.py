"""Accept findings by themselves once a run is over (``auto_accept`` of the
profile, else of the tenant; off by default).

It only adds: services, software, the applications of known packages, and the
link between a service and the software on it. :data:`AUTOMATIC` says for every
kind of finding whether it may, so a new kind has to choose. Nothing that
decides which login a host gets is ever set here (platform, primary address,
device type, role, site, tags), nor is a device, a VM or an SSH host key
accepted.

It runs with the rights of the user who authorised the profile, asked again at
each run, and only at the level they authorised: a tenant setting that was
raised since waits for a new authorisation. What someone ignored, took back or
deleted is not accepted again.
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from audit.context import by_the_system

log = logging.getLogger(__name__)

LEVELS = ("off", "high", "medium", "all")
LABELS = {"off": "Off", "high": "High", "medium": "High and medium", "all": "All"}
_CONFIDENCE = {"off": (), "high": ("high",), "medium": ("high", "medium"),
               "all": ("high", "medium", "low")}
#: Whether a kind may be accepted without a person, for every kind there is.
AUTOMATIC = {
    "service": True,
    "software": True,
    "application": True,
    # Fills the empty service of an install, when only one fits.
    "join": True,
    # Changes an application somebody made.
    "link": False,
    # A shared login can follow the platform.
    "platform": False,
    # Somebody typed the version; the serial number and the name are looked at.
    "version": False,
    "serial": False,
    "dns_name": False,
    # Has a setting of its own.
    "cpe": False,
}
CHUNK = 50
OBSERVATIONS = 500


def _rank(level: str) -> int:
    return LEVELS.index(level) if level in LEVELS else 0


def wanted(profile, tenant_level: str | None = None) -> str:
    """The profile's own setting, else the tenant's."""
    if profile.auto_accept:
        return profile.auto_accept
    if tenant_level is None:
        from .models import DiscoverySettings

        tenant_level = DiscoverySettings.for_tenant(profile.tenant).auto_accept
    return tenant_level


def level(profile, tenant_level: str | None = None) -> str:
    """What the next run accepts: never more than was authorised."""
    if not profile.authorised:
        return "off"
    return min(wanted(profile, tenant_level), profile.authorised_accept, key=_rank)


def wider(profile, tenant_level: str | None = None) -> bool:
    """Set to accept more than was authorised."""
    return _rank(wanted(profile, tenant_level)) > _rank(profile.authorised_accept)


def note(profile, tenant_level: str | None = None) -> str:
    """What stands in the way, for the profile's page; "" when nothing."""
    want = wanted(profile, tenant_level)
    if want == "off" or not profile.authorised:
        return ""
    if wider(profile, tenant_level):
        return f"Set to {LABELS[want]}. Authorise the profile again to use it."
    return profile.accept_problem


def enqueue(run) -> None:
    """Queue :func:`accept_run` for a finished run whose profile accepts."""
    if run.kind not in ("service_scan", "inventory") or level(run.profile) == "off":
        return
    run_id = str(run.pk)

    def push():
        try:
            import django_rq

            django_rq.get_queue("low").enqueue(accept_run, run_id, job_timeout=3 * 3600)
        except Exception:  # noqa: BLE001 - the findings wait for a person
            log.warning("discovery: findings of run %s are not accepted by themselves", run_id)

    transaction.on_commit(push)


def _request(profile):
    """The authorising user, with their rights as they are now."""
    from api.object_report import job_request

    gone = PermissionDenied(
        f"{profile.authorised_by_name or 'The user who authorised it'} can't sign in to this "
        "tenant any more. Authorise the profile again.")
    if profile.authorised_by_id is None:
        raise gone
    try:
        return job_request(profile.authorised_by_id, str(profile.tenant_id), None,
                           "localhost", True)
    except PermissionDenied:
        raise gone from None


def accept_run(run_id) -> dict:
    """Accept what run ``run_id`` found. Answers the counts it wrote on it."""
    from .gate import active
    from .models import InventoryProfile, InventoryRun

    run = InventoryRun.objects.select_related("profile__tenant", "profile__authorised_by").filter(
        pk=run_id).first()
    if run is None or not active(run.tenant):
        return {}
    profile = run.profile
    at = level(profile)
    if at == "off":
        return {}
    try:
        request, tenant = _request(profile)
    except PermissionDenied as exc:
        InventoryProfile.objects.filter(pk=profile.pk).update(accept_problem=str(exc.detail)[:300])
        return {}
    out = {"accepted": 0, "not_accepted": 0}
    missing: dict = {}
    why = (f"Accepted by discovery profile {profile.name[:80]}, authorised by "
           f"{profile.authorised_by_name[:80]}")
    with by_the_system(why):
        for rows in _batches(request, tenant, run):
            ids = []
            for row in _open(tenant, rows, _CONFIDENCE[at]):
                if row["can_accept"]:
                    ids.append(row["id"])
                else:
                    missing[row["kind"]] = missing.get(row["kind"], 0) + 1
            for i in range(0, len(ids), CHUNK):
                _accept(request, tenant, run, ids[i:i + CHUNK], why, out)
    from .accepting import WHAT

    out["not_accepted"] += sum(missing.values())
    problem = ""
    if missing:
        kinds = " or ".join(dict.fromkeys(WHAT[k] for k in missing))
        problem = (f"{sum(missing.values()):,} findings wait: "
                   f"{profile.authorised_by_name} may not {kinds} there.")
    InventoryProfile.objects.filter(pk=profile.pk).update(accept_problem=problem[:300])
    _count(run, out)
    return out


def _batches(request, tenant, run):
    """The findings of the hosts ``run`` read, some hosts at a time."""
    from auth_api import rbac
    from vulnerabilities.models import VulnerabilitySettings

    from . import findings, inventory_findings
    from .accepting import mark_acceptable
    from .api import _visible_hosts_q
    from .models import InventoryHostResult

    user = request.user
    if run.kind == "inventory":
        if not user.is_superuser and not rbac.has_action(
                user, tenant, "installedsoftware", "view"):
            return
        read = InventoryHostResult.objects.filter(run=run, status="ok")
        hosts = _visible_hosts_q(request, tenant) & (
            Q(device__in=read.filter(device__isnull=False).values("device_id"))
            | Q(virtual_machine__in=read.filter(virtual_machine__isnull=False).values(
                "virtual_machine_id")))
        rows = inventory_findings.build(request, tenant, hosts)
        mark_acceptable(user, tenant, rows)
        yield rows
        return
    if not user.is_superuser and not rbac.has_action(user, tenant, "ipaddress", "view"):
        return
    vulnerabilities = VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists()
    seen = findings.visible_observations(request, tenant).filter(run=run)
    pks = list(seen.order_by("address", "port").values_list("pk", flat=True))
    for i in range(0, len(pks), OBSERVATIONS):
        rows = findings.build(tenant, seen.filter(pk__in=pks[i:i + OBSERVATIONS]),
                              vulnerabilities_on=vulnerabilities)
        mark_acceptable(user, tenant, rows)
        yield rows


def _open(tenant, rows, confidences) -> list:
    """Those of ``rows`` that may be accepted without a person."""
    from .models import AcceptedFinding, FindingDecision, InventoryFindingDecision

    rows = [r for r in rows if AUTOMATIC.get(r["kind"]) and r["confidence"] in confidences]
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    observed = {e["observed_id"] for r in rows for e in r["evidence"]}
    # Accepted once: whoever took it back, deleted or unlinked it meant it.
    before = {r.finding: r for r in AcceptedFinding.objects.filter(
        tenant=tenant, finding__in=[*ids, *(f"{k}:{o}" for o in observed
                                            for k in ("service", "software"))])}
    # Ignored, also when the evidence changed since: a person looks at it.
    ignored = {f"{k}:{o}" for o, k in FindingDecision.objects.filter(
        tenant=tenant, observed__in=observed).values_list("observed_id", "kind")}
    ignored |= set(InventoryFindingDecision.objects.filter(
        tenant=tenant, key__in=ids).values_list("key", flat=True))
    out = []
    for r in rows:
        if r["id"] in before or r["id"] in ignored:
            continue
        if r["kind"] == "join":
            rest = r["id"].partition(":")[2]
            if any((rec := before.get(f"{k}:{rest}")) is not None and rec.was.get("linked")
                   for k in ("service", "software")):
                continue
        out.append(r)
    return out


def _accept(request, tenant, run, ids, why, out) -> None:
    from .accepting import accept
    from .api import _visible_hosts_q
    from .models import DiscoverySettings

    with transaction.atomic():
        # One at a time in a tenant: two runs may see the same host.
        DiscoverySettings.objects.select_for_update().filter(tenant=tenant).first()
        done = accept(request, tenant, ids, why=why, run=run,
                      inventory_q=_visible_hosts_q(request, tenant)
                      if run.kind == "inventory" else None)
    out["accepted"] += len(done["created"])
    out["not_accepted"] += len(done["refused"])
    _count(run, out)


def _count(run, out) -> None:
    from .models import InventoryRun

    with transaction.atomic():
        now = InventoryRun.objects.select_for_update().filter(pk=run.pk).first()
        if now is not None:
            InventoryRun.objects.filter(pk=run.pk).update(counts={**(now.counts or {}), **out})
