"""What a user can report a problem on. Another kind is one more entry in
:data:`KINDS`; nothing else knows them by name.

``fields`` says how a rule finds objects of the kind: ``{field of a rule: ids ->
Q}``. A field a kind doesn't have is not in it, and a rule that uses that field
never matches the kind.
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from django.db.models import Q

SITES, ROLES, TYPES, MAKERS, TAGS = "sites", "roles", "device_types", "manufacturers", "tags"


def _by(path: str) -> Callable:
    return lambda ids: Q(**{f"{path}__in": ids})


def _tagged(model_name: str) -> Callable:
    """A subquery, not a join: a row with two of the tags is one row."""
    def q(ids):
        from django.contrib.contenttypes.models import ContentType

        from core.models import TaggedItem

        kind = ContentType.objects.get_by_natural_key("api", model_name)
        return Q(pk__in=TaggedItem.objects.filter(content_type=kind, tag__in=ids).values("object_id"))
    return q


def _circuit_sites(ids) -> Q:
    from api.models import CircuitTermination

    return Q(pk__in=CircuitTermination.objects.filter(site__in=ids).values("circuit"))


def _site_of_circuit(circuit):
    end = circuit.terminations.filter(site__isnull=False).order_by("term_side").first()
    return end and end.site_id


@dataclass(frozen=True)
class Kind:
    #: Also the name of the right to view it (auth_api.object_types).
    slug: str
    label: str
    fields: dict
    site_of: Callable
    #: The column with its name.
    name: str = "name"
    related: tuple = field(default=())

    @property
    def model(self):
        from auth_api.object_types import model_for

        return model_for(self.slug)

    def of_tenant(self, tenant):
        return self.model._default_manager.filter(tenant=tenant)

    def seen(self, user, tenant):
        """The objects of the tenant this person may view."""
        from auth_api import rbac

        return rbac.restrict_queryset(self.of_tenant(tenant), user, tenant, self.slug, "view")


KINDS: dict[str, Kind] = {k.slug: k for k in (
    Kind("device", "Device", {
        SITES: _by("site"), ROLES: _by("role"), TYPES: _by("device_type"),
        MAKERS: _by("device_type__manufacturer"), TAGS: _tagged("device"),
    }, lambda o: o.site_id, related=("device_type__manufacturer", "site", "rack", "primary_ip")),
    Kind("virtualmachine", "Virtual machine", {
        SITES: _by("site"), ROLES: _by("role"), TAGS: _tagged("virtualmachine"),
    }, lambda o: o.site_id, related=("site", "primary_ip")),
    Kind("application", "Application", {
        MAKERS: _by("manufacturer"), TAGS: _tagged("application"),
    }, lambda o: None),
    Kind("circuit", "Circuit", {
        SITES: _circuit_sites, TAGS: _tagged("circuit"),
    }, _site_of_circuit, name="cid", related=("provider",)),
    Kind("site", "Site", {
        SITES: _by("pk"), TAGS: _tagged("site"),
    }, lambda o: o.pk),
)}

CHOICES = [(k.slug, k.label) for k in KINDS.values()]


def as_uuid(raw) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(raw))
    except (ValueError, TypeError, AttributeError):
        return None


def find(user, tenant, slug, object_id):
    """``(kind, object)`` when this person may view it, else None. The one way
    from ids a client sent to an object."""
    kind, pk = KINDS.get(slug) if isinstance(slug, str) else None, as_uuid(object_id)
    if kind is None or pk is None or tenant is None:
        return None
    obj = kind.seen(user, tenant).filter(pk=pk).select_related(*kind.related).first()
    return None if obj is None else (kind, obj)


def live_names(pairs) -> dict:
    """``{(slug, id): name}`` as the objects are called now; one query a kind."""
    wanted: dict = {}
    for slug, pk in pairs:
        wanted.setdefault(slug, set()).add(pk)
    out = {}
    for slug, ids in wanted.items():
        if (kind := KINDS.get(slug)) is not None:
            for pk, name in kind.model._default_manager.filter(pk__in=ids).values_list(
                    "pk", kind.name):
                out[slug, pk] = name
    return out
