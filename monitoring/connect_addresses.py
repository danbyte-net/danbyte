"""The addresses a machine can be reached at, and which of them a person may
have dialled.

Its own: the primary address, and a device's out-of-band one. And the outside
address of a static 1:1 NAT rule whose inside is one of the machine's addresses,
as for a cloud VM: it isn't assigned to the machine and never counted as its own.

The browser sends the id of one of these. :func:`choose` works the set out again
for this person and this machine, and what is dialled is the address on record
for the entry it finds, never something the browser wrote.

A rule is weaker ground than the machine's own record: whoever writes NAT rules
need not be allowed to change the machine. So an outside address is never the
default, is only there for who may view the rule and both its addresses, and what
keeps a password safe is the host key, which is accepted for one address
(:mod:`monitoring.terminal_login`, docs/architecture/logins.md).

Discovery reads a host at the outside address of its primary one when its profile
says so (:func:`outside_of`, ``discovery.scope``), under the same conditions.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from danbyte_checks.netguard import embedded_v4

from .host_key_trust import bare

#: Written down and not in force (``api.status_registry``: natrule).
OFF = ("planned", "disabled")
#: What a TCP connection comes through on.
PROTOCOLS = ("any", "tcp", "tcp-udp")
#: Addresses used inside. Not ``is_private``, which takes the ranges set aside
#: for documentation too.
INSIDE = [ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")]


@dataclass(frozen=True)
class Address:
    kind: str  # primary, oob or nat
    id: str  # of the IPAddress
    address: str  # without a mask
    rule_id: str = ""

    @property
    def public(self) -> bool:
        return is_public(self.address)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "id": self.id, "address": self.address,
                "public": self.public, "rule_id": self.rule_id or None}


def _parsed(address):
    try:
        return ipaddress.ip_address(bare(address))
    except ValueError:
        return None


def is_public(address) -> bool:
    ip = _parsed(address)
    return ip is not None and could_be_outside(address) and not any(
        ip in net for net in INSIDE if net.version == ip.version)


def could_be_outside(address) -> bool:
    """Whether another machine could answer there. A rule that names this
    server's own loopback, or a cloud's metadata address, is no way to a host."""
    ip = _parsed(address)
    if ip is None:
        return False
    return not any(a.is_loopback or a.is_link_local or a.is_unspecified or a.is_multicast
                   for a in (ip, *embedded_v4(ip)))


def rules_in_force(tenant, user):
    """The static 1:1 rules of ``tenant`` that are in force, as far as ``user``
    may view the rule and both its ends. None is Danbyte itself: a scheduled run
    has nobody whose rights to ask. The far end has yet to pass
    :func:`could_be_outside`."""
    from django.db.models import Q

    from api.models import IPAddress, NATRule
    from auth_api import rbac

    seen, rules = IPAddress.objects.filter(tenant=tenant), NATRule.objects.filter(tenant=tenant)
    if user is not None:
        seen = rbac.restrict_queryset(seen, user, tenant, "ipaddress", "view")
        rules = rbac.restrict_queryset(rules, user, tenant, "natrule", "view")
    return NATRule.objects.filter(
        pk__in=rules.values("pk"), kind="static", protocol__in=PROTOCOLS,
        external_ports="", internal_ports="", external_ip__isnull=False,
    ).filter(
        internal_ip__in=seen.values("pk"), external_ip__in=seen.values("pk"),
    ).filter(Q(status__isnull=True) | ~Q(status__slug__in=OFF) & Q(status__is_planned=False))


def outside_of(tenant, hosts, user) -> dict:
    """``{(kind, id): [IPAddress]}``: where the primary address of each of
    ``hosts`` (``[(kind, host)]``) is reached from outside. One query for all; a
    host without such an address is not in it."""
    from api.ip_usage import uses

    behind: dict = {}
    for kind, host in hosts:
        if host.primary_ip_id:
            behind.setdefault(host.primary_ip_id, []).append((kind, host))
    out: dict = {}
    if not behind:
        return out
    for rule in rules_in_force(tenant, user).filter(internal_ip__in=list(behind)).select_related(
            "external_ip__prefix", "external_ip__assigned_device",
            "external_ip__assigned_interface__device", "external_ip__assigned_vm",
            "external_ip__assigned_vm_interface__vm").order_by("external_ip__ip_address", "pk"):
        ip = rule.external_ip
        if not could_be_outside(ip.ip_address):
            continue
        for kind, host in behind[rule.internal_ip_id]:
            if not uses("device" if kind == "device" else "vm", host, ip):
                out.setdefault((kind, host.pk), {}).setdefault(ip.pk, ip)
    return {host: list(found.values()) for host, found in out.items()}


def nat_rules(user, tenant, kind: str, host) -> list:
    """The static 1:1 rules in force that lead to an address ``host`` uses, as
    far as ``user`` may view the rule and both its ends."""
    from api.ip_usage import addresses_of

    own = addresses_of("device" if kind == "device" else "vm", host)
    found = rules_in_force(tenant, user).filter(
        internal_ip__in=own.values("pk"),
    ).exclude(external_ip__in=own.values("pk")).select_related(
        "device", "status", "external_ip", "internal_ip", "out_interface", "source_ip",
        "source_prefix", "source_prefix__vrf", "source_prefix__site", "source_prefix__vlan",
    ).prefetch_related("tags").order_by("external_ip__ip_address", "name", "pk")
    return [r for r in found if could_be_outside(r.external_ip.ip_address)]


def own_addresses(host) -> list[Address]:
    """The primary one first, then a device's out-of-band one: the first is
    where Connect goes when nobody chose."""
    out: list[Address] = []
    for kind, name in (("primary", "primary_ip"), ("oob", "oob_ip")):
        ip = getattr(host, name, None)
        if ip is not None and ip.ip_address:
            out.append(Address(kind, str(ip.pk), bare(ip.ip_address)))
    return out


def addresses(user, tenant, kind: str, host, rules=None) -> list[Address]:
    """What ``user`` can choose from on ``host``, each address once."""
    if rules is None:
        rules = nat_rules(user, tenant, kind, host)
    out: dict[str, Address] = {}
    for one in [*own_addresses(host), *(
            Address("nat", str(r.external_ip_id), bare(r.external_ip.ip_address), str(r.pk))
            for r in rules)]:
        out.setdefault(one.address, one)
    return list(out.values())


def choose(user, tenant, kind: str, host, address_id: str) -> Address | None:
    """The address ``address_id`` names, if it is one of ``host``'s for ``user``."""
    return next((a for a in addresses(user, tenant, kind, host)
                 if a.id == str(address_id).lower()), None)
