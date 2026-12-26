"""Outpost API - the remote agent's endpoints (HTTPS **pull** transport).

An Outpost authenticates with its Bearer token, pulls its due checks
(``GET /api/outpost/work`` - claiming them so nothing double-runs), runs them
locally with the shared ``monitoring/checkers`` code, and posts results back
(``POST /api/outpost/results`` → ``worker.ingest_results``, the same finalise
path the core uses). ``POST /api/outpost/hello`` is a heartbeat.

Everything is scoped to the authenticating engine's tenant - an Outpost only
ever sees and reports its own tenant's checks.
"""
from __future__ import annotations

import hmac
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.authentication import (
    BaseAuthentication,
    SessionAuthentication,
)
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from . import sweeps
from .checkers import CheckOutcome
from .models import CheckState, MonitoringEngine, OutpostRelease
from .worker import ingest_results

WORK_BATCH = 500
_STATUSES = {"up", "down", "degraded", "unknown"}


def claim_and_build_work(engine, now=None, limit: int = WORK_BATCH) -> list[dict]:
    """Claim this engine's due checks (``in_flight``, so nothing double-runs) and
    build the work payload. Shared by the HTTPS-pull ``/work`` endpoint and the
    SSH driver - both transports hand the Outpost the same shape."""
    from django.utils import timezone

    from .scheduler import claim_states
    from .worker import _resolved_from_state

    now = now or timezone.now()
    # A parked row has no next_run; the exclusion test is for one a racing
    # write re-armed (the join is already there for select_related).
    due = CheckState.objects.filter(
        engine=engine, next_run__lte=now, in_flight=False,
        target_ip__monitoring_excluded=False,
    ).select_related("target_ip", "template", "assignment")
    # An agent with a lane of its own owns its sub-minute checks from
    # /fast-work; an older agent gets them here at the fallback interval.
    if getattr(engine, "agent_fast", False):
        due = due.filter(interval_ms__isnull=True)
    # Claimed conditionally, so an agent's retried or overlapping pull cannot
    # hand the same check out twice (#221).
    due = claim_states(list(due[:limit]), now)
    checks = []
    for s in due:
        rc = _resolved_from_state(s)
        checks.append(
            {
                "state_id": str(s.id),
                "kind": rc.kind,
                "target": s.target_ip.ip_address,
                "params": rc.run_params,
                "secret_params": rc.secret_params,
                "timeout_ms": rc.timeout_ms,
            }
        )
    return checks


class _OutpostIdentity:
    """A minimal ``request.user`` so DRF's ``IsAuthenticated`` passes; the real
    identity (the engine) is on ``request.auth``."""

    is_authenticated = True

    def __init__(self, engine):
        self.engine = engine

    def get_username(self) -> str:
        """What the audit log calls this caller. Not a Django user, so it never
        lands in a user foreign key - the name is the whole record of who."""
        return f"outpost:{self.engine.name}"[:150]


def engine_for_token(presented: str, *, pull_only: bool = True):
    """The enabled remote engine whose token matches (constant-time), or None.
    An engine of a deactivated tenant never matches, so its token is refused."""
    if not presented:
        return None
    qs = MonitoringEngine.objects.filter(
        kind=MonitoringEngine.REMOTE, enabled=True, tenant__is_active=True
    ).select_related("tenant")
    if pull_only:
        qs = qs.filter(transport=MonitoringEngine.PULL)
    for eng in qs:
        secret = (eng.token or {}).get("secret")
        if secret and hmac.compare_digest(str(secret), presented):
            return eng
    return None


def _bearer(request) -> str:
    header = request.META.get("HTTP_AUTHORIZATION", "")
    return header[7:].strip() if header.startswith("Bearer ") else ""


class OutpostAuthentication(BaseAuthentication):
    """``Authorization: Bearer <token>`` → the matching enabled remote engine
    (constant-time compare). Only ``pull``-transport engines authenticate here."""

    keyword = "Bearer"

    def authenticate(self, request):
        presented = _bearer(request)
        if not presented:
            return None
        eng = engine_for_token(presented)
        if eng is None:
            raise AuthenticationFailed("Invalid or unknown Outpost token.")
        return (_OutpostIdentity(eng), eng)

    def authenticate_header(self, request):
        # Makes DRF answer 401 (not 403) on a bad/missing token.
        return self.keyword


def _source_ip(request) -> str:
    """The address the Outpost calls from, as our own proxy saw it. Not what
    the agent says it is, nor the part of X-Forwarded-For it can write."""
    from auth_api.login_api import _client_ip

    ip = _client_ip(request)
    return "" if ip == "unknown" else ip


@extend_schema(
    summary="Outpost heartbeat: record agent facts, return poll interval + work summary",
    tags=["outpost"],
    request=inline_serializer(
        name="OutpostHelloRequest",
        fields={
            "version": serializers.CharField(required=False),
            "hostname": serializers.CharField(required=False),
            "capabilities": serializers.JSONField(required=False),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "Engine identity, poll interval, assigned check count, and an "
            "optional self-update target version."
        ),
    ),
)
@api_view(["POST"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_hello_view(request):
    """Heartbeat + agent facts; returns the poll interval and a work summary."""
    from core import scheduler_watch

    scheduler_watch.glance()
    eng = request.auth
    now = timezone.now()
    eng.last_seen_at = now
    eng.agent_version = str(request.data.get("version", ""))[:40]
    eng.agent_hostname = str(request.data.get("hostname", ""))[:255]
    eng.agent_ip = _source_ip(request)[:45]
    # An agent that runs a fast lane says so; until it does, its sub-minute
    # checks are handed out on the beat like everything else.
    eng.agent_fast = bool(request.data.get("fast", False))
    # What it can do beyond checks (discovery work kinds, nmap). An agent
    # that predates this sends nothing and is handed no such work.
    from discovery.outposts import clean_capabilities

    eng.agent_capabilities = clean_capabilities(request.data.get("capabilities"))
    eng.save(
        update_fields=[
            "last_seen_at", "agent_version", "agent_hostname", "agent_ip",
            "agent_fast", "agent_capabilities", "updated_at",
        ]
    )
    from discovery.outpost_findings import heartbeat

    heartbeat(eng)
    return Response(
        {
            "engine": {"id": str(eng.id), "name": eng.name},
            "poll_interval_seconds": eng.poll_interval_seconds,
            "assigned_checks": CheckState.objects.filter(engine=eng).count(),
            # Non-null → the agent should self-update to this version.
            "update_to": _update_target(eng, eng.agent_version),
            "dns": _dns_directive(eng),
            # This core has the fast-lane endpoints; an agent that also has
            # a lane pulls its sub-minute set from them.
            "fast": True,
            # This core has the discovery work endpoints. An agent pulls from
            # them only when a work answer says discovery_pending.
            "discovery": True,
        }
    )


def _update_target(engine, agent_version):
    """The version an auto-updating Outpost should move to - the default
    ("golden") **binary** release, when the agent isn't already on it. None
    otherwise (auto-update off, no default, non-binary, or already current)."""
    if not engine.auto_update:
        return None
    default = OutpostRelease.default()
    if default is None or not default.artifact or not _is_binary_release(default):
        return None
    cur = (agent_version or "").lstrip("v")
    if default.version.lstrip("v") == cur:
        return None
    # Honour the same maintenance window as the core (blank = real-time).
    from core.auto_upgrade import in_update_window
    from core.models import DeploymentSettings

    if not in_update_window(DeploymentSettings.load()):
        return None
    return default.version


@extend_schema(
    methods=["GET"],
    summary="Claim and return this Outpost's due checks",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "The claimed due checks, the poll interval, and whether a "
            "discovery sweep is pending."
        ),
    ),
)
@extend_schema(
    methods=["POST"],
    summary="Claim and return this Outpost's due checks",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "The claimed due checks, the poll interval, and whether a "
            "discovery sweep is pending."
        ),
    ),
)
@api_view(["GET", "POST"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_work_view(request):
    """Claim + return this Outpost's due checks. Claiming (``in_flight``) stops a
    second poll double-running them; the reaper reclaims if the Outpost dies."""
    eng = request.auth
    now = timezone.now()
    eng.last_seen_at = now
    eng.save(update_fields=["last_seen_at"])
    checks = claim_and_build_work(eng, now)
    return Response({
        "checks": checks,
        "poll_interval_seconds": eng.poll_interval_seconds,
        # Tells the agent to run a discovery sweep now (a "Discover now" click).
        "sweep_pending": eng.sweep_requested_at is not None,
        # A device's "Poll now" routed here (#128): run the SNMP cycle on this
        # poll instead of the periodic cadence. Old agents ignore the key.
        "snmp_pending": eng.snmp_requested_at is not None,
        # Reverse DNS this Outpost should do itself. An agent too old to know
        # this key simply ignores it and the core keeps resolving centrally.
        "dns": _dns_directive(eng),
        # Discovery work waits for this Outpost (/discovery-work/). An agent
        # that predates discovery ignores the key and is never given any.
        "discovery_pending": _discovery_pending(eng),
    })


def _discovery_pending(engine) -> bool:
    from discovery.models import DiscoveryWorkItem

    return DiscoveryWorkItem.objects.filter(engine=engine, status="pending").exists()


def _dns_directive(engine) -> dict:
    """What the agent should do about PTR lookups.

    ``resolvers`` empty means "your own host resolver", which is usually right
    for an Outpost - its machine already resolves its own site. Reporting is
    keyed on presence in the result detail, so an agent that runs a lookup must
    always send ``ptr`` (empty when there is no PTR) and one that does not must
    never send it.
    """
    return {
        "resolve": bool(engine.dns_resolve_locally),
        "resolvers": list(engine.dns_resolvers or []),
    }


@extend_schema(
    summary="Ingest check results the Outpost ran (same finalise path as the core)",
    tags=["outpost"],
    request=inline_serializer(
        name="OutpostResultsRequest",
        fields={
            "results": serializers.ListField(
                child=inline_serializer(
                    name="OutpostResultItem",
                    fields={
                        "state_id": serializers.CharField(),
                        "status": serializers.ChoiceField(
                            choices=sorted(_STATUSES)
                        ),
                        "latency_ms": serializers.FloatField(required=False),
                        "detail": serializers.JSONField(required=False),
                    },
                ),
                required=False,
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The number of results ingested.",
    ),
)
@api_view(["POST"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_results_view(request):
    """Ingest results the Outpost ran - the same finalise path as the core."""
    eng = request.auth
    outcome_by_id: dict = {}
    for r in request.data.get("results") or []:
        sid = str(r.get("state_id", ""))
        status = r.get("status")
        if not sid or status not in _STATUSES:
            continue
        outcome_by_id[sid] = CheckOutcome(
            status=status,
            latency_ms=r.get("latency_ms"),
            detail=r.get("detail") or {},
        )
    n = ingest_results(
        outcome_by_id, engine_id=eng.id, tenant_id=eng.tenant_id
    )
    return Response({"ingested": n})


FAST_REFRESH_SECONDS = 15  # how often an agent re-reads its fast set


def build_fast_work(engine) -> list[dict]:
    """The sub-minute checks this Outpost owns continuously. Not claimed:
    ownership is the engine binding itself, and the agent keeps probing
    between refreshes."""
    from .fastlane import fast_states, min_interval_ms
    from .worker import _resolved_from_state, effective_interval

    checks = []
    for s in fast_states(engine):
        if not effective_interval(s):
            continue
        rc = _resolved_from_state(s)
        checks.append(
            {
                "state_id": str(s.id),
                "kind": rc.kind,
                "target": s.target_ip.ip_address,
                "params": rc.run_params,
                "secret_params": rc.secret_params,
                "timeout_ms": rc.timeout_ms,
                "interval_ms": max(int(s.interval_ms or 1000), min_interval_ms(rc.kind)),
            }
        )
    return checks


@extend_schema(
    summary="The sub-minute checks this Outpost runs on its own lane",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The fast checks, each with its interval, and how often to refresh.",
    ),
)
@api_view(["GET"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_fast_work_view(request):
    eng = request.auth
    now = timezone.now()
    eng.last_seen_at = now
    eng.save(update_fields=["last_seen_at"])
    checks = build_fast_work(eng)
    if checks:
        CheckState.objects.filter(id__in=[c["state_id"] for c in checks]).exclude(
            fast_owned=True
        ).update(fast_owned=True)
    return Response({
        "checks": checks,
        "refresh_seconds": FAST_REFRESH_SECONDS,
        # Buffer probes and report on this cadence - or at once when a
        # probe's reachability differs from the last one reported.
        "flush_seconds": eng.poll_interval_seconds,
    })


@extend_schema(
    summary="Ingest buffered fast-lane probes from an Outpost",
    tags=["outpost"],
    request=inline_serializer(
        name="OutpostFastResultsRequest",
        fields={
            "results": serializers.ListField(
                child=inline_serializer(
                    name="OutpostFastResultItem",
                    fields={
                        "state_id": serializers.CharField(),
                        "samples": serializers.ListField(child=serializers.DictField()),
                    },
                ),
                required=False,
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT, description="How many probes were folded."
    ),
)
@api_view(["POST"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_fast_results_view(request):
    from .fastlane import ingest_samples

    eng = request.auth
    eng.last_seen_at = timezone.now()
    eng.save(update_fields=["last_seen_at"])
    n = ingest_samples(eng, request.data or {})
    return Response({"ingested": n})


SNMP_POLL_INTERVAL_SECONDS = 900  # how often an Outpost re-runs SNMP discovery
SWEEP_INTERVAL_SECONDS = 600  # how often an Outpost re-runs subnet discovery


def build_snmp_work(engine) -> list[dict]:
    """The SNMP targets - devices and VMs - this engine should poll, each with
    its resolved (site/location-scoped) credentials. No claiming - SNMP
    discovery is periodic and idempotent (last write wins), so a re-poll is
    harmless.

    Every item travels in the ``devices`` list keyed by ``device_id``, a VM's
    included: an agent fetches whatever address it is given and echoes that id
    back, so one that predates VM targets polls them unchanged. ``kind`` says
    which the id is; an agent may echo it, and one that does not is resolved
    by the id alone (``outpost_snmp_results_view``)."""
    from .engines import targets_for_engine

    work = []
    for target in targets_for_engine(engine):
        profile, _source = target.resolve_profile(engine.tenant)
        if profile is None:
            continue
        address = target.address()
        if not address:
            continue
        work.append({
            "device_id": str(target.id),
            "kind": target.kind,
            "target": address,
            "version": profile.version,
            # The profile's params plus, in per-VLAN "always" mode, the VLAN
            # hint (#284). An agent that predates MAC tracking ignores keys it
            # doesn't know.
            "params": target.params(profile),
            "secret_params": profile.secret_params or {},
            "timeout_ms": profile.timeout_ms,
        })
    return work


@extend_schema(
    summary="This Outpost's SNMP discovery targets and resolved credentials",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The SNMP targets (devices and VMs) to poll and the re-poll interval.",
    ),
)
@api_view(["GET"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_snmp_work_view(request):
    """This Outpost's SNMP discovery targets + credentials (its tenant/scope
    only). The agent fetches facts/interfaces/topology for each and posts back."""
    eng = request.auth
    eng.last_seen_at = timezone.now()
    # The pending "Poll now" request (#128) is served by this fetch.
    eng.snmp_requested_at = None
    eng.save(update_fields=["last_seen_at", "snmp_requested_at"])
    return Response({
        "devices": build_snmp_work(eng),
        "interval_seconds": SNMP_POLL_INTERVAL_SECONDS,
    })


@extend_schema(
    summary="Ingest SNMP results the Outpost fetched (same persistence as a local poll)",
    tags=["outpost"],
    request=inline_serializer(
        name="OutpostSnmpResultsRequest",
        fields={
            "results": serializers.ListField(
                child=inline_serializer(
                    name="OutpostSnmpResultItem",
                    fields={
                        "device_id": serializers.CharField(),
                        "kind": serializers.ChoiceField(
                            choices=["device", "vm"], required=False
                        ),
                    },
                ),
                required=False,
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The number of SNMP results ingested.",
    ),
)
@api_view(["POST"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_snmp_results_view(request):
    """Ingest SNMP results the Outpost fetched → the same persistence as a local
    poll (``persist_snmp_result``), for devices and VMs alike.

    Only for the targets this engine polls (``targets_for_engine``) - the set
    its work list hands out. Results carry learned MACs and ARP now (#284),
    so an agent's token must not be able to write sightings for a target in
    another site of its tenant, or one the core or another Outpost polls.
    Only the posted targets are checked, so the cost follows the results
    (#293). A row's ``kind``, when the agent echoes it, must match the target
    the id names; without it the id alone decides."""
    import uuid

    from .engines import targets_for_engine
    from .snmp_poll import persist_snmp_result
    from .snmp_target import KINDS

    eng = request.auth
    if not isinstance(request.data, dict):
        return Response({"detail": "Expected a JSON object."}, status=400)
    rows = request.data.get("results") or []
    if not isinstance(rows, list):
        return Response({"results": ["Expected a list."]}, status=400)
    ids = set()
    for r in rows:
        try:
            ids.add(uuid.UUID(str(r.get("device_id"))))
        except (AttributeError, ValueError):
            continue
    targets: dict = {}
    for t in targets_for_engine(eng, ids) if ids else []:
        targets.setdefault(str(t.id), {})[t.kind] = t
    ingested = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        by_kind = targets.get(str(r.get("device_id", "")))
        if not by_kind:  # unknown, another tenant, or not this engine's
            continue
        kind = r.get("kind")
        if kind is None:
            target = next(iter(by_kind.values())) if len(by_kind) == 1 else None
        else:
            target = by_kind.get(kind) if kind in KINDS else None
        if target is None:
            continue
        profile, _ = target.resolve_profile(eng.tenant)
        persist_snmp_result(eng.tenant, profile, r, **target.store())
        ingested += 1
    return Response({"ingested": ingested})


@extend_schema(
    summary="Discovery prefixes this Outpost should ICMP-sweep",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The prefixes to sweep and the re-sweep interval.",
    ),
)
@api_view(["GET"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_sweep_work_view(request):
    """Discovery prefixes this Outpost should ICMP-sweep (its scope, due, sized).
    The agent sweeps each locally and posts live IPs to ``/discovered``."""
    from .discovery import sweep_work_for_engine

    eng = request.auth
    # Clear the on-demand request - the agent is handling it now.
    eng.last_seen_at = timezone.now()
    eng.sweep_requested_at = None
    eng.save(update_fields=["last_seen_at", "sweep_requested_at"])
    _sweep_polled(eng)
    work = sweep_work_for_engine(eng)
    sweeps.handed_out(w["prefix_id"] for w in work)
    return Response({
        "prefixes": work,
        "interval_seconds": SWEEP_INTERVAL_SECONDS,
    })


def _sweep_polled(eng) -> None:
    """The Outpost's next round is counted from here."""
    MonitoringEngine.objects.filter(pk=eng.pk).update(sweep_polled_at=timezone.now())


@extend_schema(
    summary="Ingest an Outpost's sweep results (create IPs for new responders)",
    tags=["outpost"],
    request=inline_serializer(
        name="OutpostDiscoveredRequest",
        fields={
            "results": serializers.ListField(
                child=inline_serializer(
                    name="OutpostDiscoveredItem",
                    fields={
                        "prefix_id": serializers.CharField(),
                        "alive": serializers.ListField(
                            child=serializers.CharField(), required=False
                        ),
                    },
                ),
                required=False,
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The number of IP addresses created.",
    ),
)
@api_view(["POST"])
@authentication_classes([OutpostAuthentication])
@permission_classes([IsAuthenticated])
def outpost_discovered_view(request):
    """Ingest an Outpost's sweep results - create IPs for new responders through
    the same path as a local sweep. Scoped to the engine's tenant."""
    from .discovery import ingest_discovered

    eng = request.auth
    created = 0
    for row in request.data.get("results") or []:
        pid = row.get("prefix_id")
        if pid:
            created += ingest_discovered(pid, row.get("alive") or [], eng.tenant)
    _sweep_polled(eng)
    return Response({"created": created})


# ─── package store: install script + artifact download ──────────────────────

def _is_binary_release(release: OutpostRelease) -> bool:
    """A file release whose artifact isn't a Python package = a single binary."""
    return release.source == OutpostRelease.FILE and not (
        release.artifact and release.artifact.name.endswith((".whl", ".tar.gz"))
    )


#: The service account the installer runs the agent as (agent 0.10+ and the
#: agent's ``migrate-service-user`` use the same name and the same block).
OUTPOST_SERVICE_USER = "danbyte-outpost"
#: [Service] hardening of the installed unit. The agent needs no privilege:
#: ICMP uses unprivileged datagram sockets, it binds no port, nmap runs with
#: --unprivileged. Keep in step with the agent's ``service_user.HARDENING``.
OUTPOST_UNIT_HARDENING = (
    ("NoNewPrivileges", "yes"),
    ("CapabilityBoundingSet", ""),
    ("AmbientCapabilities", ""),
    ("ProtectSystem", "strict"),
    ("ProtectHome", "read-only"),
    ("PrivateTmp", "yes"),
    ("PrivateDevices", "yes"),
    ("ProtectKernelTunables", "yes"),
    ("ProtectKernelModules", "yes"),
    ("ProtectKernelLogs", "yes"),
    ("ProtectControlGroups", "yes"),
    ("ProtectClock", "yes"),
    ("ProtectHostname", "yes"),
    ("RestrictSUIDSGID", "yes"),
    ("RestrictNamespaces", "yes"),
    ("RestrictRealtime", "yes"),
    ("LockPersonality", "yes"),
    ("RestrictAddressFamilies", "AF_INET AF_INET6 AF_UNIX AF_NETLINK"),
    ("UMask", "0077"),
)


#: The script that hardens this server also hardens an Outpost's machine.
HARDEN_SCRIPT = Path(settings.BASE_DIR) / "scripts" / "danbyte-harden"


def _harden_source() -> str | None:
    try:
        return HARDEN_SCRIPT.read_text()
    except OSError:
        return None


def _harden_files(source: str) -> str:
    """Shell lines that write danbyte-harden into a new directory that only root
    can open, ``$HARDEN_DIR``. It travels inside the generated script: the same
    answer over the same TLS connection that root already trusts, so there is no
    second download to check and nothing in a directory of the service account.
    The commands that run it come after it, so half a download runs nothing."""
    return f"""command -v python3 >/dev/null 2>&1 || {{
  echo "install: hardening needs Python 3: apt install python3. Nothing was changed." >&2
  exit 1
}}
HARDEN_DIR="$(umask 077; mktemp -d /run/danbyte-harden.XXXXXX)"
trap 'rm -rf "$HARDEN_DIR"' EXIT
cat >"$HARDEN_DIR/danbyte-harden" <<'DANBYTE_HARDEN_END'
{source.rstrip()}
DANBYTE_HARDEN_END
"""


def _render_harden_script(source: str) -> str:
    """Hardens a machine that has its Outpost already. Its options are those of
    danbyte-harden."""
    return f"""#!/bin/sh
# Danbyte Outpost: harden this machine
set -eu
[ "$(id -u)" -eq 0 ] || {{ echo "Run it as root (sudo)." >&2; exit 1; }}
{_harden_files(source)}python3 -I "$HARDEN_DIR/danbyte-harden" --outpost "$@" </dev/null
"""


def _render_install_script(base: str, release: OutpostRelease, harden: str | None = None) -> str:
    """A POSIX-sh installer: install the Outpost (single binary, a Python
    package, or a git ref), drop a systemd unit wired to this instance + the
    token, and start it. Run as
    `curl -fsSL <base>/api/outpost/install.sh?v=<ver> | sudo sh -s -- --token=X`.

    The agent runs as the system account ``danbyte-outpost`` with no
    capabilities. For the single binary its directory belongs to that account
    so the agent can update itself, which makes it a directory root must never
    run anything from or write through: root takes the directory back while it
    installs, stages the download in a private directory inside it and renames
    it into place, so nothing the account left there is followed. Re-running
    it on an install that ran as root is the migration; when the service does
    not then stay up as the account, the old unit and ownership come back.

    ``harden`` is the text of danbyte-harden, to lock down the machine too. It
    asks before anything is installed. Without it the script is the same as
    ever, to the byte."""
    h_args = h_ask = h_end = ""
    h_trap = "trap - EXIT"
    h_stage = 'rm -rf "$STAGE"'
    if harden is not None:
        # Collected in the positional parameters: no answer is read by a shell.
        h_args = """set -- "$@" --end-of-options--
while [ "$1" != --end-of-options-- ]; do
  a="$1"
  shift
  case "$a" in
    --token=*|--url=*|--insecure|--harden) ;;
    --allow-ssh=*|--keep-open=*|--ssh-keys-only|--no-ssh-keys-only|-y|--yes) set -- "$@" "$a" ;;
    *) echo "install: unknown option: $a" >&2; exit 1 ;;
  esac
done
shift
"""
        h_ask = (_harden_files(harden)
                 + 'python3 -I "$HARDEN_DIR/danbyte-harden" --outpost --danbyte=no '
                   '--save "$HARDEN_DIR/answers" "$@" </dev/null\n'
                   'HARDEN_YES=""\n'
                   'for a in "$@"; do case "$a" in -y|--yes) HARDEN_YES=-y ;; esac; done\n')
        h_trap = "trap 'rm -rf \"$HARDEN_DIR\"' EXIT"
        h_stage = 'rm -rf "$STAGE" "$HARDEN_DIR"'
        h_end = ('python3 -I "$HARDEN_DIR/danbyte-harden" --outpost '
                 '--answers "$HARDEN_DIR/answers" $HARDEN_YES </dev/null\n')
    # $CURLK / $RUNARGS are set at runtime from --insecure (self-signed TLS).
    download = (
        f'curl -fsSL $CURLK "$OUTPOST_URL/api/outpost/download/{release.version}/" '
        f'-H "Authorization: Bearer $TOKEN"'
    )
    if _is_binary_release(release):
        # No Python needed - drop the binary and run it directly. Renaming it
        # into place means updating a running Outpost never hits "text file
        # busy" (the running process keeps the old inode).
        install = (
            'echo "Fetching the Outpost binary"\n'
            f'{download} -o "$STAGE/danbyte-outpost"\n'
            'chmod 0755 "$STAGE/danbyte-outpost"\n'
            'rm -f "$PREFIX/danbyte-outpost.new"\n'
            'mv -f "$STAGE/danbyte-outpost" "$PREFIX/danbyte-outpost"\n'
            'SELFUPDATE=1'
        )
        exec_start = "$PREFIX/danbyte-outpost run $RUNARGS"
    else:
        if release.source == OutpostRelease.GIT:
            fetch, pkg = "", f'"git+{release.git_url}@{release.git_ref or "main"}"'
        else:
            fetch = f'{download} -o "$STAGE/danbyte-outpost.pkg"\n'
            pkg = '"$STAGE/danbyte-outpost.pkg"'
        install = (
            '# A venv someone other than root could have changed is rebuilt.\n'
            'if [ -L "$PREFIX/venv" ] || { [ -e "$PREFIX/venv" ] && '
            '[ -n "$(find "$PREFIX/venv" ! -user root -print 2>/dev/null | head -n 1)" ]; }; '
            'then rm -rf "$PREFIX/venv"; fi\n'
            'python3 -m venv "$PREFIX/venv"\n'
            '"$PREFIX/venv/bin/pip" install --quiet --upgrade pip\n'
            f'{fetch}'
            f'"$PREFIX/venv/bin/pip" install --quiet {pkg}'
        )
        exec_start = "$PREFIX/venv/bin/danbyte-outpost run $RUNARGS"
    hardening = "\n".join(f"{k}={v}" for k, v in OUTPOST_UNIT_HARDENING)
    return f"""#!/bin/sh
# Danbyte Outpost installer - version {release.version}
# Self-signed Danbyte? add --insecure (and fetch this script with `curl -k`).
set -eu
umask 022
OUTPOST_URL="{base}"
TOKEN="${{OUTPOST_TOKEN:-}}"
INSECURE=""
SVC_USER="{OUTPOST_SERVICE_USER}"
ENVF=/etc/danbyte-outpost/env
UNIT=/etc/systemd/system/danbyte-outpost.service
BACKUP=/etc/danbyte-outpost/danbyte-outpost.service.root-backup
for a in "$@"; do
  case "$a" in
    --token=*) TOKEN="${{a#--token=}}" ;;
    --url=*)   OUTPOST_URL="${{a#--url=}}" ;;
    --insecure) INSECURE=1 ;;
  esac
done
# A re-run on an installed Outpost keeps its token.
if [ -z "$TOKEN" ] && [ -f "$ENVF" ]; then
  TOKEN="$(sed -n 's/^OUTPOST_TOKEN=//p' "$ENVF" | head -n 1)"
fi
{h_args}[ -n "$TOKEN" ] || {{ echo "install: --token=<TOKEN> is required" >&2; exit 1; }}
[ "$(id -u)" -eq 0 ] || {{ echo "install: run it as root (sudo)" >&2; exit 1; }}
PREFIX="${{OUTPOST_PREFIX:-/opt/danbyte-outpost}}"
case "$PREFIX" in
  /*) ;;
  *) echo "install: OUTPOST_PREFIX must be an absolute path" >&2; exit 1 ;;
esac
if [ -L "$PREFIX" ]; then
  echo "install: $PREFIX is a symlink; point OUTPOST_PREFIX at a real directory" >&2
  exit 1
fi
{h_ask}
CURLK=""
RUNARGS=""
if [ -n "$INSECURE" ]; then CURLK="-k"; RUNARGS="--insecure"; fi

# The service account: no login shell, no home.
if ! id -u "$SVC_USER" >/dev/null 2>&1; then
  NOLOGIN=/usr/sbin/nologin
  [ -x "$NOLOGIN" ] || NOLOGIN=/sbin/nologin
  [ -x "$NOLOGIN" ] || NOLOGIN=/bin/false
  if command -v useradd >/dev/null 2>&1; then
    useradd --system --user-group --no-create-home --home-dir /nonexistent \\
      --shell "$NOLOGIN" "$SVC_USER"
  elif command -v adduser >/dev/null 2>&1; then
    adduser --system --group --no-create-home --home /nonexistent \\
      --shell "$NOLOGIN" "$SVC_USER"
  else
    echo "install: no useradd or adduser; create the system user $SVC_USER first" >&2
    exit 1
  fi
fi
SVC_UID="$(id -u "$SVC_USER")"
SVC_GID="$(id -g "$SVC_USER")"
[ "$SVC_UID" -ne 0 ] || {{ echo "install: $SVC_USER has uid 0" >&2; exit 1; }}

# Root owns $PREFIX while it writes there and stages in a private directory
# inside it, so a file the service account left behind is never followed.
mkdir -p "$PREFIX"
chown root:root "$PREFIX"
chmod 0755 "$PREFIX"
STAGE="$(mktemp -d "$PREFIX/.install.XXXXXX")"
trap '{h_stage}' EXIT
SELFUPDATE=0

echo "Installing Danbyte Outpost {release.version} into $PREFIX"
{install}
rm -rf "$STAGE"
{h_trap}

# Self-update: the binary's own directory goes to the service account. Only a
# directory of its own; anything else stays root's and self-update stays off.
RWPATHS=""
if [ "$SELFUPDATE" = 1 ]; then
  if [ "$(basename "$PREFIX")" = "danbyte-outpost" ]; then
    RWPATHS="ReadWritePaths=$PREFIX"
  else
    SELFUPDATE=0
    echo "install: $PREFIX is not a directory of its own; self-update stays off" >&2
  fi
fi

# Credentials go in a root-only env file, never on the command line. systemd
# reads it before it drops to the service account, which cannot read it.
install -d -m 700 -o root -g root /etc/danbyte-outpost
umask 077
cat >/etc/danbyte-outpost/env <<ENVFILE
OUTPOST_URL=$OUTPOST_URL
OUTPOST_TOKEN=$TOKEN
ENVFILE
chmod 600 /etc/danbyte-outpost/env
umask 022

# A unit that ran as root is kept, to go back to if the new one fails.
MIGRATING=""
if [ -f "$UNIT" ]; then
  OLD_USER="$(sed -n 's/^[[:space:]]*User=[[:space:]]*//p' "$UNIT" | tail -n 1)"
  case "$OLD_USER" in
    ""|root|0)
      if ! grep -Eqi '^[[:space:]]*DynamicUser=(yes|true|1|on)' "$UNIT"; then
        MIGRATING=1
        [ -f "$BACKUP" ] || install -m 600 "$UNIT" "$BACKUP"
      fi ;;
  esac
fi

# ExecStart still needs $PREFIX/$RUNARGS expanded at install time; the unit
# contains no secret (URL + token live in the 0600 env file).
cat >"$UNIT" <<UNIT
[Unit]
Description=Danbyte Outpost
After=network-online.target
Wants=network-online.target
[Service]
EnvironmentFile=/etc/danbyte-outpost/env
ExecStart={exec_start}
Restart=always
RestartSec=10
User=$SVC_USER
Group=$SVC_USER
$RWPATHS
{hardening}
[Install]
WantedBy=multi-user.target
UNIT
chmod 644 "$UNIT"
if [ "$SELFUPDATE" = 1 ]; then
  chown "$SVC_USER:$SVC_USER" "$PREFIX/danbyte-outpost"
  chown "$SVC_USER:$SVC_USER" "$PREFIX"
fi

# ICMP needs no capability, only a group inside net.ipv4.ping_group_range.
if [ -r /proc/sys/net/ipv4/ping_group_range ]; then
  # One read: a sysctl file answers nothing past offset 0.
  set -- $(cat /proc/sys/net/ipv4/ping_group_range)
  LO="${{1:-}}"
  HI="${{2:-}}"
  if [ -n "$HI" ] && {{ [ "$SVC_GID" -lt "$LO" ] || [ "$SVC_GID" -gt "$HI" ]; }}; then
    echo "install: net.ipv4.ping_group_range is $LO $HI and leaves out gid $SVC_GID:" >&2
    echo "  ICMP checks will report unknown. To allow it:" >&2
    echo "  echo 'net.ipv4.ping_group_range = 0 2147483647' | sudo tee /etc/sysctl.d/99-danbyte-outpost.conf && sudo sysctl --system" >&2
  fi
fi

prop() {{ systemctl show -p "$1" danbyte-outpost 2>/dev/null | sed 's/^[^=]*=//'; }}
healthy() {{
  n0="$(prop NRestarts)"
  i=0
  while [ "$i" -lt 15 ]; do
    sleep 1
    i=$((i + 1))
    [ "$(prop ActiveState)" != failed ] || return 1
  done
  [ "$(prop ActiveState)" = active ] && [ "$(prop SubState)" = running ] || return 1
  [ -z "$n0" ] || [ "$(prop NRestarts)" = "$n0" ] || return 1
  pid="$(prop MainPID)"
  [ "${{pid:-0}}" -gt 0 ] 2>/dev/null || return 1
  [ "$(awk '/^Uid:/ {{ print $2 }}' "/proc/$pid/status" 2>/dev/null)" = "$SVC_UID" ]
}}

systemctl daemon-reload
systemctl enable danbyte-outpost >/dev/null 2>&1 || true
# `restart` (not `enable --now`) so a re-install always picks up the new binary
# **and the new token** - an already-running unit wouldn't otherwise reload.
systemctl restart danbyte-outpost
echo "Waiting for the Outpost to stay up as $SVC_USER"
if ! healthy; then
  if [ -n "$MIGRATING" ]; then
    echo "install: the Outpost did not stay up as $SVC_USER; going back to the root unit" >&2
    install -m 644 "$BACKUP" "$UNIT"
    chown root:root "$PREFIX"
    chown -h root:root "$PREFIX/danbyte-outpost" 2>/dev/null || true
    systemctl daemon-reload
    systemctl restart danbyte-outpost || true
  fi
  echo "install: see journalctl -u danbyte-outpost -n 50" >&2
  exit 1
fi
echo "Danbyte Outpost {release.version} installed and running as $SVC_USER."
if [ "$SELFUPDATE" = 1 ]; then
  echo "$PREFIX belongs to $SVC_USER: never run the binary in it with sudo."
fi
{h_end}"""


@extend_schema(
    summary="Generated POSIX-sh Outpost installer script",
    tags=["outpost"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="v",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Release version to install; defaults to the default release.",
        ),
        OpenApiParameter(
            name="harden",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="`1` for a script that also hardens the machine.",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.STR,
        description="The rendered shell installer script (text/x-shellscript).",
    ),
)
@api_view(["GET"])
@permission_classes([AllowAny])
def outpost_install_script_view(request):
    """`GET /outpost/install.sh?v=<version>` → the generated installer (the
    version, or the default). The token is supplied by the operator at run time,
    so the script itself isn't secret."""
    v = request.GET.get("v")
    release = (
        OutpostRelease.objects.filter(version=v).first()
        if v
        else OutpostRelease.default()
    )
    if release is None:
        return HttpResponse(
            "# No Outpost release is configured on this Danbyte instance.\n"
            "# Upload one under Governance -> Monitoring engines -> Versions.\n",
            content_type="text/plain",
            status=404,
        )
    harden = None
    if request.GET.get("harden") == "1":
        harden = _harden_source()
        if harden is None:
            return HttpResponse(NO_HARDEN, content_type="text/plain", status=404)
    base = request.build_absolute_uri("/").rstrip("/")
    return HttpResponse(
        _render_install_script(base, release, harden),
        content_type="text/x-shellscript",
    )


NO_HARDEN = "# This Danbyte has no scripts/danbyte-harden.\n"


@extend_schema(
    summary="Script that hardens the machine of an Outpost",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.STR,
        description="Shell script (text/x-shellscript). It holds no secret.",
    ),
)
@api_view(["GET"])
@permission_classes([AllowAny])
def outpost_harden_script_view(request):
    """`GET /outpost/harden.sh`: for an Outpost that is installed already, and
    for one that Danbyte reaches over SSH."""
    source = _harden_source()
    if source is None:
        return HttpResponse(NO_HARDEN, content_type="text/plain", status=404)
    return HttpResponse(_render_harden_script(source), content_type="text/x-shellscript")


@extend_schema(
    summary="Download the stored Outpost build artifact for a version",
    tags=["outpost"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.BINARY,
        description=(
            "The build artifact as a file download (valid Outpost token or "
            "signed-in admin required)."
        ),
    ),
)
@api_view(["GET"])
# Session only, so the default JWT auth doesn't reject the Outpost's raw Bearer
# token; the token is checked inline below.
@authentication_classes([SessionAuthentication])
@permission_classes([AllowAny])  # auth handled inline (Outpost token OR admin)
def outpost_download_view(request, version):
    """`GET /outpost/download/<version>/` → the stored build artifact. Allowed
    for a valid Outpost token or a signed-in admin."""
    from auth_api.permissions import can_manage_admin

    release = OutpostRelease.objects.filter(
        version=version, source=OutpostRelease.FILE
    ).first()
    if release is None or not release.artifact:
        raise Http404("No such Outpost build.")

    token_ok = engine_for_token(_bearer(request), pull_only=False) is not None
    admin_ok = (
        getattr(request.user, "is_authenticated", False)
        and can_manage_admin(request.user, None)
    )
    if not (token_ok or admin_ok):
        return Response({"detail": "Outpost token or admin required."}, status=401)

    return FileResponse(
        release.artifact.open("rb"),
        as_attachment=True,
        filename=f"danbyte-outpost-{version}{_ext(release.artifact.name)}",
    )


def _ext(name: str) -> str:
    for e in (".tar.gz", ".whl", ".tar", ".zip"):
        if name.endswith(e):
            return e
    return ""
