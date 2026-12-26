"""Which login a host is reached with: its own credential, else a shared one.

One place answers "what credentials may be tried for this host, in which
order", so every consumer (Discovery today; Connect, the SSH terminal and
others can adopt it) applies the same rule:

1. the host's own :class:`~monitoring.models.DeviceCredential` of each
   fitting kind (one per kind: the first by name);
2. a shared credential the caller pinned (an inventory profile's
   ``shared_credential``), when it is enabled and of a fitting kind;
3. every enabled :class:`~monitoring.models.SharedCredential` whose scope
   matches the host: lowest ``weight`` first, ties broken by the most
   specific scope (the most dimensions named), then the name.

Within each of the three groups the kinds come in the order of ``kinds``
(Discovery: SSH key, SSH password, WinRM certificate), so a key is tried
before a password of the same source, and a shared key never before the
host's own password.

An empty scope never matches unless the set says ``all_hosts``. Hosts named one
by one on the set (Set login on a list) match besides its scope.

How many of those are *tried* is :func:`attempts`: the first one only,
unless the credential that was refused says ``fall_through`` - trying one
password after another against the same account is how accounts get locked
out - and never more than :data:`MAX_TRIES`.

Nothing here reads a secret. A :class:`Login` carries the credential row;
the consumer calls ``resolve_secret()`` at connect time.
"""
from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Prefetch

#: Credentials tried for one host, at most.
MAX_TRIES = 3
#: Scope dimensions: (M2M on SharedCredential, the host attribute it is
#: compared with, whether a VM has it).
DIMENSIONS = (
    ("roles", "role_id", True),
    ("device_types", "device_type_id", False),
    ("platforms", "platform_id", True),
    ("sites", "site_id", True),
)


@dataclass
class Login:
    """One credential to try. ``source`` is ``host`` or ``shared: <name>``."""

    credential: object
    source: str

    @property
    def kind(self) -> str:
        return self.credential.kind

    @property
    def fall_through(self) -> bool:
        return bool(getattr(self.credential, "fall_through", False))


@dataclass
class _Set:
    row: object
    ids: dict
    specificity: int
    named: set


def as_set(row) -> _Set:
    """A shared credential with what decides where it goes, read once."""
    ids = {dim: {o.pk for o in getattr(row, dim).all()} for dim, _attr, _vm in DIMENSIONS}
    ids["tags"] = {t.pk for t in row.tags.all()}
    # Hosts named one by one: theirs whatever the scope says.
    named = {("device", d.pk) for d in row.devices.all()} | {
        ("virtual_machine", v.pk) for v in row.virtual_machines.all()}
    return _Set(row, ids, sum(1 for v in ids.values() if v), named)


def _host_kind(host) -> str:
    from api.models import VirtualMachine

    return "virtual_machine" if isinstance(host, VirtualMachine) else "device"


class CredentialResolver:
    """Resolve logins for many hosts of one tenant with a fixed number of
    queries: load the tenant's enabled shared credentials (and the host
    credentials of the hosts asked about) once, then answer per host.

    ``user``: when given (a person pressing Run now), only credentials that
    person may view are used - ``devicecredential`` and
    ``sharedcredential`` view, row scope included."""

    def __init__(self, tenant, *, kinds, user=None, pinned=None, pinned_anywhere=True):
        from auth_api import rbac

        from .models import SharedCredential

        self.tenant = tenant
        self.kinds = tuple(kinds)
        self.user = user if user is not None and not user.is_superuser else None
        qs = SharedCredential.objects.filter(tenant=tenant, enabled=True,
                                             kind__in=self.kinds)
        if self.user is not None:
            qs = rbac.restrict_queryset(qs, self.user, tenant, "sharedcredential", "view")
        self._sets: list[_Set] = []
        from api.models import Device, VirtualMachine

        rows = list(qs.prefetch_related(
            "roles", "device_types", "platforms", "sites", "tags",
            Prefetch("devices", Device.objects.only("pk")),
            Prefetch("virtual_machines", VirtualMachine.objects.only("pk"))))
        self._sets += map(as_set, rows)
        self._sets.sort(key=lambda s: (s.row.weight, -s.specificity, s.row.name.lower(),
                                       str(s.row.pk)))
        self.pinned = None
        if pinned is not None and pinned.tenant_id == tenant.pk and pinned.enabled \
                and pinned.kind in self.kinds:
            visible = [s.row for s in self._sets if s.row.pk == pinned.pk]
            self.pinned = visible[0] if visible else (pinned if self.user is None else None)
        #: Also for hosts outside the pinned one's own scope.
        self.pinned_anywhere = pinned_anywhere
        self._own: dict = {}

    # ── host credentials ────────────────────────────────────────────────────

    def load_hosts(self, hosts) -> None:
        """Prime the host credentials of ``hosts`` (``[(kind, host)]``)."""
        from django.db.models import Q

        from auth_api import rbac

        from .models import DeviceCredential

        dev_ids = [h.pk for k, h in hosts if k == "device"]
        vm_ids = [h.pk for k, h in hosts if k == "virtual_machine"]
        qs = DeviceCredential.objects.filter(tenant=self.tenant, kind__in=self.kinds).filter(
            Q(device_id__in=dev_ids) | Q(virtual_machine_id__in=vm_ids))
        if self.user is not None:
            qs = rbac.restrict_queryset(qs, self.user, self.tenant, "devicecredential", "view")
        for c in qs.order_by("name", "pk"):
            key = ("device", c.device_id) if c.device_id else ("virtual_machine",
                                                               c.virtual_machine_id)
            self._own.setdefault(key, {}).setdefault(c.kind, c)

    # ── shared credentials ──────────────────────────────────────────────────

    @staticmethod
    def _tag_ids(host) -> set:
        try:
            return {t.pk for t in host.tags.all()}
        except Exception:  # noqa: BLE001 - a host without tags matches no tag scope
            return set()

    def matches(self, s: _Set, kind: str, host, tag_ids=None) -> bool:
        row = s.row
        if (kind, host.pk) in s.named:
            return True
        if kind == "device" and not row.applies_to_devices:
            return False
        if kind == "virtual_machine" and not row.applies_to_vms:
            return False
        if not s.specificity:
            return bool(row.all_hosts)
        for dim, attr, on_vm in DIMENSIONS:
            wanted = s.ids[dim]
            if not wanted:
                continue
            if kind == "virtual_machine" and not on_vm:
                return False
            if getattr(host, attr, None) not in wanted:
                return False
        if s.ids["tags"]:
            tags = self._tag_ids(host) if tag_ids is None else tag_ids
            if not tags & s.ids["tags"]:
                return False
        return True

    @classmethod
    def why(cls, s: _Set, kind: str, host, tag_ids=None) -> list[dict]:
        """What brings a login that :meth:`matches` to this host: ``by`` is
        ``host`` (set on it by hand), ``all``, or what of the host its scope
        names, with that object's name."""
        out = [{"by": "host", "name": "", "color": ""}] if (kind, host.pk) in s.named else []
        if (kind == "device" and not s.row.applies_to_devices) or (
                kind == "virtual_machine" and not s.row.applies_to_vms):
            return out
        if not s.specificity:
            return out + ([{"by": "all", "name": "", "color": ""}] if s.row.all_hosts else [])
        tags = cls._tag_ids(host) if tag_ids is None and s.ids["tags"] else tag_ids or set()
        found = []
        for dim, attr, on_vm in DIMENSIONS:
            if s.ids[dim]:
                value = getattr(host, attr, None) if on_vm or kind == "device" else None
                if value not in s.ids[dim]:
                    return out
                found.append((dim, value))
        if s.ids["tags"]:
            shared = tags & s.ids["tags"]
            if not shared:
                return out
            found += [("tags", pk) for pk in shared]
        named = {(dim, o.pk): o for dim in s.ids for o in getattr(s.row, dim).all()}
        return out + [{"by": dim[:-1], "name": named[dim, pk].name,
                       "color": getattr(named[dim, pk], "color", "") or ""}
                      for dim, pk in sorted(found, key=lambda f: (f[0], named[f].name))]

    def shared_with_why(self, host) -> list[tuple]:
        """:meth:`shared_for`, each with :meth:`why`."""
        kind = _host_kind(host)
        tags = self._tag_ids(host) if any(s.ids["tags"] for s in self._sets) else set()
        return [(s.row, self.why(s, kind, host, tags)) for s in self._sets
                if self.matches(s, kind, host, tags)]

    def shared_for(self, host) -> list:
        kind = _host_kind(host)
        tags = self._tag_ids(host) if any(s.ids["tags"] for s in self._sets) else set()
        return [s.row for s in self._sets if self.matches(s, kind, host, tags)]

    # ── the answer ──────────────────────────────────────────────────────────

    def logins(self, host) -> list[Login]:
        """Every credential that may be tried for ``host``, in order."""
        kind = _host_kind(host)
        out: list[Login] = []
        own = self._own.get((kind, host.pk)) or {}
        for k in self.kinds:
            if k in own:
                out.append(Login(own[k], "host"))
        seen = set()
        if self.pinned is not None and (self.pinned_anywhere or any(
                s.row.pk == self.pinned.pk and self.matches(s, kind, host) for s in self._sets)):
            out.append(Login(self.pinned, f"shared: {self.pinned.name}"))
            seen.add(self.pinned.pk)
        rank = {k: i for i, k in enumerate(self.kinds)}
        # Stable: weight order holds among the shared credentials of a kind.
        for row in sorted(self.shared_for(host), key=lambda r: rank.get(r.kind, len(rank))):
            if row.pk not in seen:
                out.append(Login(row, f"shared: {row.name}"))
                seen.add(row.pk)
        return out


def attempts(logins: list[Login]) -> list[Login]:
    """The logins actually tried, in order: the first, and the next only
    while the one before it may fall through. At most :data:`MAX_TRIES`.
    The consumer stops at the first that is not refused."""
    out: list[Login] = []
    for login in logins[:MAX_TRIES]:
        out.append(login)
        if not login.fall_through:
            break
    return out


def matching_hosts(shared):
    """Devices and VMs of the set's tenant its scope matches (the "Matches N
    hosts" preview). Returns ``(devices_qs, vms_qs)``."""
    ids = {dim: list(getattr(shared, dim).values_list("pk", flat=True))
           for dim, _a, _v in DIMENSIONS}
    ids["tags"] = list(shared.tags.values_list("pk", flat=True))
    ids["devices"] = list(shared.devices.values_list("pk", flat=True))
    ids["virtual_machines"] = list(shared.virtual_machines.values_list("pk", flat=True))
    return matching_hosts_for(shared, ids)


def matching_hosts_for(shared, ids: dict):
    """:func:`matching_hosts` for a scope given as ``{dimension: [ids]}``
    (an unsaved set: the create dialog's preview). Same rule as
    :meth:`CredentialResolver.matches`."""
    from api.models import Device, VirtualMachine

    out = []
    for model, kind in ((Device, "device"), (VirtualMachine, "virtual_machine")):
        qs, q = model.objects.filter(tenant=shared.tenant), scope_q(shared, ids, kind)
        out.append(qs.none() if q is None else qs.filter(q))
    return tuple(out)


def scope_q(shared, ids: dict, kind: str):
    """The hosts of ``kind`` a set goes to, as a ``Q`` without joins, so that many of
    them can be counted in one query. None: no host."""
    from django.contrib.contenttypes.models import ContentType
    from django.db.models import Q

    from api.models import Device, VirtualMachine
    from core.models import TaggedItem

    named = list(ids.get("devices" if kind == "device" else "virtual_machines") or [])
    by_hand = Q(pk__in=named) if named else None
    if not (shared.applies_to_devices if kind == "device" else shared.applies_to_vms):
        return by_hand
    tags = list(ids.get("tags") or [])
    rule = Q()
    for dim, attr, on_vm in DIMENSIONS:
        if ids.get(dim):
            if kind == "virtual_machine" and not on_vm:
                return by_hand
            rule &= Q(**{f"{attr}__in": list(ids[dim])})
    if tags:
        model = Device if kind == "device" else VirtualMachine
        rule &= Q(pk__in=TaggedItem.objects.filter(
            content_type=ContentType.objects.get_for_model(model), tag_id__in=tags,
        ).values("object_id"))
    if not rule:
        return Q() if shared.all_hosts else by_hand
    return rule | by_hand if by_hand else rule


def ids_of(row) -> dict:
    """What :func:`scope_q` takes, from a row with its relations read."""
    s = as_set(row)
    return {**s.ids, "devices": [pk for k, pk in s.named if k == "device"],
            "virtual_machines": [pk for k, pk in s.named if k == "virtual_machine"]}
