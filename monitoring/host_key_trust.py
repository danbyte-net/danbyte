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
    from api.models import VirtualMachine

    return {"virtual_machine": host} if isinstance(host, VirtualMachine) else {"device": host}


def address_of(host) -> str:
    """Where Danbyte reaches ``host``: its primary address, else a device's
    out-of-band one. The one rule the terminal and Discovery use too."""
    for name in ("primary_ip", "oob_ip"):
        ip = getattr(host, name, None)
        if ip is not None and ip.ip_address:
            return bare(ip.ip_address)
    return ""


class Reach:
    """On which ports the machines of one tenant are signed in to, by the SSH
    logins kept on them or shared with them. Made once for many machines."""

    def __init__(self, tenant):
        from .credentials import CredentialResolver
        from .models import DeviceCredential

        self.shared = CredentialResolver(tenant, kinds=SSH_KINDS)
        self.own: dict = {}
        for device, vm, port in DeviceCredential.objects.filter(
                tenant=tenant, kind__in=SSH_KINDS).values_list(
                "device_id", "virtual_machine_id", "port"):
            self.own.setdefault(device or vm, set()).add(port or 22)

    def of_logins(self, host) -> set[int]:
        return {*self.own.get(host.pk, ()),
                *(c.port or 22 for c in self.shared.shared_for(host))} or {22}

    def ports(self, host) -> list[int]:
        """Those, and 22: a typed login goes there."""
        return sorted({22, *self.of_logins(host)})[:MAX_PORTS]

    def counts_here(self, key) -> bool:
        """Whether ``key`` is accepted where its machine is reached now, on
        every port its logins use."""
        host = key.device or key.virtual_machine
        address = address_of(host)
        have = {a.port for a in key.acceptances.all()
                if not a.checks_only and bare(a.address) == address}
        return bool(address) and have >= self.of_logins(host)


def _checked(host) -> list[tuple[str, int]]:
    """Where SSH checks sign in to ``host``, its other addresses included."""
    from .models import CheckState

    where = {"target_ip__assigned_device": host} if "device" in host_filter(host) else {
        "target_ip__assigned_vm": host}
    out = set()
    for state in CheckState.objects.filter(
            tenant_id=host.tenant_id, template__kind="ssh", **where,
    ).select_related("template", "assignment", "target_ip"):
        if signs_in(state.template.secret_params):
            overrides = (state.assignment.overrides if state.assignment else None) or {}
            port = (overrides.get("params") or {}).get("port") or (
                state.template.params or {}).get("port") or 22
            out.add((bare(state.target_ip.ip_address), int(port)))
    return sorted(out)[:MAX_PORTS]


def signs_in(secret_params) -> bool:
    """Whether an SSH check has a password or key to give away."""
    return any((secret_params or {}).get(k) for k in ("password", "private_key"))


def accept(key, *, address: str = "", ports=None, by=None, log: bool = False) -> bool:
    """Let ``key`` count at ``address`` (the machine's present one) and
    ``ports`` (those its logins use), and where SSH checks sign in to it. False
    when it has no address yet: the key is then declared, and counts nowhere.
    ``log``: for a key that was accepted elsewhere already; declaring one is in
    the change log by itself."""
    from audit import events
    from audit.models import ChangeAction

    from .models import HostKeyAcceptance

    host = key.device or key.virtual_machine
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


def accepted_at(tenant, device_ids=(), vm_ids=(), *, checks: bool = False) -> dict:
    """``{("device" | "virtual_machine", id): [(address, port, key)]}``."""
    from .models import HostKeyAcceptance

    rows = HostKeyAcceptance.objects.filter(key__tenant=tenant).filter(
        Q(key__device_id__in=list(device_ids)) | Q(key__virtual_machine_id__in=list(vm_ids)))
    if not checks:
        rows = rows.filter(checks_only=False)
    out: dict = {}
    for row in rows.select_related("key"):
        where = ("device", row.key.device_id) if row.key.device_id else (
            "virtual_machine", row.key.virtual_machine_id)
        out.setdefault(where, []).append((bare(row.address), row.port, row.key))
    return out


def for_check(resolved, ip) -> None:
    """Tell an SSH check that signs in which keys it may sign in to, or take
    its password away when nobody accepted one for this address. The database is
    asked, so before the event loop runs."""
    if resolved.kind != "ssh" or not signs_in(resolved.template.secret_params):
        return
    device, vm = getattr(ip, "assigned_device_id", None), getattr(ip, "assigned_vm_id", None)
    port = int(resolved.params.get("port") or 22)
    places = accepted_at(ip.tenant_id, [device] if device else [], [vm] if vm else [],
                         checks=True)
    keys = [f"{key.key_type} {key.public_key}"
            for rows in places.values() for where, at, key in rows
            if (where, at) == (bare(ip.ip_address), port)]
    resolved.host_keys = keys


# ─── who may ─────────────────────────────────────────────────────────────────


def needs_change(tenant, host) -> bool:
    """Whether accepting this key takes *change* on SSH host keys and not only
    *add*: the machine has a declared key already, this one or another."""
    from .models import SSHHostKey

    return SSHHostKey.objects.filter(
        tenant=tenant, uploaded=True, **host_filter(host)).exists()


def guard(request, hosts) -> None:
    """Before a person or a token says a key is the right one: whoever does
    decides where the logins kept for these machines go.

    A person proves it's them when a machine has an SSH login of its own, or
    the tenant shares any. Any, and not one that covers the machine: what it
    covers is a tag or a site away, and that asks nothing. A token has to be
    allowed to read stored secrets, login or not."""
    from auth_api.prove import in_browser, require_proof, require_reader

    from .models import DeviceCredential, SharedCredential

    if not in_browser(request):
        require_reader(request)
    elif SharedCredential.objects.filter(
            tenant__in={h.tenant_id for h in hosts}, kind__in=SSH_KINDS).exists() \
            or DeviceCredential.objects.filter(
                Q(device__in=[h.pk for h in hosts]) | Q(virtual_machine__in=[h.pk for h in hosts]),
                kind__in=SSH_KINDS).exists():
        require_proof(request)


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
        if site not in self._by_site:
            shell = SSHHostKey(tenant=self.tenant, **host_filter(host))
            names = [full_name(u) for u in self._all() if rbac.can_act_at_site(
                u, self.tenant, "sshhostkey", "change", shell, site)][:3]
            self._by_site[site] = names[0] if len(names) == 1 else (
                f"{', '.join(names[:-1])} or {names[-1]}" if names else "")
        return self._by_site[site]
