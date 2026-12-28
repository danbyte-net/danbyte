"""Which hosts a profile reads, and why one is left alone.

Resolved when a run starts (never when it was queued), inside the
profile's tenant only:

1. In scope: a named device or VM, one at a named site, or one whose
   primary address (a device's OOB address when it has no primary) lies in
   a named prefix of the same VRF - or, for the monitoring policy kinds
   (region, VRF, platform, device type and role) and the explicit global
   choice, one the monitoring resolver puts in them
   (``discovery.shared_scope``).
2. Run now by a person: only hosts that person may view, whose SSH
   credential they may view (``devicecredential`` view, site scope
   included). A scheduled run reads the whole scope its authorisation
   covers.
3. Then, per host, in this order, a reason not to contact it - each one a
   per-host result, no connection made:

   ``no_address``   no primary (or OOB) address
   ``exempt``       the host, its address or a prefix around it is
                    ``scan_exempt``
   ``denied``       the address is in a deny subnet: the tenant's
                    discovery list (any VRF) or a monitoring deny subnet
                    (its VRF)
   ``blocked``      a link-local address (169.254.0.0/16, fe80::/10, the
                    cloud metadata range), always, on the server and on
                    Outposts; or the check runner's target policy refuses
                    it (internal ranges where the server blocks them;
                    ``danbyte_checks.netguard``)
   ``maintenance``  the host is in an open maintenance event
   ``no_credential`` no login for the host on a transport the tenant has
                    on: none of its own, none pinned on the profile, no
                    shared credential whose scope matches
   ``host_key_refused`` only SSH logins, and no accepted host key
                    (decision 5)

Within each source (the host's own, the pinned one, the matching shared
ones) the transports come SSH key, SSH password, WinRM over HTTPS, each
only while the tenant has it on (``DiscoverySettings``); the
password switch governs every password login, Linux and Windows alike. A
host with no accepted SSH key can still be read over WinRM, whose server
certificate is verified instead. ``Target.extra["skipped"]`` says why each
transport not tried was left out.

A profile with ``use_public_address`` reads a host at the outside address of its
primary one, by a static 1:1 NAT rule in force (``monitoring.connect_addresses``),
from the server only. Without one it is the primary address as ever; with
several nobody said which, so the host is left alone (``no_address``). Whoever
writes NAT rules need not be allowed to change the host, so there:

* the addresses inside and outside both have to pass the rules above;
* the host key has to be accepted for that very address and port by a person,
  never on first use (:mod:`discovery.runner`);
* WinRM is left out: the name its certificate is checked for would come from the
  record of the outside address;
* a person's run only knows the rules and addresses that person may view;
* all of it is worked out again just before each connection (``only``).

Hosts that pass carry their logins (``monitoring.credentials``: the host's
own credential, the profile's pinned shared credential, then matching
shared credentials) and accepted keys; the secret is resolved later, at
connect time, and never stored on the target.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

from django.db.models import Q
from django.utils import timezone

from . import shared_scope

MAX_HOSTS = 4096
SSH_KINDS = ("ssh_key", "ssh_password")
WINRM_KIND = "winrm_cert"
#: Transports, most secure first, and the credential kind each logs in with.
TRANSPORT_KINDS = (("ssh_key", "ssh_key"), ("ssh_password", "ssh_password"),
                   ("winrm", WINRM_KIND))
KIND_TRANSPORT = {k: t for t, k in TRANSPORT_KINDS}
TRANSPORT_LABELS = {"ssh_key": "SSH key", "ssh_password": "SSH password",
                    "winrm": "WinRM HTTPS"}
OUTPOST_NO_WINRM = "Outposts read over SSH only"
PUBLIC_NO_WINRM = "WinRM is not used at a public address"
#: Where a host is read at its public address: which of the two was refused,
#: and what to do about a key.
PUBLIC_SAYS = {"exempt": "Its public address is exempt from discovery.",
               "denied": "Its public address is in a deny subnet.",
               "blocked": "The server's target policy refuses its public address."}
PUBLIC_SEVERAL = ("It has more than one public address, so Discovery does not know which one to "
                  "use.")
PUBLIC_NO_KEY = "The SSH host key is not accepted for the public address"
PUBLIC_ACCEPT = "Run the profile once, then accept the key under Host keys."
NO_USER_NAME = "The login has no username."
LINK_LOCAL = "Link-local (cloud metadata) addresses are never discovered."
#: Never a Discovery target, whatever the target policy or its allowlist
#: says: the cloud metadata endpoint lives here.
_LINK_LOCAL = (ipaddress.ip_network("169.254.0.0/16"), ipaddress.ip_network("fe80::/10"))


def link_local(addr) -> bool:
    """Whether ``addr`` (an ``ip_address``) is link-local, IPv4-mapped
    IPv6 included. Checked for every target, on the server and before
    work is handed to an Outpost."""
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        addr = mapped
    return any(addr.version == n.version and addr in n for n in _LINK_LOCAL)


def transports(settings_row) -> tuple[list[str], dict[str, str]]:
    """The tenant's transports that may be tried, in order, and why each
    other one may not: ``(["ssh_key", …], {"winrm": "Switched off"})``."""
    from .gate import winrm_state

    on, off = [], {}
    if settings_row.ssh_key_enabled:
        on.append("ssh_key")
    else:
        off["ssh_key"] = "Switched off"
    if settings_row.ssh_password_enabled:
        on.append("ssh_password")
    else:
        off["ssh_password"] = "Switched off"
    ok, label, _reason = winrm_state()
    if not ok:
        off["winrm"] = label
    elif settings_row.winrm_enabled:
        on.append("winrm")
    else:
        off["winrm"] = "Switched off"
    return on, off


@dataclass
class Target:
    kind: str                 # device | virtual_machine
    host: object
    address: str = ""
    skip: str = ""            # a HOST_STATUSES word, or "" to read it
    message: str = ""
    credential: object = None
    #: The logins that may be tried, in order
    #: (``credentials.Login``); ``credential`` is the first.
    logins: list = field(default_factory=list)
    known_hosts: bytes | None = None
    extra: dict = field(default_factory=dict)
    #: Read at its public address: the host's own one. ``address`` is then the
    #: one outside.
    inside: str = ""


def _nets(rows) -> list[tuple]:
    out = []
    for cidr, vrf_id in rows:
        try:
            out.append((ipaddress.ip_network(cidr, strict=False), vrf_id))
        except (ValueError, TypeError):
            continue
    return out


def _in(addr, nets, vrf_id=None, *, any_vrf=False) -> bool:
    return any(addr.version == net.version and addr in net
               and (any_vrf or v == vrf_id) for net, v in nets)


class Limits:
    """What must not be contacted in ``tenant``, whoever asks: read once, asked
    for every address."""

    def __init__(self, tenant, *, deny_subnets, outpost: bool = False):
        from api.models import Prefix
        from monitoring.models import MonitoringDenySubnet

        self.outpost = outpost
        self.exempt = _nets(Prefix.objects.filter(tenant=tenant, scan_exempt=True)
                            .values_list("cidr", "vrf_id"))
        self.deny_any = _nets((c, None) for c in deny_subnets or [])
        self.deny_vrf = _nets(MonitoringDenySubnet.objects.filter(tenant=tenant)
                              .values_list("cidr", "vrf_id"))

    def refuses(self, ip, host=None) -> tuple[str, str]:
        """``(status, message)`` for ``ip`` of ``host``; ``("", "")`` when it may
        be contacted."""
        from danbyte_checks import netguard

        address = str(ip.ip_address).split("/")[0]
        try:
            addr = ipaddress.ip_address(address)
        except ValueError:
            return "no_address", "The address is not valid."
        if link_local(addr):
            return "blocked", LINK_LOCAL
        if ip.scan_exempt or (host is not None and host.scan_exempt) \
                or (ip.prefix_id and ip.prefix.scan_exempt) or _in(addr, self.exempt, ip.vrf_id):
            return "exempt", "Exempt from discovery."
        if _in(addr, self.deny_any, any_vrf=True) or _in(addr, self.deny_vrf, ip.vrf_id):
            return "denied", "In a deny subnet."
        if not self.outpost and netguard.target_blocked(address):
            return "blocked", "The server's target policy refuses this address."
        return "", ""

    def refuses_public(self, ip) -> tuple[str, str]:
        """The same for the outside address of a host, which may be written down
        as another machine's."""
        from .services import host_of

        status, message = self.refuses(ip, host_of(ip)[1])
        return status, PUBLIC_SAYS.get(status, message)


def public_addresses(profile, hosts, user) -> dict:
    """``{(kind, id): [IPAddress]}`` for the hosts ``profile`` reads at a public
    address; empty without the switch, and on Outposts, which are there to reach
    the address inside."""
    from monitoring.connect_addresses import outside_of

    if not profile.use_public_address or profile.runs_on != "server":
        return {}
    return outside_of(profile.tenant, hosts, user)


def _host_querysets(profile, user=None, only=None):
    """``only``: ``(kind, id)`` of the one host that is asked about."""
    from api.models import Device, VirtualMachine

    tenant = profile.tenant
    site_ids = list(profile.sites.values_list("pk", flat=True))
    dev_ids = list(profile.devices.values_list("pk", flat=True))
    vm_ids = list(profile.virtual_machines.values_list("pk", flat=True))
    prefixes = _nets(profile.prefixes.filter(tenant=tenant).values_list("cidr", "vrf_id"))

    devices = Device.objects.filter(tenant=tenant)
    vms = VirtualMachine.objects.filter(tenant=tenant)
    if user is not None and not user.is_superuser:
        from auth_api import rbac

        devices = rbac.restrict_queryset(devices, user, tenant, "device", "view")
        vms = rbac.restrict_queryset(vms, user, tenant, "virtualmachine", "view")
    if only is not None:
        kind, pk = only
        devices = devices.filter(pk=pk) if kind == "device" else devices.none()
        vms = vms.filter(pk=pk) if kind == "virtual_machine" else vms.none()

    def by_prefix(qs, ip_fields):
        if not prefixes:
            return []
        ids = []
        rows = qs.values_list("pk", *[f"{f}__ip_address" for f in ip_fields],
                              *[f"{f}__vrf_id" for f in ip_fields])
        n = len(ip_fields)
        for pk, *rest in rows:
            for addr, vrf in zip(rest[:n], rest[n:], strict=True):
                if not addr:
                    continue
                try:
                    a = ipaddress.ip_address(str(addr).split("/")[0])
                except ValueError:
                    continue
                if _in(a, prefixes, vrf):
                    ids.append(pk)
                    break
        return ids

    dev_q = Q(pk__in=dev_ids) | Q(site_id__in=site_ids)
    vm_q = Q(pk__in=vm_ids) | Q(site_id__in=site_ids)
    # The monitoring policy kinds, decided by the monitoring resolver; None
    # is the explicit whole-tenant choice.
    wider = shared_scope.host_ids(profile, devices, vms)
    if wider is not None:
        dev_extra = by_prefix(devices.filter(
            Q(primary_ip__isnull=False) | Q(oob_ip__isnull=False)), ("primary_ip", "oob_ip"))
        vm_extra = by_prefix(vms.filter(primary_ip__isnull=False), ("primary_ip",))
        devices = devices.filter(dev_q | Q(pk__in=[*dev_extra, *wider[0]]))
        vms = vms.filter(vm_q | Q(pk__in=[*vm_extra, *wider[1]]))
    devices = devices.select_related(
        "primary_ip", "oob_ip", "primary_ip__prefix", "oob_ip__prefix").prefetch_related("tags")
    vms = vms.select_related("primary_ip", "primary_ip__prefix").prefetch_related("tags")
    return devices.order_by("name", "pk"), vms.order_by("name", "pk")


def _open_maintenance(tenant, now) -> set[tuple[str, str]]:
    """``{(object_type, id)}`` of devices and VMs in an open event."""
    from monitoring.models import EventImpact

    rows = EventImpact.objects.filter(
        tenant=tenant, object_type__in=("api.device", "api.virtualmachine"),
        event__starts_at__lte=now, event__status__is_closed=False,
    ).filter(Q(event__ends_at__isnull=True) | Q(event__ends_at__gt=now)).values_list(
        "object_type", "object_id")
    return {(t, str(i)) for t, i in rows}


def _known_hosts(address: str, keys) -> bytes | None:
    """known_hosts lines pinning ``address`` to the accepted keys. Port 22
    and other ports both: the lines name the bare address and the
    ``[address]:port`` form the credential's port gives."""
    from danbyte_checks.inventory import known_hosts_lines

    return known_hosts_lines(address, keys)


OUTSIDE = "No login for this host: the profile's own doesn't cover it."
#: On a host's result; who can accept it is added for whoever reads it.
MOVED = "The SSH host key was accepted for another address or port"


def resolve(profile, *, user=None, now=None, outpost: bool = False,
            only=None) -> list[Target]:
    """Every host in ``profile``'s scope as a :class:`Target`, skipped ones
    with their reason. At most :data:`MAX_HOSTS` (the rest are dropped and
    the run reports it).

    ``outpost``: the hosts are read by Outposts, not the server. The
    server's target policy is then not the one that applies (the Outpost
    applies its own, as it does to checks), and WinRM is left out: an
    Outpost reads over SSH only.

    ``only``: ``(kind, id)``, just that host, if it is in the scope."""
    from monitoring.credentials import MAX_TRIES, CredentialResolver
    from monitoring.host_key_trust import accepted_at
    from monitoring.models import SSHHostKey

    from .models import DiscoverySettings

    tenant = profile.tenant
    now = now or timezone.now()
    devices, vms = _host_querysets(profile, user, only)
    hosts = [("device", d) for d in devices[:MAX_HOSTS + 1]]
    hosts += [("virtual_machine", v) for v in vms[:MAX_HOSTS + 1 - len(hosts)]]

    settings_row = DiscoverySettings.for_tenant(tenant)
    limits = Limits(tenant, deny_subnets=settings_row.deny_subnets, outpost=outpost)
    public = {} if outpost else public_addresses(profile, hosts[:MAX_HOSTS], user)
    on, off = transports(settings_row)
    if outpost and "winrm" in on:
        on.remove("winrm")
        off["winrm"] = OUTPOST_NO_WINRM
    kinds = tuple(k for t, k in TRANSPORT_KINDS if t in on)
    in_maintenance = _open_maintenance(tenant, now)

    dev_ids = [h.pk for k, h in hosts if k == "device"]
    vm_ids = [h.pk for k, h in hosts if k == "virtual_machine"]
    resolver = CredentialResolver(tenant, kinds=kinds, user=user,
                                  pinned=profile.shared_credential,
                                  pinned_anywhere=profile.login_beyond_scope)
    resolver.load_hosts(hosts[:MAX_HOSTS])
    # Accepted keys count at the address and port they were accepted for.
    keys = accepted_at(tenant, dev_ids, vm_ids)
    declared = {("device", dev) if dev else ("virtual_machine", vm)
                for dev, vm in SSHHostKey.objects.filter(tenant=tenant, uploaded=True).filter(
                    Q(device_id__in=dev_ids) | Q(virtual_machine_id__in=vm_ids)).values_list(
                    "device_id", "virtual_machine_id")}

    out: list[Target] = []
    for kind, host in hosts[:MAX_HOSTS]:
        t = Target(kind=kind, host=host)
        out.append(t)
        ip = host.primary_ip or (getattr(host, "oob_ip", None) if kind == "device" else None)
        if ip is None or not ip.ip_address:
            t.skip, t.message = "no_address", "No primary address."
            continue
        t.address = str(ip.ip_address).split("/")[0]
        t.skip, t.message = limits.refuses(ip, host)
        if t.skip:
            continue
        outside = public.get((kind, host.pk), ())
        if len(outside) > 1:
            t.skip, t.message = "no_address", PUBLIC_SEVERAL
            continue
        if outside:
            t.inside, t.address = t.address, str(outside[0].ip_address).split("/")[0]
            t.skip, t.message = limits.refuses_public(outside[0])
            if t.skip:
                continue
        label = "api.device" if kind == "device" else "api.virtualmachine"
        if (label, str(host.pk)) in in_maintenance:
            t.skip, t.message = "maintenance", "In an open maintenance event."
            continue
        # The resolver's order: the host's own, the pinned one, the matching
        # shared ones; a key before a password within each.
        # An SSH login without a user name is never guessed (no root).
        logins, nameless, kept = [], [], resolver.logins(host)
        no_winrm = bool(t.inside) and "winrm" in on
        winrm_only = no_winrm and kept and all(x.kind == WINRM_KIND for x in kept)
        if no_winrm:
            kept = [x for x in kept if x.kind != WINRM_KIND]
        for x in kept:
            unnamed = x.kind in SSH_KINDS and not (x.credential.username or "").strip()
            (nameless if unnamed else logins).append(x)
        logins = logins[:MAX_TRIES]
        skipped = [{"transport": tr, "outcome": "skipped", "reason": why}
                   for tr, why in off.items()]
        skipped += [{"transport": KIND_TRANSPORT[x.kind], "outcome": "skipped",
                     "reason": NO_USER_NAME} for x in nameless[:MAX_TRIES]]
        have = {KIND_TRANSPORT.get(x.kind) for x in [*logins, *nameless]}
        skipped += [{"transport": tr, "outcome": "skipped", "reason": "No login"}
                    for tr in on if tr not in have and not (no_winrm and tr == "winrm")]
        if no_winrm:
            skipped.append({"transport": "winrm", "outcome": "skipped",
                            "reason": PUBLIC_NO_WINRM})
        t.extra["server_name"] = (getattr(ip, "dns_name", "") or "").strip()
        if not logins:
            t.skip, t.message = "no_credential", NO_USER_NAME if nameless else \
                (OUTSIDE if profile.shared_credential_id and not profile.login_beyond_scope
                 else "No login for this host on a transport that is on.")
            if winrm_only:
                t.message = f"{PUBLIC_NO_WINRM}, and this host has no SSH login."
            t.extra["skipped"] = skipped
            continue
        accepted = [(key.key_type, key.public_key, port)
                    for where, port, key in keys.get((kind, host.pk), ()) if where == t.address]
        ssh_ports = {x.credential.port or 22 for x in logins if x.kind in SSH_KINDS}
        t.known_hosts = _known_hosts(t.address, [a for a in accepted if a[2] in ssh_ports])
        # A login on a port nobody accepted the key for stays home.
        open_ports = {a[2] for a in accepted}
        rest = [x for x in logins
                if x.kind not in SSH_KINDS or (x.credential.port or 22) in open_ports]
        if len(rest) < len(logins):
            t.extra["no_key"] = True
            # Then it isn't a first key: a person has to look at it.
            t.extra["declared"] = (kind, host.pk) in declared
            why = PUBLIC_NO_KEY if t.inside else (
                MOVED if t.extra["declared"] else "No accepted SSH host key")
            skipped += [{"transport": KIND_TRANSPORT[x.kind], "outcome": "skipped",
                         "reason": why} for x in logins if x not in rest]
            if not rest:
                t.logins, t.credential = logins, logins[0].credential
                t.skip, t.message = "host_key_refused", f"{why}."
                if t.inside:
                    t.message = f"{why}. {PUBLIC_ACCEPT}"
                t.extra["skipped"] = skipped
                continue
            logins = rest
        t.logins, t.credential = logins, logins[0].credential
        t.extra["skipped"] = skipped
    return out


def truncated(profile, *, user=None) -> bool:
    devices, vms = _host_querysets(profile, user)
    return devices.count() + vms.count() > MAX_HOSTS
