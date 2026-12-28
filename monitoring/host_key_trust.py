"""Where an accepted SSH host key counts: at the address and port it was
accepted for, and nowhere else.

A machine in Danbyte is a record people edit. Were a key accepted for the
record, whoever may change its address and accept a key could have the logins kept
for it sent to a machine of their own. So accepting writes down the place
(:class:`monitoring.models.HostKeyAcceptance`), and everything that sends a kept
password or key asks :func:`accepted_at` for the place it is about to dial: the
terminal, Discovery on the server and on Outposts, and SSH checks. Nothing has to
notice that an address changed; it just isn't the accepted one any more.

``SSHHostKey.uploaded`` keeps its meaning: the key somebody declared as the
machine's own, which drift is measured against.
"""
from __future__ import annotations

from django.db.models import Q

SSH_KINDS = ("ssh_key", "ssh_password")
#: A machine with more SSH ports among its logins than this is not one we know.
MAX_PORTS = 32


def bare(address) -> str:
    return str(address or "").split("/")[0]


def host_filter(host) -> dict:
    from api.models import IPAddress, VirtualMachine

    if isinstance(host, IPAddress):
        return {"ip_address": host}
    return {"virtual_machine": host} if isinstance(host, VirtualMachine) else {"device": host}


def address_of(host) -> str:
    """Where Danbyte reaches ``host`` unless somebody says otherwise: its primary
    address, else a device's out-of-band one. A lone address is itself. Who can
    say otherwise, for an address that isn't the host's own: a person in Connect
    and a discovery profile (:mod:`monitoring.connect_addresses`)."""
    if "ip_address" in host_filter(host):
        return bare(host.ip_address)
    for name in ("primary_ip", "oob_ip"):
        ip = getattr(host, name, None)
        if ip is not None and ip.ip_address:
            return bare(ip.ip_address)
    return ""


class Reach:
    """On which ports the machines of one tenant are signed in to, by the SSH
    logins kept on them or shared with them. Made once for many machines."""

    def __init__(self, tenant, also=()):
        """``also``: ports of a login that goes beyond its scope, as the one a
        discovery profile was given can."""
        from .credentials import CredentialResolver
        from .models import DeviceCredential

        self.tenant, self.also = tenant, {p or 22 for p in also}

        self.shared = CredentialResolver(tenant, kinds=SSH_KINDS)
        self.own: dict = {}
        for device, vm, port in DeviceCredential.objects.filter(
                tenant=tenant, kind__in=SSH_KINDS).values_list(
                "device_id", "virtual_machine_id", "port"):
            self.own.setdefault(device or vm, set()).add(port or 22)

    def of_logins(self, host) -> set[int]:
        if "ip_address" in host_filter(host):
            return {port for _where, port in _checked(host)} or {22}
        return {*self.own.get(host.pk, ()),
                *(c.port or 22 for c in self.shared.shared_for(host)), *self.also} or {22}

    def ports(self, host) -> list[int]:
        """Those, 22, where a typed login goes, and those of the logins that
        discovery profiles send beyond their scope."""
        from discovery.models import InventoryProfile

        chosen = InventoryProfile.objects.filter(
            tenant=self.tenant, login_beyond_scope=True,
            shared_credential__kind__in=SSH_KINDS).values_list("shared_credential__port", flat=True)
        return sorted({22, *self.of_logins(host), *(p or 22 for p in chosen)})[:MAX_PORTS]

    def counts_here(self, key, address: str = "") -> bool:
        """Whether ``key`` is accepted at ``address`` (where its machine is
        reached now), on every port its logins use."""
        host = key.host
        address = bare(address) or address_of(host)
        have = {a.port for a in key.acceptances.all()
                if not a.checks_only and bare(a.address) == address}
        return bool(address) and have >= self.of_logins(host)


def _checked(host) -> list[tuple[str, int]]:
    """Where SSH checks sign in to ``host``, its other addresses included."""
    field = {"device": "target_ip__assigned_device", "virtual_machine": "target_ip__assigned_vm",
             "ip_address": "target_ip"}[next(iter(host_filter(host)))]
    return sorted({(bare(state.target_ip.ip_address), port_of(state)) for state in signing_checks(
        tenant_id=host.tenant_id, **{field: host})})[:MAX_PORTS]


def signing_checks(**where):
    """The SSH checks that have a password or key to sign in with."""
    from .models import CheckState, CheckTemplate

    # Encrypted, so it's read here and not asked of the database.
    templates = CheckTemplate.objects.filter(kind="ssh", **(
        {"tenant_id": where["tenant_id"]} if "tenant_id" in where else {}))
    signing = [t.pk for t in templates if signs_in(t.secret_params)]
    return CheckState.objects.filter(template__in=signing, **where).select_related(
        "template", "assignment", "target_ip")


def port_of(state) -> int:
    overrides = (state.assignment.overrides if state.assignment else None) or {}
    port = (overrides.get("params") or {}).get("port") or (
        state.template.params or {}).get("port") or 22
    try:
        return int(port)
    except (TypeError, ValueError):
        return 22


def waiting_checks(**where) -> list:
    """The ids of the SSH checks that have a login and don't send it, as nobody
    accepted a key for where they go. Counted on the upgrade card, and a filter
    of the list of checks."""
    from .models import HostKeyAcceptance

    checks = list(signing_checks(target_ip__monitoring_excluded=False, **where))
    accepted = set()
    for key in HostKeyAcceptance.objects.filter(
            key__tenant__in={c.tenant_id for c in checks}).values_list(
            "key__device_id", "key__virtual_machine_id", "key__ip_address_id", "address", "port"):
        *hosts, address, port = key
        accepted.add((next(h for h in hosts if h), bare(address), port))
    return [c.pk for c in checks if not any(
        (host, bare(c.target_ip.ip_address), port_of(c)) in accepted
        for host in (c.target_ip.assigned_device_id, c.target_ip.assigned_vm_id, c.target_ip_id))]


def signs_in(secret_params) -> bool:
    """Whether an SSH check has a password or key to give away."""
    return any((secret_params or {}).get(k) for k in ("password", "private_key"))


def places_of(key, address: str, ports=None) -> list[tuple[str, int]]:
    """Where accepting ``key`` now would make it count."""
    host = key.host
    places = {(address, p) for p in ports or Reach(host.tenant).ports(host)} if address else set()
    return sorted(places | set(_checked(host)))


def accepted_already(key, address: str = "") -> bool:
    """Whether accepting ``key`` once more, for ``address`` (the machine's
    present one), would change nothing: then there is nothing to ask, or to do."""
    places = places_of(key, bare(address) or address_of(key.host))
    have = {(bare(a.address), a.port) for a in key.acceptances.all() if not a.checks_only}
    return key.uploaded and bool(places) and have >= set(places)


def accept(key, *, address: str = "", ports=None, by=None, log: bool = False) -> bool:
    """Let ``key`` count at ``address`` (the machine's present one) and
    ``ports`` (those its logins use), and where SSH checks sign in to it. False
    when it has no address yet: the key is then declared, and counts nowhere.
    ``log``: for a key that was accepted elsewhere already; declaring one is in
    the change log by itself."""
    from audit import events
    from audit.models import ChangeAction

    from .models import HostKeyAcceptance

    host = key.host
    address = bare(address) or address_of(host)
    new: list[str] = []
    places = {(address, p) for p in ports or Reach(host.tenant).ports(host)} if address else set()
    for where, port in sorted(places | set(_checked(host))):
        row, made = HostKeyAcceptance.objects.get_or_create(
            key=key, address=where, port=port, defaults={"accepted_by": by})
        if not made and row.checks_only:
            row.checks_only, row.accepted_by = False, by
            row.save(update_fields=["checks_only", "accepted_by"])
            made = True
        if made:
            new.append(where if port == 22 else f"{where} port {port}")
    if new and log:
        events.record(key, ChangeAction.UPDATE, {
            "accepted_for": {"old": None, "new": ", ".join(new)}}, user=by)
    return bool(address)


def accepted_at(tenant, device_ids=(), vm_ids=(), ip_ids=(), *, checks: bool = False) -> dict:
    """``{("device" | "virtual_machine" | "ip_address", id): [(address, port, key)]}``."""
    from .models import HostKeyAcceptance

    rows = HostKeyAcceptance.objects.filter(key__tenant=tenant).filter(
        Q(key__device_id__in=list(device_ids)) | Q(key__virtual_machine_id__in=list(vm_ids))
        | Q(key__ip_address_id__in=list(ip_ids)))
    if not checks:
        rows = rows.filter(checks_only=False)
    out: dict = {}
    for row in rows.select_related("key"):
        where = next((field, pk) for field in ("device", "virtual_machine", "ip_address")
                     if (pk := getattr(row.key, f"{field}_id")))
        out.setdefault(where, []).append((bare(row.address), row.port, row.key))
    return out


def for_check(resolved, ip) -> None:
    """Tell an SSH check that signs in which keys it may sign in to, or take
    its password away when nobody accepted one for this address. The database is
    asked, so before the event loop runs."""
    if resolved.kind != "ssh" or not signs_in(resolved.template.secret_params):
        return
    device, vm = getattr(ip, "assigned_device_id", None), getattr(ip, "assigned_vm_id", None)
    try:
        port = int(resolved.params.get("port") or 22)
    except (TypeError, ValueError):
        port = 22
    places = accepted_at(ip.tenant_id, [device] if device else [], [vm] if vm else [],
                         [ip.pk], checks=True)
    keys = [f"{key.key_type} {key.public_key}"
            for rows in places.values() for where, at, key in rows
            if (where, at) == (bare(ip.ip_address), port)]
    resolved.host_keys = keys


# ─── who may ─────────────────────────────────────────────────────────────────


def logins_could_go(hosts) -> bool:
    """Whether a kept login would follow a key accepted for one of ``hosts``:
    it has one of its own, or the tenant shares any, or has any SSH check that
    signs in. Any, and not one that is about this machine: what a shared login
    covers is a tag or a site away, a check one assignment, and those ask
    nothing."""
    from .models import CheckTemplate, DeviceCredential, SharedCredential

    ids, tenants = [h.pk for h in hosts], {h.tenant_id for h in hosts}
    return SharedCredential.objects.filter(tenant__in=tenants, kind__in=SSH_KINDS).exists() \
        or DeviceCredential.objects.filter(
            Q(device__in=ids) | Q(virtual_machine__in=ids), kind__in=SSH_KINDS).exists() \
        or any(signs_in(t.secret_params)
               for t in CheckTemplate.objects.filter(tenant__in=tenants, kind="ssh"))


def keeps_ssh_logins(tenant) -> bool:
    from .models import CheckTemplate, DeviceCredential, SharedCredential

    return any(m.objects.filter(tenant=tenant, kind__in=SSH_KINDS).exists()
               for m in (DeviceCredential, SharedCredential)) or any(
        signs_in(t.secret_params) for t in CheckTemplate.objects.filter(tenant=tenant, kind="ssh"))


def accepted_before(tenant) -> str:
    """Said once, with the first SSH login of a tenant: the keys accepted while
    there was none asked nobody, and it is sent on the strength of them."""
    from .models import SSHHostKey

    n = SSHHostKey.objects.filter(
        tenant=tenant, acceptances__checks_only=False).distinct().count()
    return "" if not n else (
        f"{n} SSH host key{' was' if n == 1 else 's were'} accepted before this first login.")


def needs_change(tenant, host) -> bool:
    """Whether accepting a key of ``host`` takes *change* on SSH host keys and
    not only *add*: it has a declared key already, or a login would follow this
    one. *add* is for writing down the keys of machines nothing signs in to."""
    from .models import SSHHostKey

    return logins_could_go([host]) or SSHHostKey.objects.filter(
        tenant=tenant, uploaded=True, **host_filter(host)).exists()


def guard(request, hosts) -> None:
    """Before a person or a token says a key is the right one: whoever does
    decides where the logins kept for these machines go
    (:mod:`core.secret_routes`). A token has to be allowed to, login or not: one
    may be kept there tomorrow. A person's proof lasts half an hour for this."""
    from auth_api import prove
    from core.secret_routes import decides

    first = next(iter(hosts))
    name = getattr(first, "name", "") or bare(getattr(first, "ip_address", ""))
    to = f"accept the host key of {name}" if len(hosts) == 1 else "accept these host keys"
    if not prove.in_browser(request):
        decides(request, to)
    elif logins_could_go(hosts):
        if not prove.proved_for_keys(request.session, request.user.pk):
            raise prove.asks(to, keys=True)
        prove.used_for_keys(request.session, request.user.pk)


class Accepters:
    """Who can accept a key of a machine, by name, as one viewer may name
    them; worked out once per site."""

    def __init__(self, tenant, viewer):
        from auth_api.people_scope import for_viewer

        self.tenant, self.seen = tenant, for_viewer(viewer, tenant)
        self._people = None
        self._by_site: dict = {}

    def _all(self) -> list:
        from django.contrib.auth import get_user_model

        from auth_api.people_api import member_q
        from auth_api.people_scope import full_name
        from planning.approval import holders

        if self._people is None:
            people = list(holders(self.tenant, "sshhostkey", "change")) or list(
                get_user_model().objects.filter(
                    member_q(self.tenant), is_active=True, is_superuser=True))
            self._people = sorted((u for u in people if self.seen.sees(u.pk)),
                                  key=lambda u: full_name(u).lower())
        return self._people

    def of(self, host) -> str:
        """"Kim Key or Bo Berg", or "" when there is nobody to name."""
        from auth_api import rbac
        from auth_api.people_scope import full_name

        from .models import SSHHostKey

        site = getattr(host, "site_id", None)
        if site is None and "ip_address" in host_filter(host) and host.prefix_id:
            site = host.prefix.site_id
        if site not in self._by_site:
            shell = SSHHostKey(tenant=self.tenant, **host_filter(host))
            names = [full_name(u) for u in self._all() if rbac.can_act_at_site(
                u, self.tenant, "sshhostkey", "change", shell, site)][:3]
            self._by_site[site] = names[0] if len(names) == 1 else (
                f"{', '.join(names[:-1])} or {names[-1]}" if names else "")
        return self._by_site[site]
