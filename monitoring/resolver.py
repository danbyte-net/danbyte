"""Effective-check resolution.

``resolve_effective_checks(ip)`` answers: *which checks actually run against
this IP, and with what parameters?* It unions the checks assigned directly to
the IP with those inherited from every enclosing prefix, then resolves
conflicts.

Rules (see acceptance criteria in the build brief):

* A check assigned to a prefix applies to every child IP in its
  containment tree (``apply_to_children=True``), unless the IP is in that
  assignment's ``exclusions``.
* **Most-specific wins.** For a given template, the applicable assignment from
  the longest-prefix-length scope wins; a *direct* IP assignment is more
  specific than any prefix.
* The winning assignment decides whether the check runs: ``enabled=False`` on
  it (or the IP being excluded by it) disables the check - i.e. a per-IP
  disable removes an inherited check.
* Routing context matters: a prefix only encloses an IP when their VRFs match
  (both NULL = the Global VRF).

Prefixes form a tree by CIDR containment (there is no parent FK), so enclosing
prefixes are found with the ``ipaddress`` module rather than a pointer walk.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING

from django.db.models import Prefetch

from core.batch_memo import active as batching
from core.batch_memo import remember

from .models import (
    CheckAssignment,
    CheckTemplate,
    MonitoringDenySubnet,
    MonitoringPolicy,
    MonitoringProfile,
)
from .policy_scopes import filters_pass, hardware_names, scope_for

if TYPE_CHECKING:  # pragma: no cover
    from api.models import IPAddress, Prefix

    from .models import CheckTemplate


# A direct IP assignment beats any prefix. IPv6 host masks top out at 128, so
# 129 sits above every real prefix length in the most-specific ordering.
_DIRECT_SPECIFICITY = 129

# Stable slug for the per-tenant fallback reachability check. Created on demand
# the first time an empty-but-enabled policy needs it.
_DEFAULT_PING_SLUG = "default-reachability"


def default_ping_template(tenant_id):
    """The tenant's fallback ICMP reachability template, created on demand.

    An enabled MonitoringPolicy with no profiles/templates resolves to this so
    that "Monitor on" always produces at least a ping - instead of silently
    doing nothing. Idempotent (unique per tenant+slug)."""
    from .models import CheckKind, CheckTemplate

    obj, _ = CheckTemplate.objects.get_or_create(
        tenant_id=tenant_id,
        slug=_DEFAULT_PING_SLUG,
        defaults={"name": "Reachability (ping)", "kind": CheckKind.ICMP},
    )
    return obj


@dataclass
class ResolvedCheck:
    """One effective check for an IP - a template plus the assignment that won,
    with template values overlaid by that assignment's overrides."""

    template: "CheckTemplate"
    assignment: CheckAssignment | None
    source: str  # "direct" | "inherited" | "policy"
    prefix: "Prefix | None" = None  # origin prefix for inherited checks
    _overrides: dict = field(default_factory=dict, repr=False)
    #: For an SSH check that signs in: the host keys it may sign in to
    #: (``host_key_trust.for_check``). ``None``: nobody asked, so it doesn't.
    host_keys: list | None = field(default=None, repr=False)

    @property
    def kind(self) -> str:
        return self.template.kind

    def _ov(self, key: str, default):
        val = self._overrides.get(key)
        return val if val is not None else default

    @property
    def interval_seconds(self) -> int:
        return int(self._ov("interval_seconds", self.template.interval_seconds))

    @property
    def interval_ms(self) -> int | None:
        """The fast-lane interval, or None for the minute beat. An assignment
        may set one (or clear the template's with ``0``)."""
        raw = self._ov("interval_ms", self.template.interval_ms)
        try:
            value = int(raw) if raw is not None else None
        except (TypeError, ValueError):
            value = None
        return value or None

    @property
    def record_every_seconds(self) -> int:
        return max(int(self._ov("record_every_seconds", self.template.record_every_seconds)), 5)

    @property
    def timeout_ms(self) -> int:
        return int(self._ov("timeout_ms", self.template.timeout_ms))

    @property
    def rise(self) -> int:
        return int(self._ov("rise", self.template.rise))

    @property
    def fall(self) -> int:
        return int(self._ov("fall", self.template.fall))

    @property
    def degraded_enabled(self) -> bool:
        return bool(self._ov("degraded_enabled", self.template.degraded_enabled))

    @cached_property
    def params(self) -> dict:
        """Template params shallow-merged with the assignment's param overrides."""
        merged = dict(self.template.params or {})
        merged.update((self._overrides.get("params") or {}))
        return merged

    @property
    def signs_in(self) -> bool:
        from .host_key_trust import signs_in

        return self.kind == "ssh" and signs_in(self.template.secret_params)

    @property
    def run_params(self) -> dict:
        """``params`` with, for an SSH check that signs in, the host keys it may
        sign in to."""
        return {**self.params, "host_keys": self.host_keys or []} if self.signs_in \
            else self.params

    @property
    def secret_params(self) -> dict:
        """Without the password of an SSH check whose host key nobody accepted:
        what isn't handed out can't be sent."""
        if self.signs_in and not self.host_keys:
            return {}
        return self.template.secret_params or {}


@dataclass
class _Candidate:
    assignment: CheckAssignment | None
    template: "CheckTemplate | None"
    specificity: int  # prefix masklen, or 129 for a direct IP assignment
    source: str  # "direct" | "inherited" | "policy"
    prefix: "Prefix | None"
    excluded: bool  # IP sits in this assignment's exclusions
    _overrides: dict = field(default_factory=dict)  # policy-level, e.g. interval


def _parse_addr(ip: "IPAddress"):
    try:
        # Tolerate a mask. The column is a GenericIPAddressField and should
        # never hold one, but it validates on full_clean rather than on save,
        # so an import or a shell can put one there - and every prefix policy
        # and inherited assignment then silently missed that address.
        return ipaddress.ip_address(str(ip.ip_address).split("/")[0])
    except (ValueError, TypeError):
        return None


class PrefixIndex:
    """A tenant's prefixes, loaded once and bucketed by VRF, family and
    length, so the prefixes enclosing an address cost one dictionary lookup
    per distinct length in that VRF - not a scan of every prefix row per
    address (#198). Build one per materialise pass and hand it down.

    ``vrf_id=...`` limits the load to one VRF for a single-address lookup."""

    _ALL = object()

    def __init__(self, tenant_id, vrf_id=_ALL):
        from api.models import Prefix

        qs = Prefix.objects.filter(tenant_id=tenant_id)
        if vrf_id is not self._ALL:
            qs = qs.filter(vrf_id=vrf_id)
        self._nets: dict[tuple, dict] = {}   # (vrf, version, len) -> {network: prefix}
        self._lens: dict[tuple, list[int]] = {}   # (vrf, version) -> lengths, longest first
        for pfx in qs:
            net = pfx.network
            if net is None:
                continue
            self._nets.setdefault((pfx.vrf_id, net.version, net.prefixlen), {})[net] = pfx
        for vrf, version, plen in self._nets:
            self._lens.setdefault((vrf, version), []).append(plen)
        for lens in self._lens.values():
            lens.sort(reverse=True)

    def enclosing(self, ip: "IPAddress") -> list["Prefix"]:
        """The prefixes containing ``ip`` in its VRF, most-specific first."""
        addr = _parse_addr(ip)
        if addr is None:
            return []
        out = []
        for plen in self._lens.get((ip.vrf_id, addr.version), ()):
            net = ipaddress.ip_network(f"{addr}/{plen}", strict=False)
            pfx = self._nets[(ip.vrf_id, addr.version, plen)].get(net)
            if pfx is not None:
                out.append(pfx)
        return out


def _enclosing_prefixes(ip: "IPAddress", index: PrefixIndex | None = None) -> list["Prefix"]:
    """Every prefix in the IP's tenant + VRF whose network contains the IP,
    most-specific first. Computed by CIDR containment (no parent FK). With
    no ``index`` the IP's VRF is loaded for this one lookup."""
    if index is None:
        index = PrefixIndex(ip.tenant_id, vrf_id=ip.vrf_id)
    return index.enclosing(ip)


def _in_policy_deny(ip: "IPAddress") -> bool:
    try:
        addr = ipaddress.ip_address(ip.ip_address)
    except (ValueError, TypeError):
        return False
    return any(addr.version == net.version and addr in net for net in remember(
        ("monitoring-deny", ip.tenant_id, ip.vrf_id), [MonitoringDenySubnet],
        lambda: _deny_networks(ip.tenant_id, ip.vrf_id)))


def _deny_networks(tenant_id, vrf_id) -> list:
    nets = []
    for row in MonitoringDenySubnet.objects.filter(tenant_id=tenant_id, vrf_id=vrf_id):
        try:
            nets.append(ipaddress.ip_network(row.cidr, strict=False))
        except ValueError:
            continue
    return nets


def _policies(tenant_id) -> list:
    """The tenant's enabled policies. The enabled-only filter has to be in the
    prefetch: `policy.templates.filter(...)` ignores a prefetch and re-queries
    per policy, per IP - which, with one enabled policy making every IP in the
    tenant a candidate, is the difference between a handful of queries and
    thousands."""
    return list(MonitoringPolicy.objects.filter(
        tenant_id=tenant_id, enabled=True
    ).prefetch_related(
        Prefetch("templates", queryset=CheckTemplate.objects.filter(enabled=True)),
        Prefetch(
            "profiles",
            queryset=MonitoringProfile.objects.filter(enabled=True).prefetch_related(
                Prefetch(
                    "templates",
                    queryset=CheckTemplate.objects.filter(enabled=True),
                )
            ),
        ),
    ))


def _assignments(tenant_id) -> tuple[dict, dict]:
    """Every assignment of the tenant, by address and by prefix."""
    by_ip: dict = {}
    by_prefix: dict = {}
    for a in CheckAssignment.objects.filter(
            tenant_id=tenant_id).select_related("template").prefetch_related("exclusions"):
        if a.ip_address_id:
            by_ip.setdefault(a.ip_address_id, []).append(a)
        elif a.prefix_id:
            by_prefix.setdefault(a.prefix_id, []).append(a)
    return by_ip, by_prefix


def _assigned(ip: "IPAddress", prefix_ids) -> tuple[list, list]:
    """The assignments on this address and on these prefixes. In a batch of
    addresses the tenant's are read once."""
    if not batching():
        inherited = CheckAssignment.objects.filter(prefix_id__in=prefix_ids).select_related(
            "template").prefetch_related("exclusions") if prefix_ids else []
        return (list(CheckAssignment.objects.filter(ip_address=ip).select_related("template")),
                list(inherited))
    by_ip, by_prefix = remember(
        ("monitoring-assignments", ip.tenant_id), [CheckAssignment, CheckTemplate],
        lambda: _assignments(ip.tenant_id))
    return by_ip.get(ip.id, []), [a for pk in prefix_ids for a in by_prefix.get(pk, ())]


def _target_ok(policy, ip, device) -> bool:
    """Device/type/role policies apply only to the device IPs their target
    selects (all IPs / interface IPs / primary / OOB).

    Every caller checks ``device`` first, so the guard below is unreachable
    today - it is here because a scope that matches without a device (a
    site one, say) would otherwise fail with an AttributeError deep in
    resolution rather than simply not matching.
    """
    t = policy.target
    if t == MonitoringPolicy.TARGET_INTERFACES:
        return ip.assigned_interface_id is not None
    if device is None:
        # No device means no primary and no OOB to be one of.
        return t == MonitoringPolicy.TARGET_ALL
    if t == MonitoringPolicy.TARGET_PRIMARY:
        return device.primary_ip_id == ip.id
    if t == MonitoringPolicy.TARGET_OOB:
        return device.oob_ip_id == ip.id
    return True  # TARGET_ALL


def policy_match(policy, ip, device, enclosing, device_tags=None, device_hardware=None):
    """Whether ``policy``'s scope and filters take this address:
    ``(specificity, prefix)`` when they do, ``None`` when not.

    The one answer to "is this address in that scope". The policy resolver
    below asks it per policy, and discovery asks it for a profile scoped by
    the same kinds (``discovery.shared_scope``) - so a device-role profile
    and a device-role policy cannot disagree about which devices hold the
    role. ``device_tags`` and ``device_hardware`` are zero-argument callables,
    read only when a filter needs them; ``enclosing`` is the address's
    prefixes, most specific first (only a prefix scope reads it).
    """
    def tags() -> set:
        if not getattr(policy, "match_tags", None):
            return set()
        return device_tags() if device_tags is not None else (
            {t.slug for t in device.tags.all()} if device is not None else set())

    def hardware() -> set:
        if not getattr(policy, "match_hardware", ""):
            return set()
        return device_hardware() if device_hardware is not None else hardware_names(device)

    scope = scope_for(policy.scope)
    if scope is None:
        # A scope the registry no longer knows. Skipping it is the safe
        # reading - a policy nobody can explain must not quietly apply.
        return None
    if scope.rank is None:
        # Prefix: its rank is the mask length, so it needs the enclosing
        # list rather than a plain comparison.
        if not policy.prefix_id or not filters_pass(policy, ip, device, tags(), hardware()):
            return None
        pfx = next((p for p in enclosing if p.id == policy.prefix_id), None)
        if pfx is not None and pfx.network is not None:
            return pfx.network.prefixlen, pfx
        return None
    if scope.requires_device and device is None:
        return None
    if scope.honours_target and not _target_ok(policy, ip, device):
        return None
    if not filters_pass(policy, ip, device, tags(), hardware()):
        return None
    if scope.match is not None and scope.match(policy, ip, device):
        return scope.rank, None
    return None


def _policy_templates(ip: "IPAddress", enclosing: list["Prefix"]) -> list[_Candidate]:
    if _in_policy_deny(ip):
        return []

    device = getattr(ip, "assigned_device", None)
    policies = remember(
        ("monitoring-policies", ip.tenant_id),
        [MonitoringPolicy, MonitoringProfile, CheckTemplate], lambda: _policies(ip.tenant_id))
    candidates: list[_Candidate] = []
    # One read of the device's tags for the whole pass, and only when some
    # policy actually filters on them.
    _tags: dict = {}

    def device_tags() -> set:
        if "v" not in _tags:
            _tags["v"] = (
                {t.slug for t in device.tags.all()} if device is not None else set()
            )
        return _tags["v"]

    # Same shape for hardware: two reads per address, and only when a policy
    # asks. Never a query per policy.
    _hw: dict = {}

    def device_hardware() -> set:
        if "v" not in _hw:
            _hw["v"] = hardware_names(device)
        return _hw["v"]

    # Frequency override for this IP = the interval_seconds of the most-specific
    # applicable policy that sets one (a prefix beats VRF beats global). Applied
    # to every policy-sourced check, regardless of which policy the template
    # itself came from - "this prefix polls every N".
    interval_by_spec: list[tuple[int, int]] = []

    def add(policy: MonitoringPolicy, specificity: int, prefix=None) -> None:
        if policy.interval_seconds:
            interval_by_spec.append((specificity, policy.interval_seconds))
        templates = list(policy.templates.all())
        for profile in policy.profiles.all():
            templates.extend(list(profile.templates.all()))
        if not templates:
            # A "Follow global" policy (inherit) contributes nothing of its own
            # - it just rides the broader-scope policies (and may still carry a
            # frequency override, recorded above). An explicit "Monitor on"
            # policy with nothing selected means "just monitor reachability" -
            # fall back to the tenant's default ICMP ping so the toggle always
            # produces a check.
            if policy.inherit:
                return
            templates = [remember(("default-ping", ip.tenant_id), [CheckTemplate],
                                  lambda: default_ping_template(ip.tenant_id))]
        seen = set()
        for template in templates:
            if template.id in seen:
                continue
            seen.add(template.id)
            candidates.append(
                _Candidate(
                    assignment=None,
                    template=template,
                    specificity=specificity,
                    source="policy",
                    prefix=prefix,
                    excluded=False,
                )
            )

    for policy in policies:
        hit = policy_match(policy, ip, device, enclosing, device_tags, device_hardware)
        if hit is not None:
            add(policy, *hit)

    # Stamp the winning frequency override onto every policy candidate so the
    # scheduler can persist it per check-state without re-resolving.
    if interval_by_spec:
        _, interval = max(interval_by_spec, key=lambda t: t[0])
        for c in candidates:
            c._overrides = {"interval_seconds": interval}
    return candidates


def resolve_effective_checks(
    ip: "IPAddress", prefix_index: PrefixIndex | None = None
) -> list[ResolvedCheck]:
    """The checks that should actually run against ``ip`` right now.

    Returns only *enabled* effective checks - disabled / excluded ones are
    resolved away, not returned. Deterministic order: by template name.
    """
    candidates: list[_Candidate] = []

    enclosing = _enclosing_prefixes(ip, prefix_index)
    pfx_by_id = {p.id: p for p in enclosing}
    direct, inherited = _assigned(ip, list(pfx_by_id))

    # Direct IP assignments - highest specificity.
    for a in direct:
        if not a.template.enabled:
            continue
        candidates.append(
            _Candidate(a, None, _DIRECT_SPECIFICITY, "direct", None, excluded=False)
        )

    # Inherited from enclosing prefixes.
    for a in inherited:
        if not a.template.enabled or not a.apply_to_children:
            continue
        prefix = pfx_by_id[a.prefix_id]
        candidates.append(
            _Candidate(
                a,
                None,
                prefix.network.prefixlen,
                "inherited",
                prefix,
                excluded=any(ex.id == ip.id for ex in a.exclusions.all()),
            )
        )

    candidates.extend(_policy_templates(ip, enclosing))

    # Most-specific applicable assignment/policy per template wins; the winner decides
    # whether the check runs (enabled flag + exclusion).
    winners: dict[str, _Candidate] = {}
    for c in candidates:
        template = c.template or c.assignment.template
        tid = template.id
        cur = winners.get(tid)
        if cur is None or c.specificity > cur.specificity:
            winners[tid] = c

    resolved: list[ResolvedCheck] = []
    for c in winners.values():
        if (c.assignment is not None and not c.assignment.enabled) or c.excluded:
            continue  # winner disables the check for this IP
        template = c.template or c.assignment.template
        resolved.append(
            ResolvedCheck(
                template=template,
                assignment=c.assignment,
                source=c.source,
                prefix=c.prefix,
                _overrides=(
                    (c.assignment.overrides if c.assignment else c._overrides) or {}
                ),
            )
        )

    resolved.sort(key=lambda r: (r.template.name, str(r.template.id)))
    return resolved
