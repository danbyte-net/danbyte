"""Target-address policy for the check engine (SSRF guard).

The same checkers run in two places:

* on a **remote outpost agent**, deployed *inside* a customer's network to
  monitor local and internal hosts - reaching loopback / RFC1918 there is the
  whole point, and
* in the **central Danbyte server**, where a tenant-defined check target that
  points at ``127.0.0.1`` or an RFC1918 neighbour is an SSRF vector: the check
  result (status code, body-regex match) is an oracle onto internal services.

So the policy can't be hard-coded. This module keeps a process-wide policy that
**defaults to permissive** (the outpost's needs, and backward-compatible for
existing agents that never call :func:`configure`). The central process opts
into a stricter policy at startup via :func:`configure` - see
``monitoring/apps.py``.

The cloud-metadata endpoint (link-local ``169.254.0.0/16`` / ``fe80::/10``) and
the unspecified address are **always** refused: they are never a legitimate
monitoring target anywhere, and metadata is the top SSRF prize on a cloud host.
"""
from __future__ import annotations

import ipaddress

# Process-wide policy. Permissive by default (outpost semantics).
_BLOCK_INTERNAL = False
_ALLOWLIST: list[ipaddress._BaseNetwork] = []


def configure(*, block_internal: bool, allowlist: list[str] | None = None) -> None:
    """Set the process policy. Call once at startup.

    ``block_internal`` - also refuse loopback / private (RFC1918 + ULA) /
    reserved targets (the central-server posture). ``allowlist`` - CIDRs/IPs
    whose resolved addresses are permitted even when ``block_internal`` is on
    (e.g. an on-prem automation runner the operator explicitly trusts).
    """
    global _BLOCK_INTERNAL, _ALLOWLIST
    _BLOCK_INTERNAL = bool(block_internal)
    nets: list[ipaddress._BaseNetwork] = []
    for entry in allowlist or []:
        entry = entry.strip()
        if not entry:
            continue
        try:
            nets.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue  # ignore malformed entries rather than fail startup
    _ALLOWLIST = nets


# IANA special-purpose ranges that are never a public destination, listed
# explicitly so the answer does not depend on how a Python release classifies
# them. ``ipaddress`` reports RFC 6598 shared address space (CGNAT, Tailscale,
# NetBird) as neither private nor global, and the 192.0.0.9/.10 anycast
# assignments as global; both stay refused here.
_NON_PUBLIC_NETS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.88.99.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/128",
        "::1/128",
        "::/96",
        "::ffff:0:0:0/96",
        "64:ff9b:1::/48",
        "100::/64",
        "100:0:0:1::/64",
        "2001::/23",
        "2001:db8::/32",
        "3fff::/20",
        "5f00::/16",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
    )
)
_NAT64_WKP = ipaddress.ip_network("64:ff9b::/96")


def same_host_v4(addr: ipaddress._BaseAddress) -> ipaddress.IPv4Address | None:
    """The IPv4 host an IPv6 address stands for when it only carries one:
    IPv4-mapped (``::ffff:a.b.c.d``), SIIT-translated (``::ffff:0:a.b.c.d``),
    IPv4-compatible (``::a.b.c.d``) and NAT64 well-known prefix
    (``64:ff9b::a.b.c.d``)."""
    if addr.version != 6:
        return None
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    low = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    high = int(addr) >> 32
    if high in (0, 0xFFFF0000) and int(addr) > 1:
        return low
    if addr in _NAT64_WKP:
        return low
    return None


def embedded_v4(addr: ipaddress._BaseAddress) -> list[ipaddress.IPv4Address]:
    """Every IPv4 address an IPv6 address carries (the same-host forms above,
    6to4 and both Teredo ends), so a translated form of an internal address
    is judged like the address itself."""
    if addr.version != 6:
        return []
    out = []
    same = same_host_v4(addr)
    if same is not None:
        out.append(same)
    if addr.sixtofour is not None:
        out.append(addr.sixtofour)
    if addr.teredo is not None:
        out.extend(addr.teredo)
    return out


def _non_public_one(addr: ipaddress._BaseAddress) -> bool:
    return bool(
        any(addr in net for net in _NON_PUBLIC_NETS)
        or not addr.is_global
        or addr.is_loopback
        or addr.is_private
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
        or (addr.version == 6 and addr.is_site_local)
    )


def is_non_public(addr: ipaddress._BaseAddress) -> bool:
    """Whether ``addr``, or an IPv4 address embedded in it, is anything but a
    public unicast destination."""
    return _non_public_one(addr) or any(_non_public_one(v4) for v4 in embedded_v4(addr))


def _allowlisted(addr: ipaddress._BaseAddress) -> bool:
    return any(addr in net for net in _ALLOWLIST)


def _metadata_or_unspecified(addr: ipaddress._BaseAddress) -> bool:
    return any(a.is_link_local or a.is_unspecified for a in [addr, *embedded_v4(addr)])


def address_blocked(addr: ipaddress._BaseAddress) -> bool:
    """Whether a resolved IP is refused under the current policy."""
    if _allowlisted(addr):
        return False
    # Never-legitimate ranges, blocked regardless of policy.
    if _metadata_or_unspecified(addr):
        return True
    if not _BLOCK_INTERNAL:
        return False
    # Central-server posture: refuse every non-public range, translated
    # IPv6 forms of internal IPv4 included. An allow-listed IPv4 host stays
    # reachable through its mapped/NAT64 form.
    same = same_host_v4(addr)
    if same is not None and _allowlisted(same):
        return False
    return is_non_public(addr)


def target_blocked(target: str) -> bool:
    """Whether a check target (an IP literal) is refused.

    Non-literal targets (hostnames) return ``False`` here - checks are attached
    to ``IPAddress`` objects, so the target is normally a literal; callers that
    accept hostnames should resolve first and re-check each address.
    """
    try:
        addr = ipaddress.ip_address(target)
    except ValueError:
        return False
    return address_blocked(addr)
